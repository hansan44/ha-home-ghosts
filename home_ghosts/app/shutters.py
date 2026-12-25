"""Shutters: an optional module next to the lamps, with a switch of its own.

Shutters is the behaviour and part of the simulation: people open the shutters in the morning and close them
in the evening, and a room that is completely covered needs no light. RealShutters moves the real ones.
Like lamps, a shutter only moves while an awake person is in its room.

A shutter can have blockers, e.g. the terrace door. While one of them is open it is not closed, and somebody does it
later. It can also be left to an automation of the user to move it: then the app only says what it wants.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime

from sun import elevation

LOG = logging.getLogger("shutters")
MIN = 60.0
SHUT = "shut"                 # purpose of a walk
# Never garage doors, gates, doors, windows or awnings, even if the setup file says so.
CLASSES = ("shutter", "blind", "curtain", "shade")
REQUEST = "home_ghosts_shutter_request"       # event for shutters that are moved by an automation
TRAVEL = 120                  # seconds until a shutter should have arrived
# Positions are percent closed (Home Assistant counts the other way round).
OPEN, CLOSED = 0, 100
ASKED = 600                   # seconds an automation has to move a shutter
STOPPING = 240                # seconds after a command in which a shutter is stopped if something gets in its way
UNDER_WAY = 90                # seconds after a command in which a shutter may be moving without saying so. Not longer: told to stop while it stands, many go to a favourite position
STOP_AGAIN, STOPS = 3, 3      # seconds until a shutter that still goes down is told again to stop, and how often at most
CLOSE_ENOUGH = 5              # percent; motors do not stop exactly
SET_POSITION = 4              # feature flag of Home Assistant


def allowed(state, limit):
    """Percent a shutter may be closed at most because of one blocker. What is not known counts as open."""
    if state is None or state["state"] in ("unavailable", "unknown"):
        return OPEN
    words = {str(state["state"]).casefold(), str(state.get("attributes", {}).get("window_state", "")).casefold()}
    if words & {"tilted", "tilt"}:
        return OPEN if limit is None else limit
    if str(state["state"]).casefold() in FREE:
        return CLOSED
    return OPEN if limit is None or words & {"open", "opened"} else limit         # only on and off: the limit is for "on"


FREE = ("off", "closed", "false", "0", "no", "locked")


def usable(state):
    """Whether an entity is something in front of a window. Many shutters have no device class."""
    device_class = state.get("attributes", {}).get("device_class")
    return device_class is None or device_class in CLASSES


class Shutters:
    def __init__(self, engine, covers):
        self.engine, self.covers = engine, covers
        self.active = False
        self.evening = {}         # room -> whether its shutters should be down; missing: not known yet
        self.hold = {}            # room -> until then it counts as day
        self.due = {}             # room -> time from which somebody takes care of it
        self.moves = {}           # entity_id -> (time, position, reason)
        self.held = {}            # entity_id -> percent it may be closed at most; it is closed completely as soon as that changes
        self.sent = {}            # entity_id -> (position, until then it may be under way)
        self.dark_since = {}      # zone -> since when a sensor says that it is dark
        self.rooms = {}
        self.shaded_rooms = set()

    def update_config(self):
        before = {i: r["covers"] for i, r in self.rooms.items()}
        self.rooms = {i: r for i, r in self.engine.rooms.items() if r["covers"]}
        known = {c for r in self.rooms.values() for c in r["covers"]}
        self.due = {r: t for r, t in self.due.items() if r in self.rooms}
        for by_cover in (self.moves, self.held, self.sent):
            for cover in set(by_cover) - known:
                del by_cover[cover]
        self.shaded_rooms &= set(self.rooms)
        self.evening = {r: e for r, e in self.evening.items() if r in self.rooms}
        for room, r in self.rooms.items():        # new shutters join in
            if room in self.evening and r["covers"] != before.get(room) and room not in self.due and self._to_move(room):
                self.due[room] = self.engine.now + self._delay()

    @property
    def settings(self):
        return self.engine.settings

    @property
    def driving(self):
        return self.active and self.settings["shutter_drive"]

    def _delay(self):
        return self.engine.rng.uniform(0, self.settings["shutter_delay"]) * MIN

    # ------------------------------------------------------------- questions
    def shaded(self, room):
        """No light gets out: all shutters of the room are down and leave no gap."""
        r = self.rooms.get(room)
        return bool(self.active and self.settings["shutter_light"] and r and r["blackout"]
                    and all(self.covers.get(c) == CLOSED for c in r["covers"]))

    def _target(self, cover):
        return self.moves[cover][1] if cover in self.moves else self.covers.target(cover)

    def _to_move(self, room, closed=None):
        """Shutters of a room that are not yet completely closed, or not yet open."""
        closed = self.evening.get(room) if closed is None else closed
        targets = [(c, self._target(c)) for c in self.rooms[room]["covers"]]
        return [c for c, at in targets if at is not None and (at < CLOSED and c not in self.held if closed else at > OPEN + CLOSE_ENOUGH)]

    def _dark(self, zone, now):
        """Whether it has been dark for long enough in a zone."""
        s = self.settings
        wait = s["shutter_dark_minutes"] * MIN
        sensor = self.engine.sense(zone) if s["shutter_darkness"] and self.engine.rules[zone]["darkness"] else None
        if sensor is None:
            self.dark_since.pop(zone, None)
            return self._sunk(now) and (not wait or self._sunk(now - wait))
        if not sensor:
            self.dark_since[zone] = None
        elif zone not in self.dark_since:             # it was dark already when we came
            self.dark_since[zone] = 0
        elif self.dark_since[zone] is None:
            self.dark_since[zone] = now
        return sensor and now - self.dark_since[zone] >= wait

    def _sunk(self, now):
        return elevation(now, self.engine.lat, self.engine.lon) < self.settings["shutter_sun"]

    def _ready(self, now):
        """Rooms where it is time to do something. Sleeping people are left in peace."""
        sleepers = {p.room for p in self.engine.people.values() if p.mode == "sleep"}
        return {r for r, t in self.due.items() if t <= now and r not in sleepers and r not in self.engine.occupied}

    def _cared_for(self, but=None):
        return {r for p in self.engine.people.values() if p is not but
                for r in ([p.target] if p.purpose == SHUT else []) + [q[0] for q in p.queue if q[1] == SHUT]}

    # ------------------------------------------------------------- time passes
    def step(self, now):
        self._shade(now)
        if not self.driving:
            self.evening.clear()
            self.due.clear()
            for some in (self.moves, self.held, self.sent, self.dark_since):
                some.clear()
            return
        gloom = {z: self._dark(z, now) for z in self.engine.rules}
        for room in self.rooms:
            evening = all(gloom[z] for z in self.engine._zones_of(room)) and now >= self.hold.get(room, 0) and not self._early(room, now)
            if evening != self.evening.get(room):
                known, self.evening[room] = room in self.evening, evening
                left_open = evening and known and self.engine.rng.random() * 100 < self.settings["shutter_skip_percent"]
                self.due.pop(room, None)
                for cover in self.rooms[room]["covers"]:
                    self.held.pop(cover, None)
                if not left_open:
                    self.due[room] = now + self._delay()
        self._watch(now)
        for room in [r for r, t in self.due.items() if t <= now and not self._to_move(r)]:
            del self.due[room]
        self._send(now)
        for cover, (t, position, reason) in sorted(self.moves.items(), key=lambda m: m[1][0]):
            if t <= now:
                del self.moves[cover]
                limit, _ = self.covers.limit(cover)
                if position > limit:              # opened just now
                    self.held[cover], position = limit, limit
                    if (self.covers.target(cover) or OPEN) > position - CLOSE_ENOUGH:
                        continue
                self.sent[cover] = position, now + STOPPING
                self.covers.set(cover, position, reason)

    def _watch(self, now):
        """Shutters that wait for a door to be closed, and those that are going down while one is opened."""
        for room, r in self.rooms.items():
            for cover in r["covers"]:
                if cover not in self.held and cover not in self.sent:
                    continue
                limit, who = self.covers.limit(cover)
                if cover in self.held:
                    if limit <= self.held[cover]:
                        self.held[cover] = limit
                        continue
                    del self.held[cover]
                    if self.evening.get(room):
                        self.due[room] = min(self.due.get(room, float("inf")), now + self.engine.rng.uniform(10, 120))
                    continue
                position, until = self.sent[cover]
                at = self.covers.get(cover)
                if now >= until or at is None or position == OPEN or at >= position:
                    del self.sent[cover]
                elif limit < position and limit <= at:
                    del self.sent[cover]
                    self.held[cover] = limit
                    self.covers.stop(cover)
                    self._wait(now, None, room, who)

    def _wait(self, now, person, room, who):
        self.engine._note(now, "shut_held", person, room, what=self.covers.name(who))

    def _shade(self, now):
        for room in self.rooms:
            shaded = self.shaded(room)
            if shaded and room not in self.shaded_rooms:
                self.shaded_rooms.add(room)
                if self.engine._lit(room):        # nobody can see it any more
                    self.engine._switch_off(room, now, None, "off_shaded")
            elif not shaded and room in self.shaded_rooms:
                self.shaded_rooms.discard(room)
                for p in self.engine._awake_in(room):
                    p.recheck = now + self.engine.rng.uniform(5, 60)

    def _send(self, now):
        """Somebody interrupts what they are doing, takes care of the shutters and comes back."""
        engine = self.engine
        for room in sorted(self._ready(now) - self._cared_for()):
            here = [p for p in engine._awake_in(room) if not p.transit]
            if here:
                here[0].until = max(here[0].until, self.operate(here[0], room, self.evening[room], now, self._reason(room, now)) + 1)
                continue
            busy = {p.id for p in engine.people.values() if any(c in self.moves for c in self.rooms.get(p.room, {}).get("covers", ()))}
            free = [(len(way), p) for p in engine.people.values() if p.id not in busy
                    and p.mode == "stay" and not p.transit and not p.queue and p.purpose == "normal" and p.until - now > MIN and room in p.own
                    for way in [engine._route(p, room)] if way]
            if free:
                p = min(free, key=lambda f: f[0])[1]
                p.queue, p.until = [(room, SHUT), (p.room, "normal")], now

    # ------------------------------------------------------------- people
    def _reason(self, room, now):
        return "evening" if self.evening[room] else "leaving" if now < self.hold.get(room, 0) else "morning"

    def operate(self, person, room, closed, now, reason, partly=True):
        """Moves the shutters of a room one after the other. Returns when the last one starts."""
        t, rng, s = now, self.engine.rng, self.settings
        low, high = sorted((s["shutter_partial_from"], s["shutter_partial_to"]))
        moved, waits = set(), {}
        if room in self.engine.occupied:
            return t
        for cover in self._to_move(room, closed):
            goal = CLOSED if closed else OPEN
            # Every shutter for itself: completely closed, or else somewhere in the range.
            if closed and partly and self.covers.adjustable(cover) and rng.random() * 100 >= s["shutter_full_percent"]:
                goal = round(rng.uniform(low, high))
            if closed:
                limit, who = self.covers.limit(cover)
                if goal > limit:
                    self.held[cover], goal = limit, limit
                    waits[who] = True
            if goal != (CLOSED if closed else OPEN) and self._target(cover) > goal - CLOSE_ENOUGH:
                continue          # already down that far
            t += rng.uniform(1, 4)
            self.moves[cover] = (t, goal, reason)
            moved.add(goal)
        self.due.pop(room, None)
        if moved:
            self.engine._note(now, "unshut" if OPEN in moved else "shut" if moved == {CLOSED} else "shut_partly", person, room)
        for who in waits:
            self._wait(now, person, room, who)
        return t

    def arrive(self, person, now):
        """Somebody came to take care of the shutters. Returns when they are done."""
        t = now
        if self.driving and person.room in self.evening:
            t = self.operate(person, person.room, self.evening[person.room], now + self.engine.rng.uniform(1, 5), self._reason(person.room, now))
            more = self.engine._nearest(person, (self._ready(now) & person.own) - self._cared_for() - {person.room})
            if more:
                person.queue.insert(0, (more, SHUT))
        return t + self.engine.rng.uniform(3, 15)

    def bedtime(self, person, now):
        """Whoever goes to bed closes the bedroom completely, even if the sun is still up."""
        if self.driving and person.room in self.rooms and not self._early(person.room, now):
            self.operate(person, person.room, True, now + self.engine.rng.uniform(5, 60), "bedtime", partly=False)

    def _early(self, room, now):
        """Before the time from which shutters may be closed. The strictest zone of a shared room counts."""
        moment = datetime.fromtimestamp(now, self.engine.tz)
        times = [self.engine.rules[z]["shutter_from"] for z in self.engine._zones_of(room)]
        return moment.hour >= 12 and any(f"{moment:%H:%M}" < t["from"][self.engine.weekday(moment)] for t in times if t)

    def meddle(self, room, cover, position, now, name):
        """The user moves a shutter. If a ghost is in the room, it was that one and has its reasons until the next morning or evening. Else somebody puts it right later."""
        s, person = self.settings, self.engine.culprit(room)
        for some in (self.held, self.sent):
            some.pop(cover, None)
        self.moves[cover] = (now, position, "user")
        enough = min(s["shutter_partial_from"], s["shutter_partial_to"]) if s["shutter_full_percent"] < 100 and self.covers.adjustable(cover) else CLOSED
        evening = self.evening.get(room)
        wrong = evening is not None and (position < enough if evening else position > OPEN + CLOSE_ENOUGH)
        if wrong and not person:
            self.due[room] = min(self.due.get(room, float("inf")), now + self.engine._forget_time())
        self.engine._note(now, "meddle_shut" + ("" if person else "_alone"), person, room, what=name, percent=position)

    def woke(self, person, now):
        if self.driving and self.evening.get(person.room) is False:
            self.due[person.room] = now + self.engine.rng.uniform(1, 15) * MIN

    def last_round(self, person, now, leaving):
        """The last one up or at home (in their zone) does what is still open. Returns the next room or None."""
        if not self.driving:
            return None
        others = [p for p in self.engine.people.values() if p.cfg["zone"] != person.cfg["zone"]]
        mine = [r for r in self.evening if r in person.own and not any(r in p.own for p in others)]
        evening = any(self.evening[r] for r in mine)
        if leaving and evening and datetime.fromtimestamp(now, self.engine.tz).hour < 12 \
                and elevation(now + 180 * MIN, self.engine.lat, self.engine.lon) > self.settings["shutter_sun"]:
            # Off to work before sunrise: a home that stays closed all day looks deserted.
            for room in mine:
                self.hold[room], self.evening[room], self.due[room] = now + 180 * MIN, False, now
        elif not leaving and not evening:
            return None
        waiting = {r for r in self.due if r in person.own and self._to_move(r)} - {p.room for p in self.engine.people.values() if p.mode == "sleep"} - self.engine.occupied
        goal = self.engine._nearest(person, waiting)
        if goal:
            self.due[goal] = now
        return goal


class VirtualShutters(dict):
    """For the preview."""
    def __init__(self, closed=False, adjustable=lambda entity: True):
        super().__init__()
        self.initial, self.adjustable = CLOSED if closed else OPEN, adjustable

    def get(self, entity):
        return dict.get(self, entity, self.initial)

    target = get

    def set(self, entity, position, reason=""):
        self[entity] = position

    def limit(self, entity):
        """Percent it may be closed at most, and what is in the way."""
        return CLOSED, None

    def stop(self, entity):
        pass

    def name(self, entity):
        return entity


class RealShutters:
    """Moves shutters in Home Assistant. They stay where they are when the module is switched off."""

    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.wanted = {}          # entity -> [position, attempts, time of next check]
        self.last = {}            # last command, for shutters that do not report their position
        self.asked = {}           # entity -> (position, until then an automation may take care of it)
        self.closing = {}         # entity -> what we know about it since we told it to go down, until it stands

    def get(self, entity):
        """Percent closed, None: unavailable or not to be touched."""
        state = self.ha.states.get(entity)
        if not state or not usable(state) or state["state"] == "unavailable":
            return None
        if state["state"] == "unknown":
            return self.last.get(entity, OPEN)
        position = state.get("attributes", {}).get("current_position")
        if state["state"] == "closed":
            return CLOSED
        at = min(CLOSED - 1, max(OPEN, 100 - round(position))) if isinstance(position, (int, float)) else OPEN
        # Many stay at a few percent and say "open". It is a gap only if it is still moving, or if we wanted one.
        return CLOSED if at >= CLOSED - CLOSE_ENOUGH and state["state"] == "open" and self.last.get(entity, CLOSED) in (OPEN, CLOSED) else at

    def moving(self):
        """entity -> 1: going down, -1: going up."""
        states = ((c, self.ha.states.get(c, {}).get("state")) for r in self.app.config["rooms"] for c in r["covers"])
        return {c: 1 if s == "closing" else -1 for c, s in states if s in ("closing", "opening")}

    def _options(self, entity):
        return self.app.config["cover_options"].get(entity) or {"blockers": [], "via": "cover"}

    def delegated(self, entity):
        """Moved by an automation of the user, never by us."""
        return self._options(entity)["via"] != "cover"

    def limit(self, entity):
        most, who = CLOSED, None
        for b in self._options(entity)["blockers"]:
            now = allowed(self.ha.states.get(b["entity"]), b["limit"])
            if now < most:
                most, who = now, b["entity"]
        return most if most == CLOSED or self.adjustable(entity) else OPEN, who

    def name(self, entity):
        return self.app.name_of(entity)

    def adjustable(self, entity):
        """Whether it can stop anywhere on the way."""
        return not self._options(entity)["via"].startswith("input_boolean.") and bool((self.ha.states.get(entity, {}).get("attributes", {}).get("supported_features") or 0) & SET_POSITION)

    def target(self, entity):
        current = self.get(entity)
        if current is None:
            return None
        if entity in self.wanted:
            return self.wanted[entity][0]
        if entity in self.asked:
            if time.time() < self.asked[entity][1]:
                return self.asked[entity][0]
            del self.asked[entity]
        return {"closing": CLOSED, "opening": OPEN}.get(self.ha.states[entity]["state"], current)

    def set(self, entity, position, reason="test"):
        at = self.get(entity)
        if at is None:
            return
        limit, _ = self.limit(entity)
        if position > limit:      # whoever asks: nobody is locked out
            position = limit
            if at >= position:
                return
        self.last[entity] = position
        if self.delegated(entity):
            self.asked[entity] = position, time.time() + ASKED
            self.app.spawn(self._ask(entity, position, reason))
            return
        self.wanted[entity] = [position, 1, time.time() + TRAVEL]
        self._send(entity, position, time.time())

    def stop(self, entity):
        """Something got in its way while it was closing."""
        self.wanted.pop(entity, None)
        self.asked.pop(entity, None)
        if entity in self.closing:
            self._halt(entity, time.time())
        elif self._state(entity) == "closing" and not self.delegated(entity):
            self.app.spawn(self._service(entity, "stop_cover"))

    def _state(self, entity):
        return self.ha.states.get(entity, {}).get("state")

    def _halt(self, entity, now):
        """Stops a shutter we have sent down. Some say late that they are moving, some never do: these are told once, soon after the command."""
        entry = self.closing[entity]
        if self._state(entity) == "closing":
            wanted = entry["stops"] < STOPS and now - entry["told"] >= STOP_AGAIN
        else:
            wanted = not entry["stops"] and now - entry["since"] < UNDER_WAY
        if wanted:
            entry["stops"], entry["told"] = entry["stops"] + 1, now
            self.app.spawn(self._service(entity, "stop_cover"))

    def _watch(self, now):
        """Something may get in the way of those that are going down, whoever wanted it and whether or not the simulation is still running."""
        for entity, entry in list(self.closing.items()):
            state, at, limit = self._state(entity), self.get(entity), self.limit(entity)[0]
            if state == "closing":
                entry["moved"] = True
            # Without any feedback the state is only a guess: "closed" as soon as the command is sent.
            guess = bool(self.ha.states.get(entity, {}).get("attributes", {}).get("assumed_state")) and now - entry["since"] < UNDER_WAY
            stands = at is not None and state != "closing" and (entry["moved"] or at >= entry["position"] and not guess)
            if stands or self.delegated(entity) or now - entry["since"] > STOPPING:
                del self.closing[entity]
            elif at is not None and limit < entry["position"] and limit <= at:
                self._halt(entity, now)

    async def _ask(self, entity, position, reason):
        """Tells an automation what is wanted. Like Home Assistant, target counts percent open."""
        via, what = self._options(entity)["via"], {"cover": entity, "target": 100 - position, "reason": reason}
        domain = via.split(".")[0]
        try:
            if via == "event":
                await self.ha.call("fire_event", event_type=REQUEST, event_data=what)
            elif domain == "script":
                await self.ha.call("call_service", domain=domain, service="turn_on", target={"entity_id": via}, service_data={"variables": what})
            else:
                await self.ha.call("call_service", domain=domain, service="turn_on" if position > OPEN else "turn_off", target={"entity_id": via})
        except (self.ha.CommandError, ConnectionError, asyncio.TimeoutError) as err:
            LOG.warning("Asking for %s failed: %s", entity, err or type(err).__name__)

    def _send(self, entity, position, now):
        self.closing.pop(entity, None)
        if position > (self.get(entity) or OPEN):
            self.closing[entity] = {"position": position, "since": now, "moved": False, "stops": 0, "told": 0}
        self.app.spawn(self._call(entity, position))

    async def _call(self, entity, position):
        if position in (OPEN, CLOSED):
            await self._service(entity, "close_cover" if position == CLOSED else "open_cover")
        else:
            await self._service(entity, "set_cover_position", service_data={"position": 100 - position})

    async def _service(self, entity, service, **data):
        try:
            await self.ha.call("call_service", domain="cover", service=service, target={"entity_id": entity}, **data)
        except (self.ha.CommandError, ConnectionError, asyncio.TimeoutError) as err:
            LOG.warning("Moving %s failed: %s", entity, err or type(err).__name__)

    def check(self, now):
        self._watch(now)
        for entity, entry in list(self.wanted.items()):
            position, attempts, due = entry
            state, at = self.ha.states.get(entity, {}).get("state"), self.get(entity)
            arrived = at is not None and (at == CLOSED if position == CLOSED else abs(at - position) <= CLOSE_ENOUGH)
            if self.delegated(entity) or position > self.limit(entity)[0]:       # changed while it was under way
                del self.wanted[entity]
            elif state == "unknown" or arrived and state not in ("opening", "closing"):
                del self.wanted[entity]
            elif due <= now:
                if attempts >= 2 or at is None:
                    LOG.warning("%s does not move, giving up", entity)
                    if at is not None:
                        self.app.problems.once("shutter_stuck", entity)
                    del self.wanted[entity]
                else:
                    entry[1:] = [attempts + 1, now + TRAVEL]
                    self._send(entity, position, now)
