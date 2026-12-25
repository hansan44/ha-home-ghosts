"""The simulation: imaginary people walking through rooms and using light switches.

Pure logic without I/O. The caller provides the time via step(now) and a lamp
backend with get(entity_id) -> True/False/None (None = unavailable) and
set(entity_id, on). The same engine drives the real lamps and the preview.

Rule kept throughout: a lamp is only switched while an awake person is in its room.
Exceptions are lamps with a role of their own (night, ambient and television lights), which go on and off by themselves, the end of the hours in which lamps may be on, and what the user does to tease the ghosts (meddle).
"""
from __future__ import annotations

import random
from collections import deque
from datetime import datetime, time, timedelta

from model import ROOM_TYPES, connections, effective_days, in_window, kinds, parts, stay, treated_as, weight as room_weight, zone_rules
from music import Music, VirtualSpeakers
from shutters import SHUT, Shutters, VirtualShutters
from sun import elevation

MIN = 60.0
NORMAL, CLEAN, BED, BEDPREP, WAKE, NIGHT, NIGHT_RETURN, OUT = (
    "normal", "clean", "bed", "bedprep", "wake", "night", "night_return", "out")
BATH = ("bathroom", "toilet")
STAY_VISITING = 60            # percent; visitors go to another room there, instead of home


ON_AFTER = {"night": (2, 20), "ambient": (5, 300), "tv": (10, 60)}        # seconds until a lamp with a role is switched
OFF_AFTER = {"night": (5, 60), "ambient": (5, 300), "tv": (1, 8)}


def _evening(clock):
    """Seconds after noon; times in the morning belong to the evening before."""
    return ((int(clock[:2]) * 60 + int(clock[3:]) - 720) % 1440 or 1440) * 60


class Person:
    def __init__(self, cfg):
        self.cfg = cfg
        self.id = cfg["id"]
        self.room = None
        self.kind = None          # what the current room is used as: one of its types
        self.mode = "stay"        # stay | leaving | sleep | out
        self.until = 0.0
        self.path = []            # rooms still to walk through
        self.target = None
        self.queue = []           # planned (room, purpose) after the current one
        self.purpose = NORMAL
        self.transit = False      # only passing through the current room
        self.recheck = None       # when to react to dusk or dawn
        self.bed_done = False
        self.tripped = False
        self.trip_at = None
        self.back = 0.0           # when to come home
        self.in_bed = None        # room where the person spends the night, also during a trip to the toilet
        self.tv = False           # watching television in the current room
        self.checked = set()      # rooms checked before going to bed or out
        self.visited = {}         # room -> last arrival
        self.own = self.area = frozenset()        # rooms of the zone of the person, and those they may enter besides


