"""Derives curves and values from the lamp history of real everyday life.

Lamps only hint at where people are: lights stay on in empty rooms, and by day nobody needs them. So
this looks for the most plausible ways of the people through the rooms: a hidden Markov model per person
with the rooms as states, moving by the same rules as the simulation (frequency, length of stay,
connections). Ways are drawn at random given the lamps, values are estimated from the ways, and so on
(stochastic EM). Where the lamps say nothing, the current values prevail.

Runs as a process of its own: job as JSON on stdin, progress and result as JSON lines on stdout.
"""
from __future__ import annotations

import json
import math
import os
import random
import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict, deque
from datetime import datetime, time, timedelta
from statistics import mean, median
from zoneinfo import ZoneInfo

from engine import Engine
from model import (PROFILE_SCALE, PROFILES, ROOM_TYPES, SPREAD_MAX, STAY_MAX, STAY_MIN, connections, curve_at, effective_days, kinds,
                   normalize, part_key, parts as uses_of)
from sun import elevation

SWEEPS = 24
SLOTS = 48
AWAY = -1
FLICKER = 5                  # seconds; shorter changes are signals or bouncing switches
SCENE = 6                    # seconds; changes in several rooms within this time have one cause
# How much more likely somebody is in a room whose light is switched on, switched off (may be a motion
# sensor or a timer), stays off in the dark, is on (the last two per minute) ...
SWITCHED_ON, SWITCHED_OFF, UNLIT, LIT = 60, 15, 0.8, 1.02
# ... and the same for a move through a hallway, and per room on the way.
HALL_TOUCHED, HALL_UNLIT, HOP = 15, 0.5, 0.85
CALIBRATION = 8              # rounds of comparing with the simulation
BUDGET = 1.5e9               # limits the time for large homes and long periods
MIN_TOUCHES = 3              # per day, otherwise nobody was at home
GHOST_REST = 10              # minutes after the simulation until lamps count again


# ------------------------------------------------------------------ values as a proposal
def values_of(config):
    """All values that learning may change, in the format of a proposal."""
    return {
        "types": {t: config["types"].get(t) for t in {k for r in config["rooms"] for k in kinds(r)} if t != "door"},
        "rooms": {part_key(r, u): u["days"] for r in config["rooms"] if r["type"] != "door" for u in uses_of(r)},
        "lamps": {l["entity_id"]: l["chance"] for r in config["rooms"] for l in r["lamps"]},
        "dim": {l["entity_id"]: l["dim"] for r in config["rooms"] for l in r["lamps"]},
        "forget": {r["id"]: r["forget"] for r in config["rooms"] if r["type"] != "door"},
        "persons": {p["id"]: {k: p[k] for k in ("wake", "sleep", "jitter", "out", "out_days", "out_percent", "out_from", "out_to", "errand_percent")}
                    for p in config["persons"]},
        "settings": {k: config["settings"][k] for k in ("forget_percent", "forget_minutes", "night_trip_percent")},
    }


PARTS = {"usage": ("curve", "usage"), "stay": ("stay", "spread", "mean", "sd")}
PERSON_PARTS = {"times": ("wake", "sleep", "jitter"), "out": ("out", "out_days", "out_percent", "out_from", "out_to", "errand_percent")}


def merge(config, proposal, parts):
    """Configuration with the chosen parts of a proposal. Rooms, lamps and people that are gone are skipped."""
    config = json.loads(json.dumps(config))
    keys = [k for part, names in PARTS.items() if part in parts for k in names]

    def mixed(old, new):
        return {**old, **{k: v for k, v in new.items() if k in keys and k in old}}

    if keys:
        whole = len(keys) == sum(map(len, PARTS.values()))
        base = {part_key(r, u): effective_days(config, u) for r in config["rooms"] for u in uses_of(r)}
        for rtype, days in proposal["types"].items():
            if days:
                config["types"][rtype] = mixed(effective_days(config, {"type": rtype, "days": None}), days)
            elif whole:
                config["types"].pop(rtype, None)
        for room in config["rooms"]:
            for use in uses_of(room) if room["type"] != "door" else ():
                key = part_key(room, use)
                if key not in proposal["rooms"]:
                    continue
                days = proposal["rooms"][key]
                if days:
                    use["days"] = mixed(base[key], days)
                elif whole:
                    use["days"] = None
    if "lamps" in parts:
        for room in config["rooms"]:
            for lamp in room["lamps"]:
                lamp["chance"] = proposal["lamps"].get(lamp["entity_id"], lamp["chance"])
    if "dim" in parts:
        known = proposal.get("dim", {})             # missing in what was stored before 0.27
        for lamp in (l for r in config["rooms"] for l in r["lamps"]):
            lamp["dim"] = known.get(lamp["entity_id"], lamp["dim"])
    for part, names in PERSON_PARTS.items():
        for p in config["persons"] if part in parts else ():
            p.update({k: v for k, v in proposal["persons"].get(p["id"], {}).items() if k in names})
    if "forget" in parts:
        config["settings"].update(proposal["settings"])
        for room in config["rooms"]:
            room["forget"] = proposal["forget"].get(room["id"], room["forget"])
    return normalize(config)


