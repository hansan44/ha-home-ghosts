"""Shutters: an optional module next to the lamps, with a switch of its own.

Shutters is the behaviour and part of the simulation: people open the shutters in the morning and close them
in the evening, and a room that is completely covered needs no light. RealShutters moves the real ones.
Like lamps, a shutter only moves while an awake person is in its room.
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
TRAVEL = 120                  # seconds until a shutter should have arrived


def usable(state):
    """Whether an entity is something in front of a window. Many shutters have no device class."""
    device_class = state.get("attributes", {}).get("device_class")
    return device_class is None or device_class in CLASSES


class Shutters:
    def __init__(self, engine, covers):
        self.engine, self.covers = engine, covers
        self.active = False
        self.evening = None       # None: not known yet
        self.hold = 0.0           # until then it counts as day
        self.due = {}             # room -> time from which somebody takes care of it
        self.moves = {}           # entity_id -> (time, closed)
        self.shaded_rooms = set()

    def update_config(self):
        self.rooms = {i: r for i, r in self.engine.rooms.items() if r["covers"]}
        known = {c for r in self.rooms.values() for c in r["covers"]}
        self.due = {r: t for r, t in self.due.items() if r in self.rooms}
        self.moves = {c: m for c, m in self.moves.items() if c in known}
        self.shaded_rooms &= set(self.rooms)
        if self.evening is not None:              # new rooms join in
            for room in self.rooms:
                if room not in self.due and self._to_move(room):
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
                    and all(self.covers.get(c) is True for c in r["covers"]))

    def _target(self, cover):
        return self.moves[cover][1] if cover in self.moves else self.covers.target(cover)

    def _to_move(self, room, closed=None):
        closed = self.evening if closed is None else closed
        return [c for c in self.rooms[room]["covers"] if self._target(c) not in (None, closed)]

    def _ready(self, now):
        """Rooms where it is time to do something. Sleeping people are left in peace."""
        sleepers = {p.room for p in self.engine.people.values() if p.mode == "sleep"}
        return {r for r, t in self.due.items() if t <= now and r not in sleepers}

    def _cared_for(self, but=None):
        return {r for p in self.engine.people.values() if p is not but
                for r in ([p.target] if p.purpose == SHUT else []) + [q[0] for q in p.queue if q[1] == SHUT]}

    # ------------------------------------------------------------- time passes
    def step(self, now):
        self._shade(now)
        if not self.driving:
            self.evening = None
            self.due.clear()
            self.moves.clear()
            return
        evening = now >= self.hold and elevation(now, self.engine.lat, self.engine.lon) < self.settings["shutter_sun"]
        if evening != self.evening:
            known, self.evening = self.evening is not None, evening
            for room in self.rooms:
                left_open = evening and known and self.engine.rng.random() * 100 < self.settings["shutter_skip_percent"]
                self.due.pop(room, None)
                if not left_open:
                    self.due[room] = now + self._delay()
        for room in [r for r, t in self.due.items() if t <= now and not self._to_move(r)]:
            del self.due[room]
        self._send(now)
        for cover, (t, closed) in sorted(self.moves.items(), key=lambda m: m[1][0]):
            if t <= now:
                del self.moves[cover]
                self.covers.set(cover, closed)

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
                here[0].until = max(here[0].until, self.operate(here[0], room, self.evening, now) + 1)
                continue
            busy = {p.id for p in engine.people.values() if any(c in self.moves for c in self.rooms.get(p.room, {}).get("covers", ()))}
            free = [(len(way), p) for p in engine.people.values() if p.id not in busy
                    and p.mode == "stay" and not p.transit and not p.queue and p.purpose == "normal" and p.until - now > MIN
                    for way in [engine._route(p.room, room)] if way]
            if free:
                p = min(free, key=lambda f: f[0])[1]
                p.queue, p.until = [(room, SHUT), (p.room, "normal")], now

    # ------------------------------------------------------------- people
    def operate(self, person, room, closed, now):
        """Moves the shutters of a room one after the other. Returns when the last one starts."""
        t = now
        covers = self._to_move(room, closed)
        for cover in covers:
            t += self.engine.rng.uniform(1, 4)
            self.moves[cover] = (t, closed)
        self.due.pop(room, None)
        if covers:
            self.engine._note(now, "shut" if closed else "unshut", person, room)
        return t

    def arrive(self, person, now):
        """Somebody came to take care of the shutters. Returns when they are done."""
        t = now
        if self.driving and person.room in self.rooms and self.evening is not None:
            t = self.operate(person, person.room, self.evening, now + self.engine.rng.uniform(1, 5))
            more = self.engine._nearest(person, self._ready(now) - self._cared_for() - {person.room})
            if more:
                person.queue.insert(0, (more, SHUT))
        return t + self.engine.rng.uniform(3, 15)

    def bedtime(self, person, now):
        """Whoever goes to bed closes the bedroom, even if the sun is still up."""
        if self.driving and person.room in self.rooms:
            self.operate(person, person.room, True, now + self.engine.rng.uniform(5, 60))

    def woke(self, person, now):
        if self.driving and person.room in self.rooms and self.evening is False:
            self.due[person.room] = now + self.engine.rng.uniform(1, 15) * MIN

    def last_round(self, person, now, leaving):
        """The last one up or at home does what is still open. Returns the next room or None."""
        if not self.driving or self.evening is None:
            return None
        if leaving and self.evening and datetime.fromtimestamp(now, self.engine.tz).hour < 12 \
                and elevation(now + 180 * MIN, self.engine.lat, self.engine.lon) > self.settings["shutter_sun"]:
            # Off to work before sunrise: a home that stays closed all day looks deserted.
            self.hold, self.evening = now + 180 * MIN, False
            self.due = dict.fromkeys(self.rooms, now)
        elif not leaving and not self.evening:
            return None
        waiting = {r for r in self.due if self._to_move(r)} - {p.room for p in self.engine.people.values() if p.mode == "sleep"}
        goal = self.engine._nearest(person, waiting)
        if goal:
            self.due[goal] = now
        return goal


class VirtualShutters(dict):
    """For the preview."""
    def __init__(self, closed=False):
        super().__init__()
        self.initial = closed

    def get(self, entity):
        return dict.get(self, entity, self.initial)

    target = get

    def set(self, entity, closed):
        self[entity] = closed


class RealShutters:
    """Moves shutters in Home Assistant. They stay where they are when the module is switched off."""

    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.wanted = {}          # entity -> [closed, attempts, time of next check]
        self.last = {}            # last command, for shutters that do not report their position

    def get(self, entity):
        """True: closed, False: open, None: unavailable or not to be touched."""
        state = self.ha.states.get(entity)
        if not state or not usable(state) or state["state"] == "unavailable":
            return None
        if state["state"] == "unknown":
            return self.last.get(entity, False)
        return state["state"] == "closed"

    def target(self, entity):
        current = self.get(entity)
        if current is None:
            return None
        if entity in self.wanted:
            return self.wanted[entity][0]
        return {"closing": True, "opening": False}.get(self.ha.states[entity]["state"], current)

    def set(self, entity, closed):
        if self.get(entity) is None:
            return
        self.wanted[entity] = [closed, 1, time.time() + TRAVEL]
        self.last[entity] = closed
        self._send(entity, closed)

    def _send(self, entity, closed):
        self.app.spawn(self._call(entity, closed))

    async def _call(self, entity, closed):
        try:
            await self.ha.call("call_service", domain="cover", service="close_cover" if closed else "open_cover", target={"entity_id": entity})
        except (self.ha.CommandError, ConnectionError, asyncio.TimeoutError) as err:
            LOG.warning("Moving %s failed: %s", entity, err or type(err).__name__)

    def check(self, now):
        for entity, entry in list(self.wanted.items()):
            closed, attempts, due = entry
            state = self.ha.states.get(entity, {}).get("state")
            if state == "unknown" or self.get(entity) == closed and state not in ("opening", "closing"):
                del self.wanted[entity]
            elif due <= now:
                if attempts >= 2 or self.get(entity) is None:
                    LOG.warning("%s does not move, giving up", entity)
                    del self.wanted[entity]
                else:
                    entry[1:] = [attempts + 1, now + TRAVEL]
                    self._send(entity, closed)