class Engine:
    def __init__(self, cfg, lamps, tz, lat, lon, now, rng=None, covers=None, speakers=None, sense=lambda zone: None, occupied=frozenset()):
        """sense(zone id): whether it is dark there according to a sensor, None if that is not known."""
        self.lamps, self.tz, self.lat, self.lon = lamps, tz, lat, lon
        self.rng = rng or random.Random()
        self.seed = self.rng.random()
        self.pending = {}         # entity_id -> (time, on)
        self.forgotten = {}       # room_id -> time from which somebody comes to switch off
        self.duty = set()         # lamps with a role that are on because of it
        self.roles = {}           # lamp -> (room, night, ambient or tv, chance of normal use)
        self.occupied = occupied  # rooms with real people: ghosts neither enter them nor touch their lamps
        self.hands = set()        # lamps real people have switched on: left alone until they are off again
        self.meddled = {}         # lamps the user has switched on that nobody would look after -> when they go off by themselves, None: like any other light
        self.got_up = {}          # room_id -> how often somebody got up tonight because of its light
        self.log = deque(maxlen=200)
        self.log_count = 0
        self.people = {}
        self.now = now
        self._dark_at = None
        self.sense = sense
        self.light = {}           # zone id -> (whether it is dark, whether lamps may be on at this hour)
        self.shutters = Shutters(self, covers if covers is not None else VirtualShutters())
        self.music = Music(self, speakers or VirtualSpeakers())
        self.update_config(cfg, now)

    # ---------------------------------------------------------------- setup
    def update_config(self, cfg, now):
        reach = self._reach()
        self.settings, self.day_as = cfg["settings"], cfg["day_as"]
        self.rooms = {r["id"]: r for r in cfg["rooms"]}
        self.kinds = {r["id"]: kinds(r) for r in cfg["rooms"]}
        self.days = {r["id"]: {p["type"]: effective_days(cfg, p) for p in parts(r)} for r in cfg["rooms"]}
        self.neighbours = {r: [] for r in self.rooms}
        for a, b in connections(cfg):
            self.neighbours[a].append(b)
            self.neighbours[b].append(a)
        self._dark_at = None
        self.rules = zone_rules(cfg)
        self.light = {z: self.light[z] if z in self.light else self._light(z, now) for z in self.rules}       # changes take effect with the next step
        self.forgotten = {r: t for r, t in self.forgotten.items() if r in self.rooms}
        known = {lamp["entity_id"] for r in self.rooms.values() for lamp in r["lamps"]}
        self.pending = {e: v for e, v in self.pending.items() if e in known}
        self.meddled = {e: v for e, v in self.meddled.items() if e in known}
        before, self.roles = self.roles, {lamp["entity_id"]: (i, lamp["role"] or "night", 0 if lamp["role"] == "ambient" else lamp["chance"]) for i, r in self.rooms.items() for lamp in r["lamps"] if lamp["role"] or lamp["night"] == "on"}
        self.until = {lamp["entity_id"]: _evening(lamp["until"]) for r in self.rooms.values() for lamp in r["lamps"] if lamp["role"] == "ambient"}
        self.screens = {room for room, role, _ in self.roles.values() if role == "tv"}
        self.beds = self._of_type("bedroom") | {c["bedroom"] for c in cfg["persons"]}
        # Lamps with no use besides their role that are on already: if it is not their time, they go off.
        self.duty = {e for e in self.duty if e in self.roles} | {e for e, (_, role, chance) in self.roles.items() if role != "night" and not chance and before.get(e, (0, 0))[1] != role and self.is_on(e)}
        self.shutters.update_config()
        self.music.update_config()
        old, self.people = self.people, {}
        for c in cfg["persons"]:
            p, (own, area) = old.get(c["id"]), self._land(c)
            if not own:
                continue          # nowhere to live
            if p and p.room in area:
                p.cfg, p.own, p.area = c, own, area
                p.in_bed = p.in_bed if p.in_bed in area else p.room if p.mode == "sleep" else None
                p.queue = [q for q in p.queue if q[0] in area]
                if p.path and not self._path_valid(p):
                    p.path, p.target, p.mode, p.until = [], None, "stay", now + 1
                    p.transit = False
                if p.mode == "sleep":
                    p.until = now
                elif p.mode == "out":
                    p.until = self._away(p, now) or now
                self.people[p.id] = p
            else:
                p = Person(c)
                p.own, p.area = own, area
                self.people[p.id] = self._place(p, now)
        for room in reach - self._reach():        # nobody can come and switch off the light any more
            if room in self.rooms and room not in self.occupied and self._lit(room):
                self._all_off(room, now)
                self._note(now, "off_cut", None, room)

    def _reach(self):
        """Rooms somebody can get to, as soon as no real people are in the way."""
        return {r for p in self.people.values() for r in self._distances(p.room, p, frozenset())}

    def _all_off(self, room, now):
        """Nobody is there to do it, so not all rooms at the same moment."""
        for lamp in self._burning(room):
            self.pending[lamp["entity_id"]] = (now + self.rng.uniform(0, 3 * MIN), False)
        self.forgotten.pop(room, None)

    def _land(self, c):
        """Rooms of the zone of a person, and all that they may enter. Shared rooms belong to each of their zones."""
        if c["zone"] is None:
            every = frozenset(self.rooms)
            return every, every
        own = frozenset(i for i, r in self.rooms.items() if c["zone"] in r["zones"])
        return own, own | {i for i, r in self.rooms.items() if any(z in r["zones"] for z in c["visits"])}

    def _mates(self, p):
        """The others who live in the same zone."""
        return [o for o in self.people.values() if o is not p and o.cfg["zone"] == p.cfg["zone"]]

    def _users(self, room):
        """People for whom this room is part of their home."""
        return [p for p in self.people.values() if room in p.own]

    def _keepers(self, room):
        """Who looks after a light that was left on: the residents, or visitors where nobody lives, such as in a cellar."""
        return self._users(room) or [p for p in self.people.values() if room in p.area]

    def _path_valid(self, p):
        chain = [p.room, *p.path]
        return all(b in self.neighbours.get(a, ()) and b in p.area for a, b in zip(chain, chain[1:]))

    def _place(self, p, now):
        """Put a person somewhere sensible when the simulation starts."""
        doors = self._of_type("door")
        best = lambda rooms: max(rooms, key=lambda r: (r not in self.occupied, r not in doors, len(self._distances(r, p))))
        p.room = self._bedroom(p) or best(r for r in self.rooms if r in p.own)
        back = self._away(p, now)
        if back and self._door(p):
            p.room, p.mode, p.until = self._door(p), "out", back
        elif self._awake(p, now):
            p.room = self._choose(p, now) or p.room
            if p.room in self.occupied:           # nobody appears next to a real person
                p.room = best(r for r in self.rooms if r in p.own)
            p.purpose = NORMAL
            p.until = now + self.rng.uniform(1, 45)
            p.queue = [(p.room, NORMAL)]  # "arrives" in this room, light included
        else:
            p.mode, p.bed_done, p.until, p.in_bed = "sleep", True, now, p.room
        return p

    # ------------------------------------------------------------- schedule
    def weekday(self, day):
        """Of a date or local time; public holidays may count as Sunday."""
        return treated_as(self.day_as, day)

    def _moment(self, p, day, key):
        rng = random.Random(f"{self.seed}{p.id}{day}{key}")
        hour, minute = map(int, p.cfg[key][self.weekday(day)].split(":"))
        base = datetime.combine(day, time(hour, minute), self.tz).timestamp()
        return base + rng.uniform(-1, 1) * p.cfg["jitter"] * MIN

    def _next_day(self, moment):
        """The same time of day one day later, also when the clocks change in between."""
        return (datetime.fromtimestamp(moment, self.tz) + timedelta(days=1)).timestamp()

    def _window(self, p, day):
        wake, weekday = self._moment(p, day, "wake"), self.weekday(day)
        sleep = self._moment(p, day, "sleep")
        if p.cfg["sleep"][weekday] <= p.cfg["wake"][weekday]:  # after midnight
            sleep = self._next_day(sleep)
        return wake, sleep

    def _awake(self, p, now):
        """Bedtime if the person should be up now, otherwise None."""
        today = datetime.fromtimestamp(now, self.tz).date()
        windows = (self._window(p, today + timedelta(days=d)) for d in (-1, 0, 1))       # who gets up at 0:10 may do so before midnight
        return max((s for w, s in windows if w <= now < s), default=None)

    def _outings(self, p, day):
        """Times away from home on this day as (start, end)."""
        (wake, sleep), weekday = self._window(p, day), self.weekday(day)
        result, free = [], [(wake + 60 * MIN, sleep - 60 * MIN)]
        if p.cfg["out"] and weekday in p.cfg["out_days"] \
                and random.Random(f"{self.seed}{p.id}{day}out").random() * 100 < p.cfg["out_percent"][weekday]:
            start, end = self._moment(p, day, "out_from"), self._moment(p, day, "out_to")
            if p.cfg["out_to"][weekday] <= p.cfg["out_from"][weekday]:
                end = self._next_day(end)
            if start < wake and self._next_day(start) < sleep:   # up at night, leaves after midnight
                start, end = self._next_day(start), self._next_day(end)
            start = max(start, wake + 20 * MIN)
            if start < sleep and end - start > 10 * MIN:
                result.append((start, end))
                free = [(free[0][0], start - 30 * MIN), (end + 30 * MIN, free[0][1])]
        rng = random.Random(f"{self.seed}{p.id}{day}errand")
        if rng.random() * 100 < p.cfg["errand_percent"]:
            length = max(20, min(240, rng.gauss(90, 45))) * MIN
            free = [(a, b - length) for a, b in free if b - length > a]
            if free:
                a, b = rng.choices(free, [b - a for a, b in free])[0]
                start = rng.uniform(a, b)
                result.append((start, start + length))
        return result

    def _all_outings(self, p, now):
        today = datetime.fromtimestamp(now, self.tz).date()
        return [o for d in (-1, 0, 1) for o in self._outings(p, today + timedelta(days=d))]

    def _away(self, p, now):
        """Time to come back if the person should be out now, otherwise None."""
        return max((b for a, b in self._all_outings(p, now) if a <= now < b - 5 * MIN), default=None)

    def _next_change(self, p, now):
        """Next bedtime or departure: ends the current stay."""
        times = [self._awake(p, now)]
        if self._door(p):
            times += [a for a, _ in self._all_outings(p, now) if a > now]
        return min((t for t in times if t), default=None)

    def _next_wake(self, p, now):
        today = datetime.fromtimestamp(now, self.tz).date()
        wakes = (self._moment(p, today + timedelta(days=d), "wake") for d in range(-1, 3))
        return min(w for w in wakes if w > now)

    @property
    def dark(self):
        """Whether it is dark anywhere."""
        return any(dark for dark, _ in self.light.values())

    def _zones_of(self, room):
        return self.rooms[room]["zones"] or (None,)

    def _light(self, zone, now):
        rules = self.rules[zone]
        dark = self.sense(zone) if rules["darkness"] else None
        return self._is_dark(now) if dark is None else dark, not rules["window"] or in_window(rules["window"], datetime.fromtimestamp(now, self.tz), self.day_as)

    def _open(self, room):
        """Whether lamps may be on in the room at this hour. A shared room goes by the zone that allows more."""
        return any(self.light[z][1] for z in self._zones_of(room))

    def _light_changes(self, now):
        """Dusk, dawn, or the hours for lamps begin or end somewhere."""
        before, self.light = self.light, {z: self._light(z, now) for z in self.rules}
        changed = {z for z, state in self.light.items() if state != before.get(z, state)}
        if not changed:
            return
        for p in self.people.values():
            if changed.intersection(self._zones_of(p.room)):
                p.recheck = now + self.rng.uniform(0, 15 * MIN)
        for room in self.rooms:
            if not self._open(room) and changed.intersection(self._zones_of(room)) and self._lit(room) and room not in self.occupied:
                self._all_off(room, now)
                self._note(now, "off_window", None, room)

    def _is_dark(self, now):
        if self._dark_at is None or abs(now - self._dark_at) >= MIN:
            self._dark_at = now
            self._dark = elevation(now, self.lat, self.lon) < self.settings["sun_elevation"]
        return self._dark

    # ---------------------------------------------------------------- rooms
    def _distances(self, start, p, closed=None):
        """Breadth-first search: room -> predecessor for everything this person can reach."""
        prev, todo, closed = {start: None}, deque([start]), self.occupied if closed is None else closed
        while todo:
            room = todo.popleft()
            if room != start and self.rooms[room]["type"] == "door":
                continue          # no short cut through the front door
            for n in self.neighbours[room]:
                if n not in prev and n in p.area and n not in closed:
                    prev[n] = room
                    todo.append(n)
        return prev

    def _route(self, p, goal):
        """Rooms on the way of a person, None if there is none."""
        prev = self._distances(p.room, p)
        if goal not in prev:
            return None
        path = []
        while goal != p.room:
            path.append(goal)
            goal = prev[goal]
        return path[::-1]

    def _nearest(self, p, rooms):
        order = list(self._distances(p.room, p))  # BFS order = by distance
        return next((r for r in order if r in rooms), None)

    def _nearest_at_home(self, p, rooms):
        """Only visitors who find nothing at home use the rooms of others."""
        useful = {r for r in rooms if self._usable(r)}
        return self._nearest(p, useful & p.own) or self._nearest(p, useful) or self._nearest(p, rooms & p.own) or self._nearest(p, rooms)

    def _usable(self, room):
        """Whether a visit would show: not if all lamps of the room are missing at the moment."""
        r = self.rooms[room]
        return not r.get("unused") and (not r["lamps"] or any(self.lamps.get(l["entity_id"]) is not None for l in r["lamps"]))

    def _of_type(self, *types):
        return {i for i, own in self.kinds.items() if any(k in types for k in own)}

    def _bedroom(self, p):
        if p.cfg["bedroom"] in p.own:
            return p.cfg["bedroom"]
        beds = self._of_type("bedroom") & p.own
        return self._nearest(p, beds) if p.room else next((r for r in self.rooms if r in beds), None)

    def _bath(self, p):
        """Where somebody washes: a bathroom, or a toilet if there is none."""
        return self._nearest_at_home(p, (self._of_type("bathroom") & p.area) or self._of_type("toilet"))

    def _door(self, p):
        return self._nearest(p, self._of_type("door"))

    def _corridor(self, room):
        return any(ROOM_TYPES[k].get("corridor", False) for k in self.kinds[room])

    def _awake_in(self, room, but=None):
        """Awake people in the room who are not already on their way out."""
        return [p for p in self.people.values()
                if p is not but and p.room == room and p.mode == "stay"]

    # ---------------------------------------------------------------- lamps
    def is_on(self, entity):
        """State as it will be once queued switching is done."""
        return self.pending[entity][1] if entity in self.pending else self.lamps.get(entity)

    def _burning(self, room):
        """Lamps that are on, apart from night lights on duty and lamps nobody switches: those neither replace the light nor count as forgotten.
        Lamps switched on by real people are none of our business either."""
        return [l for l in self.rooms[room]["lamps"] if ((l["chance"] or not l["role"]) and l["role"] != "ambient" or l["entity_id"] in self.meddled)
                and l["entity_id"] not in self.duty and l["entity_id"] not in self.hands and self.is_on(l["entity_id"])]

    def _lit(self, room):
        return bool(self._burning(room))

    def _bright(self, room):
        """Whoever comes in needs no further lamp."""
        return self._lit(room) or any(l["entity_id"] in self.hands for l in self.rooms[room]["lamps"])

    def occupy(self, rooms):
        """Real people are in these rooms."""
        for lamp in (l for r in rooms - self.occupied if r in self.rooms for l in self.rooms[r]["lamps"]):
            self.pending.pop(lamp["entity_id"], None)
        self.occupied = rooms

    def _may_stay(self, room):
        """Only lamps are on that may be left on while people are asleep."""
        return all(l["night"] == "may" for l in self._burning(room))

    def _needs_light(self, room):
        inside = self.rooms[room]["windowless"]
        return any(hours and (dark or inside) for dark, hours in (self.light[z] for z in self._zones_of(room))) and not self.shutters.shaded(room)

    def _switch_on(self, room, now, person):
        lamps = [l for l in self.rooms[room]["lamps"] if room not in self.occupied and l["chance"] and l["role"] != "ambient" and l["entity_id"] not in self.duty and l["entity_id"] not in self.hands and self.lamps.get(l["entity_id"]) is not None]
        if not lamps:
            return now
        chosen = [l for l in lamps if self.rng.random() * 100 < l["chance"]]
        chosen = chosen or self.rng.choices(lamps, [l["chance"] for l in lamps])
        t = now
        for lamp in chosen:
            t += self.rng.uniform(0.3, 2.5)
            self.pending[lamp["entity_id"]] = (t, True)
        self._note(now, "on", person, room)
        return t

    def _switch_off(self, room, now, person, code=None, keep=()):
        t = now
        if room in self.occupied:
            return t
        for lamp in self._burning(room):
            if lamp["entity_id"] not in keep:
                t += self.rng.uniform(0.3, 1.5)
                self.pending[lamp["entity_id"]] = (t, False)
        was_forgotten = self.forgotten.pop(room, None) is not None
        self._note(now, code or ("off_forgotten" if was_forgotten else "off"), person, room)
        return t

    def _flush(self, now):
        for entity, (t, on) in sorted(self.pending.items(), key=lambda i: i[1][0]):
            if t <= now:
                del self.pending[entity]
                self.lamps.set(entity, on)

    def _note(self, now, code, person, room, **more):
        self.log_count += 1
        self.log.append({"n": self.log_count, "t": now, "code": code,
                         "person": person.cfg["name"] if person else "", "room": self.rooms[room]["name"], **more})

    # ----------------------------------------------------------- behaviour
    def step(self, now):
        self.now = now
        self._light_changes(now)
        self._flush(now)
        self.shutters.step(now)
        for p in self.people.values():
            if p.recheck is not None and p.recheck <= now:
                p.recheck = None
                if p.mode == "stay" and not p.transit:
                    self._adjust_light(p, now)
            for _ in range(20):
                if p.until > now:
                    break
                self._advance(p, now)
        if self.roles:
            self._switch_roles(now)
        for entity, end in list(self.meddled.items()):
            if entity in self.duty or not self.is_on(entity):
                del self.meddled[entity]
            elif end is not None and end <= now:
                self.pending[entity] = (now, False)
        for room in self.rooms:
            if not self._lit(room) or room in self.occupied:
                self.forgotten.pop(room, None)
            elif room not in self.forgotten and not any(
                    p.room == room and p.mode != "sleep" for p in self.people.values()):
                # Already on at the start, or switched on by someone else.
                self.forgotten[room] = now + self._forget_time()
        if self.settings["night_lights_off"]:
            self._night_lights(now)
        self._flush(now)
        self.music.step(now)

    def _due(self, entity, room, role, now, asleep):
        """Night lights are on while somebody is in bed, in bedrooms only for those who sleep there. Ambient ones from dusk
        until a set time, whoever is at home. Those of the television while somebody watches."""
        if role == "ambient":
            return (now + self.tz_offset - 43200) % 86400 < self.until[entity] and any(all(self.light[z]) for z in self._zones_of(room)) and not self.shutters.shaded(room)
        if not self._needs_light(room):
            return False
        if role == "tv":
            return any(p.tv and p.room == room and p.mode == "stay" for p in self.people.values())
        return room in asleep if room in self.beds else any(p.in_bed for p in self._users(room))

    def _switch_roles(self, now):
        asleep = {p.in_bed for p in self.people.values() if p.in_bed}
        self.tz_offset = datetime.fromtimestamp(now, self.tz).utcoffset().total_seconds() if self.until else 0
        due = {e for e, (room, role, _) in self.roles.items() if self._due(e, room, role, now, asleep)}
        rooms = {}
        for entity in sorted(self.duty ^ due):
            room, role, chance = self.roles[entity]
            if room in self.occupied or entity in self.hands:
                continue
            if entity in self.duty:
                self.duty.discard(entity)
                if self.is_on(entity) and not (chance and self._awake_in(room) and self._needs_light(room)):    # else it is an ordinary lamp again
                    self.pending[entity] = (now + self.rng.uniform(*OFF_AFTER[role]), False)
                    rooms[room, role] = role + "_off"
            elif self.lamps.get(entity) is not None:
                on = self.is_on(entity)
                self.duty.add(entity)
                if not on:
                    self.pending[entity] = (now + self.rng.uniform(*ON_AFTER[role]), True)
                    rooms[room, role] = role + "_on"
        for (room, _), code in rooms.items():
            self._note(now, code, None, room)

    def _left_on(self, p, now):
        """Lamps this person leaves on although people are asleep: only those that may be, as often as light is forgotten here."""
        lamps = {l["entity_id"] for l in self._burning(p.room) if l["night"] == "may"}
        if not lamps or self._awake(p, now) and not any(o.mode == "sleep" for o in self._mates(p)):
            return set()
        return lamps if self.rng.random() * 100 < self._forgets(p.room) else set()

    def _leave_on(self, p, now, lamps):
        """Switches off the other lamps of the room."""
        t = self._switch_off(p.room, now, p, keep=lamps) if any(l["entity_id"] not in lamps for l in self._burning(p.room)) else now
        if p.room not in self.forgotten:
            self.forgotten[p.room] = now + self._forget_time()
            self._note(now, "forgot", p, p.room)
        return t

    def _careful(self, p, now):
        """At night nobody forgets a light. Night is as soon as one person sleeps, or not before all do who are at home."""
        if not self.settings["night_lights_off"]:
            return False
        if self.settings["night_lights_from"] == "all":
            return not self._awake(p, now) and all(o.in_bed or o.mode == "out" for o in self._mates(p))
        return not self._awake(p, now) or any(o.mode == "sleep" for o in self._mates(p))

    def _night_lights(self, now):
        """While somebody is asleep no light stays on in an empty room. If need be, one of the sleepers gets up."""
        if not any(p.mode == "sleep" for p in self.people.values()):
            self.got_up.clear()
            return
        for room, due in list(self.forgotten.items()):
            users = self._keepers(room)
            sleepers = [p for p in users if p.mode == "sleep"]
            if not sleepers or self.settings["night_lights_from"] == "all" and not all(p.in_bed or p.mode == "out" for p in users):
                continue
            if due > now + 5 * MIN and not self._may_stay(room):
                due = self.forgotten[room] = now + self.rng.uniform(1, 5) * MIN
            if due > now or self._may_stay(room) or self._awake_in(room) \
                    or any(p.target == room or (room, CLEAN) in p.queue for p in self.people.values() if p.mode != "sleep"):
                continue
            up = [p for p in users if p.mode not in ("sleep", "out")]
            free = [p for p in up if p.mode == "stay" and not p.transit and not p.queue and p.purpose == NORMAL and p.until > now]
            if not up and self.got_up.get(room, 0) < 3:         # it may be switched on again and again by something else
                free, self.got_up[room] = sleepers, self.got_up.get(room, 0) + 1
            ways = [(len(way), n) for n, p in enumerate(free) for way in [self._route(p, room)] if way is not None]
            if not ways:
                continue
            p = free[min(ways)[1]]
            p.queue, p.until = [(room, CLEAN), (p.room, NIGHT_RETURN if p.mode == "sleep" else NORMAL)], now
            if p.mode == "sleep":
                p.mode = "stay"

    def _forgets(self, room):
        own = self.rooms[room]["forget"]
        return self.settings["forget_percent"] if own is None else own

    def _forget_time(self):
        mean = self.settings["forget_minutes"] * MIN
        return min(self.rng.expovariate(1 / mean), 4 * mean)

    def _adjust_light(self, p, now):
        needed = self._needs_light(p.room)
        if needed and not self._bright(p.room):
            self._switch_on(p.room, now, p)
        elif not needed and self._lit(p.room):
            self._switch_off(p.room, now, p)

    def _dwell(self, room, now, kind=None):
        kind = kind if kind in self.kinds[room] else self.kinds[room][0]
        mean, sd = stay(kind, self.days[room][kind], datetime.fromtimestamp(now, self.tz), self.day_as)
        value = self.rng.gauss(mean, sd)
        return max(mean * 0.1, mean - 2 * sd, min(mean + 2 * sd, value)) * MIN

    def _advance(self, p, now):
        if p.mode == "sleep":
            self._sleep_over(p, now)
        elif p.mode == "out":
            p.mode, p.purpose, p.until = "stay", NORMAL, now + self.rng.uniform(5, 20)
            self._note(now, "back", p, p.room)
        elif p.mode == "leaving":
            self._enter_next(p, now)
        elif p.path:              # was passing through
            self._leave(p, now)
        else:
            step = self._decide(p, now)
            if step is None:
                self._fall_asleep(p, now)
            else:
                self._go(p, now, *step)

    def _go(self, p, now, target, purpose):
        path = self._route(p, target)
        p.purpose, p.target = purpose, target
        if path is None:          # not reachable: stay a little longer
            p.until = now + self._dwell(p.room, now, p.kind)
        elif not path:
            self._arrive(p, now, stayed=p.kind is not None and len(self.kinds[p.room]) > 1)
        else:
            p.path = path
            self._leave(p, now)

    def _decide(self, p, now):
        """Next (room, purpose), or None to fall asleep here."""
        if p.queue:
            return p.queue.pop(0)
        awake = self._awake(p, now)
        back = self._away(p, now) if awake else None
        door = self._door(p) if back else None
        closing = not awake or bool(door)     # about to go to bed or out
        if awake:
            p.in_bed = None
        if not closing:
            p.checked.clear()
        alone = not any(o.mode not in ("sleep", "out") for o in self._mates(p))
        dirty = {r for r, due in self.forgotten.items()
                 if p in self._keepers(r) and (due <= now or closing) and r not in p.checked and self._lit(r) and not self._awake_in(r) and (awake or not self._may_stay(r))
                 and not any(o is not p and o.target == r for o in self.people.values() if o.mode != "sleep")}
        if awake:
            p.bed_done = False
            goal = self._nearest(p, dirty - {p.room})
            if door:
                if alone and goal:            # last one out checks the lights
                    p.checked.add(goal)
                    return goal, CLEAN
                shut = self.shutters.last_round(p, now, leaving=True) if alone else None
                if shut:
                    return shut, SHUT
                p.back = back
                return door, OUT
            if goal:
                return goal, CLEAN
            goal = self._choose(p, now)
            return (goal, NORMAL) if goal else (p.room, NORMAL)
        if alone:
            goal = self._nearest(p, dirty - {p.room})   # last one up checks the lights
            if goal:
                p.checked.add(goal)
                return goal, CLEAN
            shut = self.shutters.last_round(p, now, leaving=False)
            if shut:
                return shut, SHUT
        bed = self._bedroom(p)
        if bed is None or self._route(p, bed) is None:
            bed = p.room
        if not p.bed_done:
            p.bed_done = True
            bath = self._bath(p)
            if bath and bath != p.room and self.rng.random() < 0.7:
                p.queue = [(bed, BED)]
                return bath, BEDPREP
            return bed, BED
        return None if p.room == bed else (bed, BED)

    def _choose(self, p, now):
        local = datetime.fromtimestamp(now, self.tz)
        rooms, weights = [], []
        for room in self._distances(p.room, p):
            # In the current room only a change to another of its types counts.
            but = () if room != p.room else (p.kind,) if p.kind in self.kinds[room] else self.kinds[room]
            weight = sum(self._uses(p, room, local, now, but).values())
            sleeper = any(o is not p and o.room == room and o.mode == "sleep" for o in self.people.values())
            if weight > 0 and not sleeper and self._usable(room):
                rooms.append(room)
                weights.append(weight)
        if p.area != p.own:       # a visit to another zone, or back home
            visit = self.rng.random() * 100 < (p.cfg["visit_percent"] if p.room in p.own else STAY_VISITING)
            chosen = [(r, w) for r, w in zip(rooms, weights) if (r not in p.own) == visit and not (visit and "bedroom" in self.kinds[r])]
            chosen = chosen or [(r, w) for r, w in zip(rooms, weights) if r in p.own]
            rooms, weights = [r for r, _ in chosen], [w for _, w in chosen]
        return self.rng.choices(rooms, weights)[0] if rooms else None

    def _uses(self, p, room, local, now, but=()):
        """Weight of each type of a room for this person."""
        result = {}
        for kind in self.kinds[room]:
            if kind in but:
                continue
            weight = room_weight(kind, self.days[room][kind], local, self.day_as)
            if kind in BATH:
                if any(o is not p and room in (o.room, o.target) for o in self.people.values()):
                    weight = 0
                elif room in p.visited:
                    weight *= min(1, (now - p.visited[room]) / (120 * MIN))
            result[kind] = weight
        return result

    def _use(self, p, now):
        """What the person who has just arrived wants to do in the room."""
        own = self.kinds[p.room]
        if len(own) == 1:
            return own[0]
        wanted = {BED: ("bedroom",), NIGHT_RETURN: ("bedroom",), BEDPREP: BATH, WAKE: BATH, NIGHT: BATH[::-1]}.get(p.purpose, ())
        for kind in wanted:
            if kind in own:
                return kind
        uses = self._uses(p, p.room, datetime.fromtimestamp(now, self.tz), now, (p.kind,))
        return self.rng.choices(list(uses), list(uses.values()))[0] if sum(uses.values()) > 0 else p.kind if p.kind in own else own[0]

    def _leave(self, p, now):
        """Deal with the light of the current room, then walk on."""
        room, t = p.room, now
        returning = p.purpose == SHUT and (room, NORMAL) in p.queue      # just seeing to the shutters
        if self._lit(room) and room not in self.occupied and not returning and not self._awake_in(room, but=p):
            left = self._left_on(p, now)
            if left:
                p.mode, p.until = "leaving", self._leave_on(p, now, left) + 1
                return
            if self._careful(p, now):
                off = True
            elif p.transit and room in self.forgotten:
                off = self.rng.random() < 0.5         # passer-by may notice
            else:
                off = p.purpose != NORMAL or self.rng.random() * 100 >= self._forgets(room)
            if off:
                t = self._switch_off(room, now, p)
            elif room not in self.forgotten:
                self.forgotten[room] = now + self._forget_time()
                self._note(now, "forgot", p, room)
        p.mode, p.until = "leaving", t + 1

    def _enter_next(self, p, now):
        if p.path[0] in self.occupied:             # a real person has got there first
            p.path, p.target, p.mode, p.transit, p.purpose = [], None, "stay", False, NORMAL
            p.queue = [q for q in p.queue if q[0] not in self.occupied]
            p.until = now + self.rng.uniform(20, 120)
            return
        p.room, p.kind = p.path.pop(0), None
        p.mode, p.tv = "stay", False
        p.transit = bool(p.path)
        if not p.transit:
            self._arrive(p, now)
            return
        p.until = now + self.rng.uniform(5, 15)
        if self._corridor(p.room) and self._needs_light(p.room) and not self._bright(p.room):
            p.until = max(p.until, self._switch_on(p.room, now, p) + 2)

    def _arrive(self, p, now, stayed=False):
        p.mode, p.transit, p.target = "stay", False, None
        room = p.room
        if p.purpose == CLEAN:
            # Keeps the "forgotten" mark, so the log shows why the light goes off.
            p.until = now + self.rng.uniform(5, 20)
            if self._lit(room):
                p.until = self._switch_off(room, now + self.rng.uniform(2, 8), p) + 2
            return
        if p.purpose == SHUT:
            p.until = self.shutters.arrive(p, now)
            return
        if p.purpose == OUT:
            self._note(now, "out", p, room)
            p.mode, p.until, p.queue = "out", p.back, []
            return
        p.kind = self._use(p, now)
        if not stayed:
            self._note(now, "enter", p, room)
        if p.kind in BATH or len(self.kinds[room]) == 1:
            p.visited[room] = now
        self.forgotten.pop(room, None)
        if p.purpose == NIGHT_RETURN:
            p.until = now + self.rng.uniform(5, 20)
            return
        self._adjust_light(p, now)
        if p.purpose == BED:
            self.shutters.bedtime(p, now)
            p.until = now + self.rng.uniform(4, 15) * MIN
        elif p.purpose == NIGHT:
            p.until = now + self.rng.uniform(2, 5) * MIN
        else:
            p.until = now + max(10, self._dwell(room, now, p.kind))
            if room in self.screens and not p.tv and p.kind not in BATH and p.purpose == NORMAL:
                p.tv = any(o.tv and o.room == room for o in self._awake_in(room, but=p)) or self.rng.random() * 100 < self.settings["tv_percent"]
            change = self._next_change(p, now)
            if change:            # nobody starts a long evening right before bedtime
                p.until = min(p.until, change + self.rng.uniform(0, 8) * MIN)

    def _fall_asleep(self, p, now):
        room = p.room
        if room not in self.occupied and not self._awake_in(room, but=p) and not (room in self.forgotten and self._may_stay(room)):
            left = self._left_on(p, now)
            if left:
                p.until = self._leave_on(p, now, left) + 1
                return
            night = {l["entity_id"] for l in self.rooms[room]["lamps"] if l["night"] == "on"} if self._needs_light(room) else ()
            if any(l["entity_id"] not in night for l in self._burning(room)):
                p.until = self._switch_off(room, now, p, keep=night) + 1      # awake until the last lamp is off
                return
        self._note(now, "sleep", p, room)
        p.mode, p.in_bed, p.tv = "sleep", room, False
        wake = self._next_wake(p, now)
        p.trip_at = None
        if not p.tripped and self.rng.random() * 100 < self.settings["night_trip_percent"] and wake - now > 3 * 3600:
            p.trip_at = self.rng.uniform(now + 3600, wake - 3600)
        p.tripped = True
        p.until = p.trip_at or wake

    def _sleep_over(self, p, now):
        if self._awake(p, now):
            p.mode, p.purpose, p.transit = "stay", WAKE, False
            p.bed_done = p.tripped = False
            p.in_bed = None
            p.trip_at = None
            self._note(now, "wake", p, p.room)
            self.forgotten.pop(p.room, None)
            self.shutters.woke(p, now)
            if not any(o.room == p.room and o.mode == "sleep" for o in self.people.values()):
                self._adjust_light(p, now)
            p.until = now + self.rng.uniform(3, 10) * MIN
            bath = self._bath(p)
            p.queue = [(bath, WAKE)] if bath and bath != p.room and self.rng.random() < 0.8 else []
        elif p.trip_at and p.trip_at <= now:
            p.trip_at = None
            bath = self._nearest_at_home(p, self._of_type("toilet", "bathroom"))
            if bath and bath != p.room:
                p.mode = "stay"
                p.queue = [(p.room, NIGHT_RETURN)]
                self._go(p, now, bath, NIGHT)
            else:
                p.until = self._next_wake(p, now)
        else:
            p.until = min(p.trip_at or float("inf"), self._next_wake(p, now))

    def repair(self, entity):
        """Somebody else switched a lamp off that should be on: people in the room switch it on again."""
        if any(l["entity_id"] == entity for r in self.occupied if r in self.rooms for l in self.rooms[r]["lamps"]):
            return
        if entity in self.duty:
            self.pending[entity] = (self.now + self.rng.uniform(5, 40), True)
            return
        for p in self.people.values():
            if p.mode == "stay" and not p.transit and any(l["entity_id"] == entity for l in self.rooms[p.room]["lamps"]):
                p.recheck = self.now + self.rng.uniform(5, 40)

    # ------------------------------------------------------------- teasing
    def culprit(self, room):
        """Who gets the blame for what the user does in a room, None: it counts as forgotten."""
        return next((p for p in self._awake_in(room) if not p.transit), None)

    def meddle(self, room, entity, on, now, name):
        """The user switches a lamp, as if the ghost in the room had done it. In a room without one, a light that is on has been forgotten."""
        lamp, person = next(l for l in self.rooms[room]["lamps"] if l["entity_id"] == entity), self.culprit(room)
        self.pending.pop(entity, None)
        self.meddled.pop(entity, None)
        self.lamps.set(entity, on)
        if on and entity not in self.duty:
            end = None if room in self._reach() else now + self._forget_time()       # nobody will ever come
            if end or lamp["role"] == "ambient" or lamp["role"] and not lamp["chance"]:
                self.meddled[entity] = end
            if not person and room not in self.forgotten:
                self.forgotten[room] = now + self._forget_time()
        self._note(now, ("meddle_on" if on else "meddle_off") + ("" if person else "_alone"), person, room, what=name)

    # -------------------------------------------------------------- output
    def snapshot(self):
        return {
            "now": self.now, "dark": self.dark, "hours": any(hours for _, hours in self.light.values()),
            "people": [{"id": p.id, "room": p.room, "kind": p.kind, "sleep": p.mode == "sleep", "out": p.mode == "out", "tv": p.tv, "until": p.until}
                       for p in self.people.values()],
            "forgotten": [r for r in self.forgotten if self._lit(r)],
            "log": list(self.log)[-60:],
        }