# ------------------------------------------------------------------ helpers
def dim_range(rows, skip=(), least=3600, times=3):
    """Between which percent people have a lamp on: {"from", "to"}, None: always about full, or False if too little is known.
    rows: [time, state, brightness up to 255 or None], the last one ends it; skip: [from, to] not used by people."""
    spent, uses = {}, 0
    for (start, state, brightness), (end, *_) in zip(rows, rows[1:]):
        if state != "on" or not isinstance(brightness, (int, float)):
            continue
        rest = end - start - sum(max(0, min(end, b) - max(start, a)) for a, b in skip)
        if rest < 60:             # still on its way to another brightness
            continue
        percent = max(1, min(100, round(brightness / 2.55)))
        spent[percent], uses = spent.get(percent, 0) + rest, uses + 1
    total = sum(spent.values())
    if total < least or uses < times:
        return False
    seen, low, high = 0, None, 100
    for percent in sorted(spent):          # without the darkest and the brightest tenth of the time
        seen += spent[percent]
        if low is None and seen > total * 0.1:
            low = percent
        if seen >= total * 0.9:
            high = percent
            break
    low, high = max(1, low // 5 * 5), min(100, -(-high // 5) * 5)
    return None if low >= 95 else {"from": low, "to": high}


def shrink(count, total, prior, strength):
    """Share observed `count` of `total` times, pulled towards the prior."""
    return (count + strength * prior) / (total + strength)


def simplified(values, top, tolerance, limit=12):
    """Few curve points for 49 values at full and half hours."""
    chosen = {0, 48}
    while len(chosen) < limit:
        points = [[i / 2, values[i]] for i in sorted(chosen)]
        worst = max(range(49), key=lambda i: tolerance(values[i], curve_at(points, i / 2, top)))
        if tolerance(values[worst], curve_at(points, worst / 2, top)) < 1 or worst in chosen:
            break
        chosen.add(worst)
    return [[i / 2, round(values[i], 1)] for i in sorted(chosen)]


def group(day):
    return day >= 5


class Learner:
    def __init__(self, job, progress=lambda value: None, rng=None):
        self.cfg = normalize(job["config"])
        self.tz = ZoneInfo(job["time_zone"])
        self.lat, self.lon = job["latitude"], job["longitude"]
        self.per_day = bool(job.get("per_day"))
        self.people = {p: e for p, e in (job.get("people") or {}).items() if e}
        self.history = {e: sorted((float(t), s) for t, s in rows) for e, rows in job["history"].items()}
        self.helper = job.get("helper")
        self.tests = job.get("tests") or []        # live tests
        self.progress, self.rng = progress, rng or random.Random(1)
        self.sweeps = job.get("sweeps", SWEEPS)
        self.start, self.end = job["start"], job["end"]
        self.settings = self.cfg["settings"]
        self._layout()
        if not self.cfg["persons"] or not any(self.rooms[r]["lamps"] for r in self.places):
            raise LookupError("no_setup")

    # -------------------------------------------------------------- rooms and routes
    def _layout(self):
        rooms = {r["id"]: r for r in self.cfg["rooms"]}
        near = {r: [] for r in rooms}
        for a, b in connections(self.cfg):
            near[a].append(b)
            near[b].append(a)

        def search(start):
            prev, todo = {start: None}, deque([start])
            while todo:
                room = todo.popleft()
                for n in near[room] if room == start or rooms[room]["type"] != "door" else ():
                    if n not in prev:
                        prev[n] = room
                        todo.append(n)
            return prev

        halls = [r for r in rooms if all(ROOM_TYPES[k].get("corridor") for k in kinds(rooms[r]))]
        places = [r for r in rooms if r not in halls and rooms[r]["type"] != "door"]
        # Only what is connected takes part, like in the simulation.
        self.places = max(([p for p in places if p in search(s)] for s in places), key=len, default=[])
        self.halls = halls
        self.rooms, self.index = rooms, {r: i for i, r in enumerate(self.places)}
        n = len(self.places)
        self.hops = [[0] * n for _ in range(n)]
        self.via = [[frozenset()] * n for _ in range(n)]
        for a in self.places:
            prev = search(a)
            for b in self.places:
                room, steps, through = b, 0, set()
                while prev.get(room) is not None:
                    room = prev[room]
                    steps += 1
                    if room in halls:
                        through.add(room)
                self.hops[self.index[a]][self.index[b]] = steps
                self.via[self.index[a]][self.index[b]] = frozenset(through)
        self.beds = [self.index[r] for r in self.places if "bedroom" in kinds(rooms[r])]

    def bed_of(self, person):
        own = person["bedroom"]
        return self.index[own] if own in self.index else self.beds[0] if self.beds else None

    # -------------------------------------------------------------- lamps
    def local(self, ts):
        return datetime.fromtimestamp(ts, self.tz)

    def at(self, day, hour):
        return datetime.combine(day, time(), self.tz).timestamp() + hour * 3600

    def _read_lamps(self):
        """Changes per lamp as (time, on, sure): without outages, flicker and clocks."""
        self.room_of = {l["entity_id"]: r["id"] for r in self.cfg["rooms"] for l in r["lamps"]}
        starts = [rows[0][0] for e, rows in self.history.items() if rows and e in self.room_of]
        if not starts:
            raise LookupError("no_data")
        night_lights = {l["entity_id"] for r in self.cfg["rooms"] for l in r["lamps"] if l["night"] == "on"}
        first = max(self.start, min(starts))
        self.t0 = math.ceil(first / 1800) * 1800
        self.minutes = max(0, int((self.end - self.t0) // 60))
        self.changes, self.always_on, self.never_on = {}, [], []
        for lamp in self.room_of:
            states, on, gap = [], False, False
            for ts, state in self.history.get(lamp, []):
                if state in ("on", "off"):
                    if (state == "on") != on:
                        on = not on
                        states.append([ts, on, not gap])     # after an outage the time is not known
                    gap = False
                else:
                    gap = True
            steady = []
            for change in states:
                if steady and change[0] - steady[-1][0] < FLICKER:
                    steady.pop()
                else:
                    steady.append(change)
            total = sum(b[0] - a[0] for a, b in zip(steady, steady[1:] + [[self.end]]) if a[1])
            if total > 0.95 * (self.end - self.t0) or lamp in night_lights and self._all_night(steady):
                self.always_on.append(lamp)
                steady = []
            elif not any(c[1] for c in steady):
                self.never_on.append(lamp)
            self.changes[lamp] = steady

    def _all_night(self, changes):
        """On between 2 and 4 am in most nights: says nothing about people."""
        spans = [(a[0], b[0]) for a, b in zip(changes, changes[1:] + [[self.end]]) if a[1]]
        nights, day, last = [], self.local(self.t0).date(), self.local(self.end).date()
        while day <= last:
            a, b = self.at(day, 2), self.at(day, 4)
            if self.t0 <= a and b <= self.end:
                nights.append(sum(max(0, min(b, y) - max(a, x)) for x, y in spans) > (b - a) / 2)
            day += timedelta(days=1)
        return sum(nights) > len(nights) / 2

    def _clocked(self):
        """Changes that happen on many days at the same time of day or relative to the sun: automations."""
        days = max(1, self.minutes / 1440)
        need, found = max(3, 0.25 * days), set()
        self.timed_lamps = set()
        sun = {}

        def sunset(day, rising):
            if (day, rising) not in sun:
                a, b = self.at(day, 1 if rising else 13), self.at(day, 13 if rising else 24)
                for _ in range(16):
                    middle = (a + b) / 2
                    if (elevation(middle, self.lat, self.lon) > -0.8) == rising:
                        b = middle
                    else:
                        a = middle
                sun[day, rising] = a
            return sun[day, rising]

        for lamp, changes in self.changes.items():
            for on in (True, False):
                events = [(ts, self.local(ts)) for ts, state, sure in changes if state == on and sure]
                clocks = [[(m.hour * 3600 + m.minute * 60 + m.second, ts) for ts, m in events]]
                clocks += [[(ts - sunset(m.date(), rising), ts) for ts, m in events] for rising in (True, False)]
                for clock, width in zip(clocks, (20, 45, 45)):
                    clock.sort()
                    values = [c[0] for c in clock]
                    for value, ts in clock:
                        same = clock[bisect_left(values, value - width):bisect_right(values, value + width)]
                        if len({self.local(t).date() for _, t in same}) >= need:
                            found.add((lamp, ts))
                            self.timed_lamps.add(lamp)
        return found

    def _observe(self):
        """What the lamps and trackers show for every minute."""
        n = self.minutes
        clocked = self._clocked()
        self.lit = {r: bytearray(n) for r in self.rooms}
        self.touch = {r: {} for r in self.rooms}        # minute -> True if switched on
        self.wake_lights = []
        events = []
        for lamp, changes in self.changes.items():
            room = self.room_of[lamp]
            for (ts, on, sure), after in zip(changes, changes[1:] + [[self.end]]):
                if on:
                    a, b = max(0, self.minute(ts)), min(n, self.minute(after[0]))
                    if a < b:
                        self.lit[room][a:b] = b"\1" * (b - a)
                if not sure:
                    continue
                if (lamp, ts) in clocked:
                    if on and "bedroom" in kinds(self.rooms[room]):
                        self.wake_lights.append(ts)
                elif 0 <= self.minute(ts) < n:
                    events.append((ts, room, on))
        events.sort()
        self.wake_lights.sort()

        # The simulation must not learn from itself.
        self.masked = bytearray(n)
        rows = self.history.get(self.helper, [])
        for (ts, state), after in zip(rows, rows[1:] + [(self.end, "")]):
            if state == "on":
                a, b = max(0, self.minute(ts)), min(n, self.minute(after[0]) + GHOST_REST)
                if a < b:
                    self.masked[a:b] = b"\1" * (b - a)
        for begin, end in self.tests:
            a, b = max(0, self.minute(begin)), min(n, self.minute(end or begin) + GHOST_REST)
            if a < b:
                self.masked[a:b] = b"\1" * (b - a)
        events = [e for e in events if not self.masked[self.minute(e[0])]]

        self.activity = [e[0] for e in events]
        i = 0
        while i < len(events):                # one person can only be in one room
            j = i
            while j + 1 < len(events) and events[j + 1][0] - events[j][0] <= SCENE:
                j += 1
            here = {room for _, room, _ in events[i:j + 1]}
            if len(here - set(self.halls)) <= 1 and len(here) <= 2:
                for ts, room, on in events[i:j + 1]:
                    m = self.minute(ts)
                    self.touch[room][m] = on or self.touch[room].get(m, False)
            i = j + 1

        self.dark = bytearray(n)
        for m in range(0, n, 5):
            if elevation(self.t0 + m * 60, self.lat, self.lon) < self.settings["sun_elevation"]:
                self.dark[m:m + 5] = b"\1" * min(5, n - m)
        moments = [self.local(self.t0 + 1800 * h) for h in range(n // 30 + 1)]
        self.weekday = [m.weekday() for m in moments]
        self.slot = [m.hour * 2 + m.minute // 30 for m in moments]

        self.home = {}
        for p in self.cfg["persons"]:
            rows = self.history.get(self.people.get(p["id"]), [])
            if rows:
                self.home[p["id"]] = track = bytearray(b"\1" * n)     # 1 home, 0 away
                for (ts, state), after in zip(rows, rows[1:] + [(self.end, "")]):
                    a, b = max(0, self.minute(ts)), min(n, self.minute(after[0]))
                    if state not in ("home", "unknown", "unavailable") and a < b:
                        track[a:b] = bytes(b - a)

    def minute(self, ts):
        return int((ts - self.t0) // 60)

    # -------------------------------------------------------------- days and nights
    def _days(self):
        """Days that show everyday life."""
        first, last = self.local(self.t0).date(), self.local(self.end - 1).date()
        counts = Counter(self.local(ts).date() for ts in self.activity)
        self.days, self.skipped = [], {"quiet": 0, "ghost": 0}
        day = first
        while day <= last:
            a, b = max(0, self.minute(self.at(day, 0))), min(self.minutes, self.minute(self.at(day, 24)))
            seen = b - a
            ghost = sum(self.masked[a:b]) if seen > 0 else 0
            gone = [t[a:b] for t in self.home.values()] if len(self.home) == len(self.cfg["persons"]) else []
            if seen >= 360:
                if ghost > seen / 2:
                    self.skipped["ghost"] += 1
                elif counts[day] < MIN_TOUCHES or (gone and not sum(map(max, *gone) if len(gone) > 1 else gone[0]) > seen / 5):
                    self.skipped["quiet"] += 1
                else:
                    self.days.append(day)
            day += timedelta(days=1)
        if len(self.days) < 2:
            raise LookupError("too_few_days")
        cost = len(self.cfg["persons"]) * len(self.days) * 1000 * (len(self.places) + 6) ** 2 * self.sweeps
        if cost > BUDGET:
            self.sweeps = max(10, round(self.sweeps * BUDGET / cost))
            keep = max(14, round(len(self.days) * BUDGET / cost * SWEEPS / self.sweeps))
            self.days = self.days[-keep:]

    def _night(self, day):
        """(last activity, first activity, trips) of the night after an evening, None where unknown."""
        times = self.activity
        i = bisect_right(times, self.at(day, 27.5))         # 3:30
        if not 0 < i < len(times) or times[i] - times[i - 1] < 2 * 3600:
            low, high = bisect_left(times, self.at(day, 23)), bisect_right(times, self.at(day, 32))
            longest = max(range(max(1, low), min(high + 1, len(times))), key=lambda k: times[k] - times[k - 1], default=None)
            if longest is None or times[longest] - times[longest - 1] < 2 * 3600:
                return None, None, 0
            i = longest
        a, b, trips = i - 1, i, 0
        for _ in range(3):           # a short interruption is a trip to the toilet
            k = b
            while k + 1 < len(times) and times[k + 1] - times[b] < 900:
                k += 1
            if k + 1 < len(times) and times[k + 1] - times[k] > 5400 and times[k + 1] < self.at(day, 34) and times[b] < self.at(day, 29.5):
                b, trips = k + 1, trips + 1
            k = a
            while k > 0 and times[a] - times[k - 1] < 900:
                k -= 1
            if k > 0 and times[k] - times[k - 1] > 5400 and times[k - 1] > self.at(day, 21.5) and times[k] > self.at(day, 24.5):
                a, trips = k - 1, trips + 1
        bed = times[a] if self.at(day, 19) < times[a] < self.at(day, 29) else None
        wake = times[b] if self.at(day, 27) < times[b] < self.at(day, 36) else None
        if wake:
            k = bisect_left(self.wake_lights, wake - 3600)
            if k < len(self.wake_lights) and self.wake_lights[k] < wake:
                wake = self.wake_lights[k]
            elif elevation(wake - 2700, self.lat, self.lon) > self.settings["sun_elevation"]:
                wake = None          # already bright before: nobody needs a lamp to get up
        return bed, wake, trips

    def _first_to_bed(self, day, bed, expected):
        """When the bedroom light goes out for the first people to sleep, while others are still up."""
        first, last = max(1, self.minute(self.at(day, 20))), min(self.minute(bed), self.minutes - 1)
        ends = [m for i in self.beds for lit in (self.lit[self.places[i]],) for m in range(first, last + 1) if lit[m - 1] and not lit[m]]
        ends = sorted(self.t0 + m * 60 for m in ends)
        if not ends:
            return expected
        if bed - ends[-1] > 900:
            return ends[-1]
        # The last one used the bedroom light too, so look for the light of the others before.
        near = min(ends, key=lambda t: abs(t - expected))
        return near if abs(near - expected) < 2700 else expected

    def _routine(self):
        """Times to get up and go to bed, per night and as the usual values of each person."""
        persons = self.cfg["persons"]
        observed = {p["id"]: {"wake": [], "sleep": []} for p in persons}
        self.windows = {p["id"]: {} for p in persons}
        self.nights = self.night_trips = 0
        clock = lambda text: int(text[:2]) * 60 + int(text[3:])

        def usual(p, key, day):
            """Minutes after midnight of `day`."""
            value = clock(p[key][day.weekday()])
            return value + 1440 if key == "sleep" and value <= clock(p["wake"][day.weekday()]) else value

        def present(p, ts):
            track, m = self.home.get(p["id"]), self.minute(ts)
            return track is None or not 0 <= m < self.minutes or track[m]

        good = set(self.days)
        found = {}
        for day in sorted(good | {d - timedelta(days=1) for d in good}):
            bed, wake, trips = self._night(day)
            morning = day + timedelta(days=1)
            if bed and day in good:
                here = sorted((p for p in persons if present(p, bed)), key=lambda p: usual(p, "sleep", day))
                early = bed
                if len(here) > 1:
                    early = self._first_to_bed(day, bed, bed - 60 * min(90, usual(here[-1], "sleep", day) - usual(here[0], "sleep", day)))
                for i, p in enumerate(here):
                    share = i / (len(here) - 1) if len(here) > 1 else 1
                    found[p["id"], "sleep", day] = early + (bed - early) * share
            if wake and morning in good:
                here = sorted((p for p in persons if present(p, wake)), key=lambda p: usual(p, "wake", morning))
                for p in here:
                    later = usual(p, "wake", morning) - usual(here[0], "wake", morning)
                    found[p["id"], "wake", morning] = wake + 60 * min(45, later)
            elif bed and morning in good:
                # Up later than the lamps can tell. Leaving these days out would only keep the early ones.
                for p in persons:
                    observed[p["id"]]["wake"].append((morning.weekday(), math.inf))
            if bed and wake and day in good:
                self.nights += sum(present(p, bed) for p in persons)
                self.night_trips += trips
        for (pid, key, day), ts in found.items():
            # Brushing teeth and reading: the light goes out about 20 minutes after bedtime.
            observed[pid][key].append((day.weekday(), (ts - self.at(day, 0)) / 60 - (20 if key == "sleep" else 0)))

        self.times = {}
        for p in persons:
            result, deviations = {}, []
            for key in ("wake", "sleep"):
                late = (5, 6) if key == "wake" else (4, 5)      # bedtime belongs to the evening
                values = []
                for d in range(7):
                    same = [v for w, v in observed[p["id"]][key] if (w in late) == (d in late)]
                    if self.per_day:
                        own = [v for w, v in observed[p["id"]][key] if w == d]
                        same = own if len(own) >= 3 else same
                    if len(same) < 2 or math.isinf(median(same)):
                        values.append(p[key][d])
                        continue
                    middle = round(median(same) / 5) * 5 % 1440
                    values.append(f"{middle // 60:02d}:{middle % 60:02d}")
                for w, v in observed[p["id"]][key]:
                    same = [x for y, x in observed[p["id"]][key] if (y in late) == (w in late)]
                    if len(same) >= 3 and math.isfinite(v) and math.isfinite(median(same)):
                        deviations.append(abs(v - median(same)))
                result[key] = values
            # Times vary evenly within +-jitter, so the average distance is half of it.
            result["jitter"] = int(max(5, min(90, round(2 * mean(min(60, v) for v in deviations) / 5) * 5))) if len(deviations) >= 5 else p["jitter"]
            self.times[p["id"]] = result
            merged = {**p, **result}
            for day in self.days:
                wake = found.get((p["id"], "wake", day)) or self.at(day, usual(merged, "wake", day) / 60)
                sleep = found.get((p["id"], "sleep", day)) or self.at(day, usual(merged, "sleep", day) / 60)
                a, b = max(0, self.minute(wake)), min(self.minutes, self.minute(sleep))
                if b - a > 60:
                    self.windows[p["id"]][day] = (a, b)

    def _outings(self):
        """Regular absence and errands, only for people with a tracker."""
        self.away = {}
        for p in self.cfg["persons"]:
            track = self.home.get(p["id"])
            if track is None or not any(track):
                continue
            trips, a = [], None
            for m in range(self.minutes + 1):
                gone = m < self.minutes and not track[m]
                if gone and a is None:
                    a = m
                elif not gone and a is not None:
                    if trips and a - trips[-1][1] < 15:
                        trips[-1][1] = m             # forgot something, or a GPS jump
                    else:
                        trips.append([a, m])
                    a = None
            long, errands, seen = defaultdict(list), set(), Counter()
            gone_all_day = set()
            for a, b in trips:
                day = self.local(self.t0 + a * 60).date()
                if b - a >= 18 * 60:
                    while day <= self.local(self.t0 + b * 60).date():
                        gone_all_day.add(day)
                        day += timedelta(days=1)
                elif b - a >= 240:
                    long[day].append((a, b))
                elif b - a >= 20:
                    errands.add(day)
            days = [d for d in self.days if d not in gone_all_day]
            if len(days) < 3:
                continue
            seen.update(d.weekday() for d in days)
            clock = lambda m: (self.local(self.t0 + m * 60) - datetime.combine(self.local(self.t0 + m * 60).date(), time(), self.tz)).total_seconds() / 60
            main = {d: max(long[d], key=lambda t: t[1] - t[0]) for d in days if d in long}
            result = {"out": False}
            office = [d for d in main if d.weekday() < 5 and clock(main[d][0]) < 840]
            workdays = [d for d in days if d.weekday() < 5]
            if len(office) >= 2 and len(office) >= 0.4 * len(workdays):
                hits = Counter(d.weekday() for d in office)
                chosen = [w for w in range(7) if hits[w] and hits[w] >= (0.25 if hits[w] > 1 else 0.5) * seen[w]]
                if chosen:
                    text = lambda v: f"{int(v) // 60 % 24:02d}:{int(v) % 60:02d}"
                    start = [clock(main[d][0]) for d in office]
                    length = [main[d][1] - main[d][0] for d in office]
                    begin = round(median(start) / 5) * 5
                    result = {"out": True, "out_days": chosen, "out_from": [text(begin)] * 7,
                              "out_percent": [round(20 * hits[w] / seen[w]) * 5 if w in chosen else 100 for w in range(7)],
                              "out_to": [text(begin + round(median(length) / 5) * 5)] * 7}
                    errands |= {d for d in main if d not in office}
            else:
                errands |= set(main)
            result["errand_percent"] = round(100 * len(errands & set(days)) / len(days))
            self.away[p["id"]] = result

    # -------------------------------------------------------------- model
    def _prepare(self):
        """Current values on a grid: weight and stay per room, weekday and half hour."""
        self.prior_weight, self.prior_stay, self.factor = [], [], []
        # Rooms with several types are "mixed": the lamps do not tell what somebody does there, only how often and how long.
        self.uses = [uses_of(self.rooms[r]) for r in self.places]
        self.kind = [u[0]["type"] if len(u) == 1 else "mixed" for u in self.uses]
        self.routine = [any(k["type"] in PROFILES for k in u) for u in self.uses]
        self.known = [bool(set(l["entity_id"] for l in self.rooms[r]["lamps"]) - set(self.always_on)) for r in self.places]
        self.part_values = []        # per room: weight and stay of each of its types
        for uses in self.uses:
            tables = [self._grid(u["type"], effective_days(self.cfg, u)) for u in uses]
            self.part_values.append(tables)
            if len(tables) == 1:
                weight, long, factor = tables[0]
            else:
                tables = [(w if f is None else [[v * f[(d - 1) % 7 if s < 10 else d] for s, v in enumerate(w[d])] for d in range(7)], long) for w, long, f in tables]
                self.part_values[-1] = tables
                weight = [[max(1e-4, sum(w[d][s] for w, _ in tables)) for s in range(SLOTS)] for d in range(7)]
                long = [[sum(w[d][s] * x[d][s] for w, x in tables) / weight[d][s] or tables[0][1][d][s] for s in range(SLOTS)] for d in range(7)]
                factor = None
            self.prior_weight.append(weight)
            self.prior_stay.append(long)
            self.factor.append(factor)
        self.prior_factor = [f and list(f) for f in self.factor]
        self.weights = [[list(d) for d in w] for w in self.prior_weight]
        self.stays = [[list(d) for d in s] for s in self.prior_stay]
        # Which days count for a weekday.
        have = Counter(group(d.weekday()) for d in self.days)
        self.share = [[1 if d == e else (0.25 if self.per_day else 1) if group(d) == group(e)
                       else 0 if have[group(d)] >= 2 else 0.3 for e in range(7)] for d in range(7)]
        width = 1.5                  # half hours
        self.kernel = [math.exp(-0.5 * (k / width) ** 2) for k in range(6)]

    @staticmethod
    def _grid(kind, days):
        """Weight, stay and factor per weekday (None for curves) of one type."""
        if kind in PROFILES:
            profile = [PROFILES[kind][0 if 10 <= s < 20 else 1 if 20 <= s < 34 else 2 if 34 <= s < 44 else 3] / PROFILE_SCALE for s in range(SLOTS)]
            return [profile for _ in range(7)], [[days["mean"][d]] * SLOTS for d in range(7)], list(days["usage"])
        return ([[max(1e-4, (curve_at(days["curve"][d], (s + 0.5) / 2) / 100) ** 2) for s in range(SLOTS)] for d in range(7)],
                [[curve_at(days["stay"][d], (s + 0.5) / 2, STAY_MAX) for s in range(SLOTS)] for d in range(7)], None)

    def weight(self, i, d, s):
        # Weekday of a profile: the night until 5 am belongs to the day before.
        factor = self.factor[i]
        return self.weights[i][d][s] * (1 if factor is None else factor[(d - 1) % 7 if s < 10 else d])

    def _matrix(self, d, s, touched, unlit, tracked):
        """Chance to be in room j a minute after room i. The last row and column: away from home."""
        n = len(self.places)
        w = [self.weight(i, d, s) for i in range(n)]
        total = sum(w) or 1
        leave_home = 1 / 1440 if tracked else 1 / 600
        rows = []
        for i in range(n):
            leave = min(0.9, 1 / max(1.0, self.stays[i][d][s]))
            rest = total - w[i] or 1
            row = []
            for j in range(n):
                if i == j:
                    row.append((1 - leave) * (1 - leave_home))
                    continue
                way = self.via[i][j]
                hint = HALL_TOUCHED if way & touched else HALL_UNLIT if way & unlit else 1
                row.append(leave * w[j] / rest * hint * HOP ** self.hops[i][j])
            row.append(leave_home)
            rows.append(row)
        rows.append([w[j] / total / 120 for j in range(n)] + [1 - 1 / 120])
        return rows

    def _evidence(self):
        """Per minute: what speaks for somebody being in a room, if alone and in any case."""
        n, combos = len(self.places), {}
        self.alone, self.anyway, self.hall_state = [None] * self.minutes, [None] * self.minutes, [None] * self.minutes
        halls = [h for h in self.halls if self.rooms[h]["lamps"] and not {l["entity_id"] for l in self.rooms[h]["lamps"]} <= set(self.always_on)]
        nothing = (1,) * (n + 1)
        dark_room = [self.known[i] and (True if self.rooms[r]["windowless"] else None) for i, r in enumerate(self.places)]
        lit = [self.lit[r] for r in self.places]
        touch = [self.touch[r] for r in self.places]
        for m in range(self.minutes):
            if self.masked[m]:
                self.alone[m], self.anyway[m], self.hall_state[m] = nothing, nothing, (frozenset(), frozenset())
                continue
            dark = self.dark[m]
            a = tuple(({True: SWITCHED_ON, False: SWITCHED_OFF}.get(touch[i].get(m), 1)) * (LIT if lit[i][m] else 1) for i in range(n)) + (1,)
            b = tuple(UNLIT if not lit[i][m] and (dark_room[i] or (dark and dark_room[i] is None)) and m not in touch[i] else 1
                      for i in range(n)) + (1,)
            c = (frozenset(h for h in halls if self.touch[h].keys() & {m - 1, m, m + 1}),
                 frozenset(h for h in halls if dark and not self.lit[h][m]))
            self.alone[m], self.anyway[m], self.hall_state[m] = combos.setdefault(a, a), combos.setdefault(b, b), combos.setdefault(c, c)

    def _draw(self, p, window, others, matrices):
        """A random way of one person through a day, given lamps and the other people."""
        a, b = window
        n = len(self.places)
        size = range(n + 1)
        track, bed = self.home.get(p["id"]), self.bed_of(p)
        if track is not None and not track[a]:
            alpha = [0.0] * n + [1.0]
        else:
            alpha = [float(j == bed) if bed is not None else 1 / n for j in range(n)] + [0.0]
        forward, used = [alpha], []
        for m in range(a + 1, b):
            h = m // 30
            key = (self.weekday[h], self.slot[h], self.hall_state[m], track is not None)
            matrix = matrices.get(key)
            if matrix is None:
                rows = self._matrix(key[0], key[1], *key[2], key[3])
                matrix = matrices[key] = (rows, list(zip(*rows)))
            used.append(matrix[0])
            if track is not None and not track[m]:
                new = [0.0] * n + [1.0]
            else:
                alone, anyway = self.alone[m], self.anyway[m]
                new = [sum(map(float.__mul__, alpha, column)) * anyway[j] * (alone[j] if j == n or not others[j][m] else 1)
                       for j, column in enumerate(matrix[1])]
                total = sum(new)
                if total <= 0:
                    new = [1 / (n + 1)] * (n + 1)
                else:
                    new = [v / total for v in new]
            forward.append(new)
            alpha = new
        ends = [v * (20 if j == bed else 1) for j, v in enumerate(alpha)] if b < self.minutes else alpha
        state = self.rng.choices(size, ends)[0]
        way = [state]
        for k in range(len(used) - 1, -1, -1):
            rows, before = used[k], forward[k]
            odds = [before[i] * rows[i][state] for i in size]
            total = sum(odds)
            if total > 0:
                pick = self.rng.random() * total
                for i in size:
                    pick -= odds[i]
                    if pick <= 0:
                        break
                state = i
            way.append(state)
        way.reverse()
        return way

    def _sample(self):
        """One round: new ways for everybody. ways[person][day] = (first minute, rooms)."""
        matrices, n = {}, len(self.places)
        for p in self.cfg["persons"]:
            pid = p["id"]
            others = [bytearray(self.minutes) for _ in range(n + 1)]
            for q in self.cfg["persons"]:
                if q["id"] == pid:
                    continue
                bed = self.bed_of(q)
                for day, (a, b) in self.windows[q["id"]].items():
                    for m, room in enumerate(self.ways.get((q["id"], day), ()), a):
                        others[room][m] = 1
                    if bed is not None:
                        others[bed][b:min(self.minutes, b + 420)] = b"\1" * max(0, min(self.minutes, b + 420) - b)
            for day, window in self.windows[pid].items():
                self.ways[pid, day] = self._draw(p, window, others, matrices)

    def _collect(self):
        """Counts of the current ways: arrivals, chances to arrive, minutes and ends of stays."""
        n = len(self.places)
        new = lambda: [[[0.0] * SLOTS for _ in range(7)] for _ in range(n)]
        arrivals, chances, spent, ends = new(), new(), new(), new()
        exact = [defaultdict(list) for _ in range(n)]
        for (pid, day), way in self.ways.items():
            a, b = self.windows[pid][day]
            start, last_bath, room = 0, {}, way[0]
            for k in range(1, len(way) + 1):
                if k < len(way) and way[k] == room:
                    continue
                entry = a + start
                h = entry // 30
                d, s = self.weekday[h], self.slot[h]
                clean = not any(self.masked[entry:a + k])
                over = k == len(way) or way[k] == n             # ended by bedtime or leaving home
                if room < n and clean and start:
                    # Profile rooms: the last stay of the day belongs to the routine, not to a visit.
                    routine = self.routine[room] and (k == len(way) or (not any(u["type"] == "bedroom" for u in self.uses[room]) and (start < 30 or k > len(way) - 40)))
                    if not routine:
                        spent[room][d][s] += k - start
                        ends[room][d][s] += not over
                        touch = self.touch[self.places[room]].keys()
                        if not over and touch & {entry - 1, entry, entry + 1} and touch & {a + k - 1, a + k, a + k + 1}:
                            exact[room][d].append((s, k - start))
                        arrivals[room][d][s] += 1
                        w = [self.weights[j][d][s] for j in range(n)]
                        w = [v if self.factor[j] is None else v * self.factor[j][(d - 1) % 7 if s < 10 else d] for j, v in enumerate(w)]
                        came = way[start - 1]
                        total = sum(w) - (w[came] if came < n else 0) or 1
                        for j in range(n):
                            if j != came:
                                rest = min(1, (entry - last_bath[j]) / 120) if j in last_bath else 1
                                chances[j][d][s] += rest / total
                if room < n and self.kind[room] in ("bathroom", "toilet"):
                    last_bath[room] = entry
                if k < len(way):
                    start, room = k, way[k]
        return arrivals, chances, spent, ends, exact

    def _smooth(self, table):
        """Adds similar weekdays and neighbouring half hours."""
        mixed = [[sum(self.share[d][e] * table[e][s] for e in range(7)) for s in range(SLOTS)] for d in range(7)]
        return [[sum(self.kernel[abs(k)] * day[(s + k) % SLOTS] for k in range(-5, 6)) for s in range(SLOTS)] for day in mixed]

    def _estimate(self, stats):
        arrivals, chances, spent, ends = stats
        n = len(self.places)
        smooth = [[self._smooth(t[i]) if self.known[i] and self.factor[i] is None else None for i in range(n)] for t in stats]
        learned = [i for i in range(n) if self.known[i] and self.factor[i] is None]
        for d in range(7):
            for s in range(SLOTS):
                before = sum(self.prior_weight[i][d][s] for i in learned)
                if not before:
                    continue
                strength = 2.5 / before          # as if this many moves had been seen with the current values
                for i in learned:
                    self.weights[i][d][s] = max(1e-4, (smooth[0][i][d][s] + strength * self.prior_weight[i][d][s])
                                                / (smooth[1][i][d][s] + strength))
                # Only the comparison counts: keep the sum, so rooms without lamps stay in proportion.
                scale = min(before / sum(self.weights[i][d][s] for i in learned), 0.95 / max(self.weights[i][d][s] for i in learned))
                for i in learned:
                    self.weights[i][d][s] *= scale
                    self.stays[i][d][s] = min(STAY_MAX, max(1, (smooth[2][i][d][s] + 4 * self.prior_stay[i][d][s]) / (smooth[3][i][d][s] + 4)))
        for i in range(n):
            if not self.known[i] or self.factor[i] is None:
                continue
            for d in range(7):
                pool = lambda table, f=lambda s: 1: sum(self.share[d][e] * table[i][e][s] * f(s) for e in range(7) for s in range(SLOTS))
                expected = pool(chances, lambda s: self.prior_weight[i][d][s])
                self.factor[i][d] = min(3, (pool(arrivals) + 3 * self.prior_factor[i][d]) / (expected + 3))
                mean = (pool(spent) + 4 * self.prior_stay[i][d][0]) / (pool(ends) + 4)
                self.stays[i][d] = [min(120, max(1, mean))] * SLOTS

    def _leaving(self):
        """How often lights are left on, per room, and how long they then burn, from the current ways."""
        nobody = {}
        for i, room in enumerate(self.places):
            nobody[i] = bytearray(self.minutes)
        up = bytearray(self.minutes)
        for (pid, day), way in self.ways.items():
            a, b = self.windows[pid][day]
            up[a:b] = b"\1" * (b - a)
            for m, room in enumerate(way, a):
                if room in nobody:
                    nobody[room][m] = 1
        result = Counter()
        for i, room in enumerate(self.places):
            if not self.known[i]:
                continue
            lit, here = self.lit[room], nobody[i]
            m = 1
            while m < self.minutes:
                if here[m - 1] and not here[m] and up[m] and lit[m - 1] and not self.masked[m] and (self.dark[m] or self.rooms[room]["windowless"]):
                    result["left", room] += 1
                    k = m
                    while k < self.minutes and lit[k] and not here[k] and not self.masked[k]:
                        k += 1
                    if k - m > 3:
                        result["kept", room] += 1
                        result["burning"] += k - m
                        result["offs"] += k < self.minutes and not lit[k]
                    m = k
                m += 1
        return result

    # -------------------------------------------------------------- result
    def run(self):
        self._read_lamps()
        self._observe()
        self._days()
        self._routine()
        self._outings()
        self._prepare()
        self._evidence()
        self.progress(0.05)
        self.ways, stats, leaving = {}, None, Counter()
        exact = [defaultdict(list) for _ in self.places]
        for sweep in range(self.sweeps):
            self._sample()
            *tables, sure = self._collect()
            rate = 1 if sweep < 4 else 1 / (sweep - 2)          # settle first, then average
            if stats is None:
                stats = tables
            else:
                for old, new in zip(stats, tables):
                    for i in range(len(self.places)):
                        for d in range(7):
                            old[i][d] = [o + rate * (v - o) for o, v in zip(old[i][d], new[i][d])]
            self._estimate(stats)
            if sweep >= self.sweeps // 2:
                leaving += self._leaving()
                for i, days in enumerate(sure):
                    for d, stays in days.items():
                        exact[i][d] += stays
            self.progress(0.05 + 0.75 * (sweep + 1) / self.sweeps)
        self.stats = stats
        proposal = self._proposal(leaving, exact, self.sweeps - self.sweeps // 2)
        compare = self._calibrate(proposal)
        self.progress(1)
        return {
            "proposal": proposal, "compare": compare,
            "from": self.t0, "to": self.end, "days": len(self.days), "weekend": sum(d.weekday() >= 5 for d in self.days),
            "skipped": self.skipped, "timed": sorted(self.timed_lamps), "always_on": sorted(self.always_on), "never_on": sorted(self.never_on),
            "unseen": [self.places[i] for i in range(len(self.places)) if not self.known[i]],
            "tracked": sorted(self.away),
        }

    def _curve_values(self, table, d):
        day = table[d]
        inner = [(day[s - 1] + day[s]) / 2 for s in range(1, SLOTS)]
        return [day[0], *inner, day[-1]]

    def _proposal(self, leaving, exact, rounds):
        types, rooms = {}, {}
        same_type = Counter(u["type"] for r in self.cfg["rooms"] for u in uses_of(r) if u["days"] is None)
        for i, r in enumerate(self.places):
            if not self.known[i]:
                continue
            kind, room = self.kind[i], self.rooms[r]
            if kind == "mixed":
                for use, (weight, long) in zip(self.uses[i], self.part_values[i]):
                    days = self._part_of_mix(i, use, weight, long)
                    if use["days"] is None and same_type[use["type"]] == 1:
                        types[use["type"]] = days
                    else:
                        rooms[part_key(room, use)] = days
                continue
            current = effective_days(self.cfg, room)
            if kind in PROFILES:
                mean = [round(self.stays[i][d][0], 1) for d in range(7)]
                days = {"usage": [round(f, 1) for f in self.factor[i]], "mean": mean,
                        "sd": [round(m * sd / old, 1) for m, sd, old in zip(mean, current["sd"], current["mean"])]}
            else:
                spread = []
                for d in range(7):
                    values = [(length / self.stays[i][d][s], self.share[d][e]) for e in range(7) for s, length in exact[i][e] if self.share[d][e]]
                    seen = sum(w for _, w in values) / rounds
                    old = (current["spread"][d] / 100) ** 2
                    var = sum(w * (v - 1) ** 2 for v, w in values) / rounds if values else 0
                    spread.append(round(min(SPREAD_MAX, max(20, 100 * math.sqrt((var + 8 * old) / (seen + 8))))))
                days = {"curve": [], "stay": [], "spread": spread}
                for d in range(7):
                    use = [100 * math.sqrt(v) for v in self._curve_values(self.weights[i], d)]
                    days["curve"].append(simplified(use, 100, lambda a, b: abs(a - b) / 4))
                    long = [max(STAY_MIN, v) for v in self._curve_values(self.stays[i], d)]
                    days["stay"].append(simplified(long, STAY_MAX, lambda a, b: abs(a - b) / (1.5 + 0.08 * a), 10))
            if room["days"] is None and same_type[kind] == 1:
                types[kind] = days
            else:
                rooms[r] = days

        lamps = {}
        for r in self.cfg["rooms"]:
            mine = [l for l in r["lamps"] if l["chance"] and l["entity_id"] not in self.always_on]
            if len(mine) < 2:
                continue
            total, on = 0, Counter()
            for a, b in self._sessions(r["id"]):
                total += 1
                for l in mine:
                    c = self.changes[l["entity_id"]]
                    seconds = sum(max(0, min(b, y[0]) - max(a, x[0])) for x, y in zip(c, c[1:] + [[self.end]]) if x[1])
                    on[l["entity_id"]] += seconds > 0.2 * (b - a)
            if total >= 4:
                for l in mine:
                    lamps[l["entity_id"]] = max(5, min(100, 5 * round(20 * shrink(on[l["entity_id"]], total, l["chance"] / 100, 2))))

        settings, forget, general = {}, {}, self.settings["forget_percent"] / 100
        for r in self.cfg["rooms"]:
            if set(l["entity_id"] for l in r["lamps"]) - set(self.always_on):
                own = general if r["forget"] is None else r["forget"] / 100
                forget[r["id"]] = round(100 * shrink(leaving["kept", r["id"]] / rounds, leaving["left", r["id"]] / rounds, own, 4))
        if leaving["offs"] >= 4 * rounds:
            settings["forget_minutes"] = round(min(600, max(5, leaving["burning"] / leaving["offs"])))
        night_lamps = any(r["lamps"] for r in self.cfg["rooms"] if any(k in PROFILES for k in kinds(r)))
        if night_lamps and self.nights >= 4:
            settings["night_trip_percent"] = round(100 * min(1, shrink(self.night_trips, self.nights, self.settings["night_trip_percent"] / 100, 4)))
        persons = {p["id"]: {**self.times[p["id"]], **self.away.get(p["id"], {})} for p in self.cfg["persons"]}
        return {"types": types, "rooms": rooms, "lamps": lamps, "persons": persons, "settings": settings, "forget": forget}

    def _part_of_mix(self, i, use, weight, long):
        """Values for one type of a room with several: the room as a whole changes, their proportions stay."""
        current = effective_days(self.cfg, use)
        more = [[self.weights[i][d][s] / self.prior_weight[i][d][s] for s in range(SLOTS)] for d in range(7)]
        longer = [[self.stays[i][d][s] / self.prior_stay[i][d][s] for s in range(SLOTS)] for d in range(7)]
        if use["type"] in PROFILES:
            def average(table, d):
                total = sum(weight[d])
                return sum(w * v for w, v in zip(weight[d], table[d])) / total if total else 1
            stays = [round(min(120, max(1, m * average(longer, d))), 1) for d, m in enumerate(current["mean"])]
            return {"usage": [round(min(3, u * average(more, d)), 1) for d, u in enumerate(current["usage"])], "mean": stays,
                    "sd": [round(m * sd / old, 1) for m, sd, old in zip(stays, current["sd"], current["mean"])]}
        days = {"curve": [], "stay": [], "spread": list(current["spread"])}
        often = [[min(1, w * f) for w, f in zip(weight[d], more[d])] for d in range(7)]
        stays = [[min(STAY_MAX, max(STAY_MIN, v * f)) for v, f in zip(long[d], longer[d])] for d in range(7)]
        for d in range(7):
            days["curve"].append(simplified([100 * math.sqrt(v) for v in self._curve_values(often, d)], 100, lambda a, b: abs(a - b) / 4))
            days["stay"].append(simplified(self._curve_values(stays, d), STAY_MAX, lambda a, b: abs(a - b) / (1.5 + 0.08 * a), 10))
        return days

    def _sessions(self, room):
        """Times (seconds) in which there was light in a room."""
        lit, result, m = self.lit[room], [], 0
        good = {d for d in self.days}
        while m < self.minutes:
            if not lit[m]:
                m += 1
                continue
            k = m
            while k < self.minutes and lit[k]:
                k += 1
            if self.local(self.t0 + m * 60).date() in good and not any(self.masked[m:k]):
                result.append((self.t0 + m * 60, self.t0 + k * 60))
            m = k
        return result

    # -------------------------------------------------------------- comparison
    def _calibrate(self, proposal):
        """Compares the light with the simulation and adjusts how often it is left on in each room."""
        self.test_days = sorted(self.days)[-21:]
        rooms = [r for r in self.cfg["rooms"] if any(l["entity_id"] not in self.always_on for l in r["lamps"])]
        self.test_rooms = rooms
        seen, real = ({r["id"]: [0] * SLOTS for r in rooms} for _ in range(2))
        for day in self.test_days:
            a, b = max(0, self.minute(self.at(day, 0))), min(self.minutes, self.minute(self.at(day, 24)))
            for m in range(a, b):
                s = self.slot[m // 30]
                for r in rooms if not self.masked[m] else ():
                    if self.dark[m] or r["windowless"]:
                        seen[r["id"]][s] += 1
                        real[r["id"]][s] += self.lit[r["id"]][m]
        self.seen = {r: [c >= 30 for c in v] for r, v in seen.items()}
        real = self._shares(real, seen)
        parts, best = set(PARTS) | set(PERSON_PARTS) | {"lamps", "forget"}, None
        steps = CALIBRATION + 2
        for step in range(CALIBRATION):
            light = self._simulate(merge(self.cfg, proposal, parts), step)
            score = self._score(real, light)
            if best is None or score > best[0]:
                best = score, dict(proposal["forget"])
            for r, old in proposal["forget"].items():
                a, b = (sum(v for v in table[r] if v is not None) for table in (real, light))
                odds = min(0.97, max(0.02, old / 100)) / (1 - min(0.97, max(0.02, old / 100)))
                odds *= min(3, max(1 / 3, (a + 0.1) / (b + 0.1))) ** (1.5 / (1 + step / 3))
                proposal["forget"][r] = round(100 * odds / (1 + odds))
            self.progress(0.8 + 0.2 * (step + 1) / steps)
        proposal["forget"] = best[1]
        # Fresh random numbers for an honest result.
        before = self._simulate(self.cfg, 100)
        after = self._simulate(merge(self.cfg, proposal, parts), 101)
        return {"score": {"before": self._percent(real, before), "after": self._percent(real, after)},
                "rooms": {r["id"]: {"real": real[r["id"]], "before": before[r["id"]], "after": after[r["id"]]} for r in rooms}}

    def _shares(self, on, count):
        """Share of time with light per half hour, a little smoothed; None by day."""
        result = {}
        for r, values in on.items():
            result[r] = []
            for s in range(SLOTS):
                near = [k % SLOTS for k in (s - 1, s, s, s + 1) if self.seen[r][k % SLOTS]]
                total = sum(count[r][k] for k in near)
                result[r].append(round(sum(values[k] for k in near) / total, 3) if self.seen[r][s] and total else None)
        return result

    def _score(self, real, light):
        """1 if both are the same, 0 if there is never light at the same time."""
        pairs = [(a, b) for r in real for a, b in zip(real[r], light[r]) if a is not None and b is not None]
        size = sum(a + b for a, b in pairs)
        return 1 - sum(abs(a - b) for a, b in pairs) / size if size else 0

    def _percent(self, real, light):
        return round(100 * self._score(real, light))

    def _simulate(self, cfg, seed, step=15):
        class Lamps(dict):
            def set(self, entity, on):
                self[entity] = on

            def get(self, entity):
                return dict.get(self, entity, False)

        days, rooms = self.test_days, self.test_rooms
        on, count = ({r["id"]: [0] * SLOTS for r in rooms} for _ in range(2))
        repeat = max(1, round(14 / len(days)))
        for number in range(repeat):
            engine = None
            for i, day in enumerate(days):
                now, end = self.at(day, 0), self.at(day, 24)
                if engine is None or now - engine.now > 3600:
                    lamps = Lamps()
                    now -= 5 * 3600              # warm up the evening before
                    engine = Engine(cfg, lamps, self.tz, self.lat, self.lon, now, random.Random(f"{seed} {number} {i}"))
                begin = self.at(day, 0)
                while now < end:
                    engine.step(now)
                    now += step
                    if now >= begin and int(now) % 60 < step:
                        moment = self.t0 + (now - self.t0) // 1800 * 1800
                        s = self._slot_at(moment)
                        for r in rooms:
                            if engine.dark or r["windowless"]:
                                count[r["id"]][s] += 1
                                on[r["id"]][s] += engine._lit(r["id"])
        return self._shares(on, count)

    def _slot_at(self, ts):
        h = int((ts - self.t0) // 1800)
        if 0 <= h < len(self.slot):
            return self.slot[h]
        moment = self.local(ts)
        return moment.hour * 2 + moment.minute // 30


def main():
    os.nice(10)
    job = json.load(sys.stdin)

    def say(kind, value):
        print(json.dumps({kind: value}), flush=True)
    try:
        say("result", Learner(job, lambda v: say("progress", round(v, 3))).run())
    except LookupError as err:
        say("error", str(err.args[0]))


if __name__ == "__main__":
    main()
