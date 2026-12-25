import json
import os
import random
import sys
import unittest
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "home_ghosts", "app"))
from engine import Engine  # noqa: E402
from scope import scoped  # noqa: E402
from model import CURVES, PROFILES, ROOM_TYPES, STAYS, ConfigError, connections, curve_at, default_config, normalize, suggested_days  # noqa: E402
from sun import elevation  # noqa: E402

TZ = ZoneInfo("Europe/Berlin")


def flat(persons=2, **settings):
    def room(i, t, n=2, **kw):
        return {"id": i, "name": i, "type": t, "lamps": [{"entity_id": f"light.{i}_{k}"} for k in range(n)], **kw}
    return normalize({
        "rooms": [room("hall", "hallway", 1), room("living", "living", 3), room("kitchen", "kitchen"),
                  room("bath", "bathroom", 1, windowless=True), room("bed", "bedroom"), room("office", "office")],
        "links": [{"a": "hall", "b": r} for r in ("living", "bath", "bed", "office")] + [{"a": "living", "b": "kitchen"}],
        "persons": [{"id": f"p{i}", "wake": "07:00", "sleep": ("23:00", "00:15")[i % 2]} for i in range(persons)],
        "settings": settings,
    })


class Lamps(dict):
    """Records switching and checks that somebody awake is in the room."""
    engine = None

    def __init__(self, cfg):
        self.room = {l["entity_id"]: r["id"] for r in cfg["rooms"] for l in r["lamps"]}
        super().__init__({e: False for e in self.room})
        self.events, self.alone = [], []

    def set(self, entity, on):
        self[entity] = on
        self.events.append((self.engine.now, entity, on))
        if not any(p.room == self.room[entity] and p.mode != "sleep" for p in self.engine.people.values()):
            self.alone.append((self.engine.now, entity, on))


def run(cfg, days=3, seed=1, start=(2026, 12, 10, 15), prepare=None, each=None):
    now = datetime(*start, tzinfo=TZ).timestamp()
    lamps = Lamps(cfg)
    if prepare:
        prepare(lamps)
    e = lamps.engine = Engine(cfg, lamps, TZ, 51.5, 10.0, now, random.Random(seed))
    for i in range(int(days * 86400)):
        e.step(now + i)
        if each:
            each(e, lamps, now + i)
    return e, lamps


def house(*stairs, links=()):
    return {"rooms": [{"id": i, "name": n, "type": "stairs", "floor": f} for i, n, f in stairs], "links": [{"a": a, "b": b} for a, b in links]}


class MeddleTest(unittest.TestCase):
    """The user teases the ghosts."""
    def start(self, prepare=None, at=(2026, 12, 10, 18), people=1, **settings):
        cfg = flat(people, **{"forget_percent": 0, "night_trip_percent": 0, **settings})
        for r in cfg["rooms"]:
            for lamp in r["lamps"]:
                lamp["chance"] = 100
        if prepare:
            prepare(cfg)
        self.lamps = Lamps(normalize(cfg))
        self.now = datetime(*at, tzinfo=TZ).timestamp()
        e = self.lamps.engine = Engine(normalize(cfg), self.lamps, TZ, 51.5, 10.0, self.now, random.Random(3))
        return e

    def go(self, e, until, limit=6 * 3600):
        for i in range(limit):
            self.now += 1
            e.step(self.now)
            if until():
                return i
        self.fail("does not happen")

    def settle(self, e, room):
        """The ghost sits in this room."""
        p = next(iter(e.people.values()))
        p.room, p.kind, p.mode, p.path, p.queue, p.transit, p.until, p.purpose = room, None, "stay", [], [], False, self.now + 1200, "normal"
        for entity in self.lamps:
            self.lamps[entity] = False
        e.pending.clear()
        e.forgotten.clear()
        return p

    def test_the_ghost_in_the_room_did_it(self):
        e = self.start()
        p = self.settle(e, "office")
        e.meddle("office", "light.office_0", True, self.now, "Desk")
        self.assertTrue(self.lamps["light.office_0"])
        self.assertEqual({k: e.log[-1][k] for k in ("code", "person", "room", "what")}, {"code": "meddle_on", "person": p.cfg["name"], "room": "office", "what": "Desk"})
        for _ in range(600):
            self.now += 1
            e.step(self.now)
        self.assertEqual((self.lamps["light.office_0"], e.forgotten), (True, {}))
        self.go(e, lambda: p.room != "office")                                       # switches it off when leaving
        self.assertFalse(self.lamps["light.office_0"])
        self.assertEqual(self.lamps.alone, [])
        self.settle(e, "living")
        self.lamps["light.living_0"] = self.lamps["light.living_1"] = True
        e.meddle("living", "light.living_0", False, self.now, "Lamp")                  # as if it wanted less light: it stays off
        for _ in range(600):
            self.now += 1
            e.step(self.now)
        self.assertEqual((self.lamps["light.living_0"], self.lamps["light.living_1"], e.log[-1]["code"]), (False, True, "meddle_off"))

    def test_nobody_in_the_room_means_forgotten(self):
        e = self.start(forget_minutes=10)
        self.settle(e, "living")
        e.meddle("office", "light.office_1", True, self.now, "Desk")
        self.assertEqual((e.log[-1]["code"], e.log[-1]["person"], e.snapshot()["forgotten"]), ("meddle_on_alone", "", ["office"]))
        self.go(e, lambda: not self.lamps["light.office_1"])
        self.assertIn(("off_forgotten", "office"), [(x["code"], x["room"]) for x in e.log])
        self.settle(e, "living")
        e.meddle("office", "light.office_1", True, self.now, "Desk")
        e.meddle("office", "light.office_1", False, self.now + 5, "Desk")
        self.now += 5
        self.go(e, lambda: True)
        self.assertEqual((e.forgotten, self.lamps["light.office_1"], e.log[-1]["code"]), ({}, False, "meddle_off_alone"))

    def test_somebody_gets_up_for_it_at_night(self):
        for room in ("office", "bed"):                       # in another room, and beside the sleeper
            e = self.start(at=(2026, 12, 11, 2))
            p = next(iter(e.people.values()))
            self.go(e, lambda: p.mode == "sleep")
            e.meddle(room, f"light.{room}_0", True, self.now, "Lamp")
            self.assertLess(self.go(e, lambda: not self.lamps[f"light.{room}_0"]), 900)
            self.go(e, lambda: p.mode == "sleep", 900)
            self.assertEqual((p.room, any(self.lamps.values())), ("bed", False))

    def test_lamps_with_a_role_do_not_stay_on(self):
        """Nobody looks after them otherwise, or they are on for hours anyway."""
        def roles(cfg):
            office = next(r for r in cfg["rooms"] if r["id"] == "office")["lamps"]
            office[0].update(role="ambient", until="23:00")
            office[1].update(role="tv", chance=0)
        for number in (0, 1):
            e = self.start(roles, at=(2026, 12, 10, 11), forget_minutes=10)
            self.settle(e, "living")
            entity = f"light.office_{number}"
            e.meddle("office", entity, True, self.now, "Lamp")
            self.assertEqual(e.snapshot()["forgotten"], ["office"])
            self.go(e, lambda: not self.lamps[entity])
            self.assertEqual(e.meddled, {})
            e = self.start(roles, at=(2026, 12, 10, 19))      # dark: the evening light is on because of its role
            self.go(e, lambda: self.lamps["light.office_0"], 900)
            self.settle(e, "living")
            self.lamps["light.office_0"] = True
            e.meddle("office", "light.office_0", False, self.now, "Lamp")
            for _ in range(1200):
                self.now += 1
                e.step(self.now)
            self.assertFalse(self.lamps["light.office_0"])

    def test_lamp_in_a_room_nobody_can_get_to(self):
        def cut(cfg):
            cfg["links"] = [l for l in cfg["links"] if "office" not in (l["a"], l["b"])]
        for people in (1, 0):
            e = self.start(cut, people=people, forget_minutes=10)
            for entity in self.lamps:
                self.lamps[entity] = False
            e.meddle("office", "light.office_0", True, self.now, "Lamp")
            self.go(e, lambda: not self.lamps["light.office_0"], 3600)
            self.go(e, lambda: not e.meddled, 2)

    def test_never_stays_on_whatever_the_user_does(self):
        for seed in range(6):
            rng = random.Random(seed)
            e = self.start(people=2, forget_percent=30)
            for minute in range(2 * 1440):
                if minute < 1440 and rng.random() < 0.05:
                    entity = rng.choice(sorted(self.lamps))
                    e.meddle(entity[6:-2], entity, rng.random() < 0.7, self.now, "Lamp")
                for _ in range(20):
                    self.now += 3
                    e.step(self.now)
            local = datetime.fromtimestamp(self.now, TZ)
            burning = {x[6:-2] for x, on in self.lamps.items() if on}
            here = {p.room for p in e.people.values() if p.mode != "sleep"}
            self.assertLessEqual(burning - here - set(e.forgotten), set(), (seed, local))
            self.go(e, lambda: not any(self.lamps.values()), 24 * 3600)


class SpecialDaysTest(unittest.TestCase):
    """Days that count as another weekday, such as a public holiday as a Sunday."""
    FRIDAY = date(2026, 12, 25)

    def engine(self, day_as, **more):
        person = {"id": "p", "jitter": 0, "wake": ["07:00"] * 5 + ["09:00"] * 2, "sleep": ["22:00"] * 5 + ["01:00", "23:00"], "out": True, "out_days": [0, 1, 2, 3, 4], "out_from": "08:00", "out_to": "17:00"}
        cfg = normalize({"rooms": [{"id": "a", "type": "living", "covers": ["cover.a"]}, {"id": "b", "type": "hallway"}, {"id": "d", "type": "door"}], "links": [{"a": "a", "b": "b"}, {"a": "b", "b": "d"}], "persons": [person], **more})
        for days, key in ((cfg["rooms"][0], "curve"), (cfg["rooms"][1], "usage")):
            days["days"] = json.loads(json.dumps(suggested_days(days["type"])))
            days["days"][key][6] = [[0, 50], [24, 50]] if key == "curve" else 3
        cfg["day_as"] = day_as
        return Engine(cfg, {}, TZ, 51.5, 10.0, self.at(12), random.Random(1))

    def at(self, hour, day=25):
        return datetime(2026, 12, day, hour, tzinfo=TZ).timestamp()

    def test_setup(self):
        today = date.today()
        day = lambda n: (today + timedelta(days=n)).isoformat()
        other = lambda n: ((today + timedelta(days=n)).weekday() + 1) % 7
        given = {day(3): other(3), day(0): other(0), day(-1): other(-1), day(-3): other(-3), day(1): (other(1) - 1) % 7, day(2): 7, day(4): True, day(5): "6", "2099-02-30": 1, "x": 1, "": 2}
        self.assertEqual(list(normalize({"day_as": given})["day_as"].items()), [(day(n), other(n)) for n in (-1, 0, 3)])       # the night belongs to the day before
        for broken in (None, [], "x", 5):
            self.assertEqual(normalize({"day_as": broken})["day_as"], {})
        self.assertEqual([normalize({"settings": {"days_ahead": n}})["settings"]["days_ahead"] for n in (0, 7, 999, None)], [1, 7, 60, 14])

    def test_people(self):
        for day_as, up, bed, out in (({}, 7, 22, 1), ({"2026-12-25": 6}, 9, 23, 0), ({"2026-12-25": 5}, 9, 25, 0), ({"2026-12-24": 6, "2026-12-26": 0}, 7, 22, 1)):
            with self.subTest(day_as=day_as):
                e = self.engine(day_as)
                p = e.people["p"]
                self.assertEqual(e._window(p, self.FRIDAY), (self.at(up), self.at(0) + bed * 3600))
                self.assertEqual(len(e._outings(p, self.FRIDAY)), out)
        e = self.engine({"2026-12-25": 5})
        self.assertEqual(e._awake(e.people["p"], self.at(0, 26) + 1800), self.at(1, 26))              # still up after midnight

    def test_rooms(self):
        usual, sunday = self.engine({}), self.engine({"2026-12-25": 6})
        p = lambda e: e.people["p"]
        weight = lambda e, room, now: e._uses(p(e), room, datetime.fromtimestamp(now, TZ), now)
        for room in ("a", "b"):
            self.assertNotEqual(weight(usual, room, self.at(12)), weight(sunday, room, self.at(12)))
            self.assertEqual(weight(usual, room, self.at(12, 27)), weight(sunday, room, self.at(12)))
            self.assertEqual(weight(usual, room, self.at(12, 26)), weight(sunday, room, self.at(12, 26)))
        self.assertEqual(weight(usual, "b", self.at(3, 28)), weight(sunday, "b", self.at(3, 26)))      # the night still belongs to the day before

    def test_hours_for_lamps_and_shutters(self):
        window = {"days": list(range(7)), "from": ["19:00"] * 6 + ["17:00"], "to": ["22:00"] * 6 + ["01:00"]}
        rules = {"window": window, "shutter_from": {"from": ["16:00"] * 6 + ["18:00"]}}
        usual, sunday, both = (self.engine(d, rules=rules) for d in ({}, {"2026-12-25": 6}, {"2026-12-25": 6, "2026-12-26": 6}))
        hours = lambda e: [e._light(None, self.at(h, d))[1] for d, h in ((25, 17), (25, 23), (26, 0), (26, 2))]
        self.assertEqual(hours(usual), [False, False, False, False])
        self.assertEqual(hours(sunday), [True, True, True, False])
        self.assertEqual(hours(both), [True, True, True, False])
        self.assertEqual([e.shutters._early("a", self.at(17)) for e in (usual, sunday)], [False, True])
        later = self.engine({"2026-12-25": 6}, rules={"window": {**window, "from": ["16:00"] * 6 + ["18:00"]}})
        self.assertEqual(hours(later), [False, True, True, False])                                     # not the hours of Thursday


class StairsTest(unittest.TestCase):
    def ways(self, *stairs, links=()):
        return sorted("".join(sorted(pair)) for pair in connections(normalize(house(*stairs, links=links))))

    def test_floors(self):
        self.assertEqual(self.ways(("a", "Stairs", 0), ("b", "Stairs", 1), ("c", "Stairs", 2)), ["ab", "bc"])
        self.assertEqual(self.ways(("a", "Down", 0), ("b", "Up", 1), ("c", "Attic", 3)), ["ab", "bc"])      # any names, one floor missing
        self.assertEqual(self.ways(("a", "Stairs", 0), ("b", "Stairs", 0)), [])
        # Two staircases: only the ones with the same name belong together.
        self.assertEqual(self.ways(("a", "Stairs", 0), ("b", "stairs", 1), ("c", "Cellar", 0), ("d", "Cellar", -1)), ["ab", "cd"])
        self.assertEqual(self.ways(("a", "East", 0), ("b", "East", 1), ("c", "West", 0), ("d", "West", 1)), ["ab", "cd"])

    def test_config(self):
        cfg = normalize(house(("a", "S", 0), ("b", "S", 1), ("c", "S", 0), links=(("a", "b"), ("a", "c"))))
        self.assertEqual(cfg["links"], [{"a": "a", "b": "c"}])            # no line between floors, but on the same floor
        self.assertEqual(normalize(cfg), cfg)
        rooms = normalize({"rooms": [{"id": "a", "type": "stairs"}, {"id": "b", "type": "hallway", "floor": 3}, {"id": "c", "type": "hallway", "floor": 2.2, "also": [{"type": "stairs"}]},
                                     {"id": "d", "type": "stairs", "floor": 1000}]})["rooms"]
        self.assertEqual([r["floor"] for r in rooms], [0, None, 2, 99])

    def test_people_climb(self):
        cfg = flat()
        cfg["rooms"] += [{"id": f"s{n}", "name": "Stairs", "type": "stairs", "floor": n, "lamps": [{"entity_id": f"light.s{n}"}]} for n in (0, 1)]
        cfg["links"] = [{"a": "hall", "b": r} for r in ("living", "office", "s0")] + [{"a": "living", "b": "kitchen"}, {"a": "s1", "b": "bed"}, {"a": "s1", "b": "bath"}]
        cfg, seen, jumps, before = normalize(cfg), set(), [], {}
        near = {frozenset(pair) for pair in connections(cfg)}

        def each(e, lamps, now):
            for p in e.people.values():
                if before.get(p.id, p.room) != p.room and frozenset((before[p.id], p.room)) not in near:
                    jumps.append((before[p.id], p.room))
                before[p.id] = p.room
                seen.add(p.room)
        _, lamps = run(cfg, days=1, each=each)
        self.assertEqual(seen, {r["id"] for r in cfg["rooms"]})
        self.assertEqual(jumps, [])
        self.assertLessEqual({"light.s0", "light.s1"}, {e for _, e, on in lamps.events if on})


class NightTest(unittest.TestCase):
    def burning(self, stray=None, **settings):
        """Seconds with a light on in an empty room while somebody sleeps, and lights forgotten in that time."""
        cfg, sums = flat(3, forget_percent=60, night_trip_percent=100, **settings), {"asleep": 0, "forgot": 0, "burning": 0, "trips": 0}
        before = {}

        def each(e, lamps, now):
            people = list(e.people.values())
            if any(p.mode == "sleep" for p in people):
                if e.log_count != before.get("n") and e.log and e.log[-1]["code"] == "forgot":
                    sums["forgot"] += 1
                if all(p.mode == "sleep" for p in people):
                    sums["asleep"] += 1
                    sums["burning"] += any(lamps.values())
                sums["trips"] += any(p.purpose == "night" and p.mode == "stay" for p in people)
            before["n"] = e.log_count
            if stray and int(now) % 86400 == stray:
                lamps["light.office_0"] = True            # something else switches it on
        run(cfg, days=5, seed=2, each=each)
        self.assertGreater(sums["asleep"], 50000)
        self.assertGreater(sums["trips"], 100)
        return sums

    def test_no_light_is_left_on_while_somebody_sleeps(self):
        sums = self.burning(night_lights_off=True)
        self.assertEqual((sums["forgot"], sums["burning"]), (0, 0))
        self.assertGreater(self.burning(night_lights_off=False)["forgot"], 0)

    def lamp(self, cfg, room, night, chance=80, number=0):
        next(r for r in cfg["rooms"] if r["id"] == room)["lamps"][number].update(night=night, chance=chance)
        return f"light.{room}_{number}"

    def test_night_light_is_on_exactly_while_somebody_is_in_bed(self):
        cfg = flat(2, night_trip_percent=100)
        hall, bed = self.lamp(cfg, "hall", "on", 0), self.lamp(cfg, "bed", "on", 0)
        count = {"night": 0, "trips": 0, "wrong": 0, "others": 0}

        def each(e, lamps, now):
            people = list(e.people.values())
            wanted = any(p.in_bed for p in people) and e.dark
            wrong = lamps[hall] != wanted or lamps[bed] != wanted
            count["night"] += wanted
            count["wrong"] += wrong
            count["trips"] += wanted and any(p.mode != "sleep" for p in people) and all(p.in_bed for p in people)
            count["others"] += all(p.mode == "sleep" for p in people) and any(on for l, on in lamps.items() if l not in (hall, bed))
        e, lamps = run(cfg, days=4, seed=3, each=each)
        self.assertGreater(count["night"], 3 * 6 * 3600)
        self.assertGreater(count["trips"], 100)                 # stays on during a trip to the toilet
        self.assertLess(count["wrong"], 4 * 2 * 60 + 60)         # only the moment of switching
        self.assertEqual(count["others"], 0)
        self.assertLessEqual({l for _, l, _ in lamps.alone}, {hall, bed})
        self.assertEqual(sum(on for _, l, on in lamps.events if l == hall), 4)       # once per night: the only use of a lamp with 0 %

    def test_night_light_of_a_bedroom_needs_a_sleeper_there(self):
        cfg = flat(1)
        guest = normalize({"rooms": [*cfg["rooms"], {"id": "guest", "type": "bedroom", "lamps": [{"entity_id": "light.guest", "night": "on"}]}],
                           "links": [*cfg["links"], {"a": "hall", "b": "guest"}], "persons": [{**cfg["persons"][0], "bedroom": "bed"}]})
        self.lamp(guest, "bed", "on")
        seen = set()
        run(guest, days=2, each=lambda e, lamps, now: seen.update(l for l in lamps if lamps[l]) if e.people["p0"].mode == "sleep" else None)
        self.assertEqual(seen - {"light.guest"}, {"light.bed_0"})
        self.assertNotIn("light.guest", seen)

    def test_night_light_is_an_ordinary_lamp_as_well(self):
        cfg = flat(2)
        light = self.lamp(cfg, "living", "on", 100)
        used = []
        run(cfg, days=2, each=lambda e, lamps, now: used.append(now) if lamps[light] and not any(p.in_bed for p in e.people.values()) else None)
        self.assertGreater(len(used), 1800)

    def test_somebody_else_switches_a_night_light_off(self):
        cfg = flat(1)
        hall = self.lamp(cfg, "hall", "on")

        def each(e, lamps, now):
            if int(now) % 86400 == 2 * 3600:
                lamps[hall] = False
                e.repair(hall)
            if int(now) % 86400 == 2 * 3600 + 60:
                self.assertTrue(lamps[hall])
        run(cfg, days=1, each=each)

    def test_lamp_that_may_be_left_on_while_sleeping(self):
        def nights(night):
            cfg = flat(2, forget_percent=60, night_trip_percent=100, night_lights_off=True)
            lights = {self.lamp(cfg, room, night, 100) for room in ("bath", "bed", "hall")}
            seconds = {}

            def each(e, lamps, now):
                if all(p.mode == "sleep" for p in e.people.values()):
                    for l in lamps:
                        seconds[l] = seconds.get(l, 0) + lamps[l]
            _, lamps = run(cfg, days=6, seed=4, each=each)
            self.assertEqual(lamps.alone, [])
            return sum(seconds[l] for l in lights), sum(v for l, v in seconds.items() if l not in lights)
        allowed, others = nights("may")
        self.assertGreater(allowed, 3600)
        self.assertEqual(others, 0)
        self.assertEqual(nights(None), (0, 0))

    def test_careful_only_once_everybody_sleeps(self):
        def forgot(who):
            cfg = flat(2, forget_percent=70, night_lights_off=True, night_lights_from=who)
            cfg["persons"][0].update(sleep=["20:00"] * 7)       # goes to bed hours before the other one
            count = {"early": 0, "late": 0}
            last = [0]

            def each(e, lamps, now):
                asleep = [p.mode == "sleep" for p in e.people.values()]
                if e.log_count != last[0] and any(asleep):
                    count["early"] += e.log[-1]["code"] == "forgot"
                last[0] = e.log_count
                if all(asleep):
                    count["late"] += any(lamps.values())
            run(cfg, days=5, seed=5, each=each)
            return count
        self.assertEqual(forgot("one"), {"early": 0, "late": 0})
        relaxed = forgot("all")
        self.assertGreater(relaxed["early"], 3)
        self.assertEqual(relaxed["late"], 0)

    def test_somebody_gets_up_for_a_stray_light(self):
        self.assertLess(self.burning(stray=2 * 3600, night_lights_off=True)["burning"], 5 * 10 * 60)
        self.assertGreater(self.burning(stray=2 * 3600, night_lights_off=False)["burning"], 3600)


class RoleTest(unittest.TestCase):
    """Lamps that nobody switches."""
    def lamp(self, cfg, room, number, **more):
        next(r for r in cfg["rooms"] if r["id"] == room)["lamps"][number].update(more)

    def test_ambient_light_is_on_from_dusk_until_a_time(self):
        cfg = flat(2)
        for p in cfg["persons"]:                                   # everybody is out in the evening
            p.update(out=True, out_days=list(range(7)), out_from=["15:30"] * 7, out_to=["23:50"] * 7, jitter=0)
        self.lamp(cfg, "hall", 0, role="ambient", until="22:00")
        self.lamp(cfg, "office", 0, role="ambient", until="00:30")
        on = {"light.hall_0": set(), "light.office_0": set()}

        def each(e, lamps, now):
            at = datetime.fromtimestamp(now, TZ)
            for lamp in on:
                if lamps[lamp]:
                    on[lamp].add(at.hour * 60 + at.minute)
        run(cfg, days=3, each=each)
        evening = on["light.hall_0"]
        self.assertTrue(evening >= set(range(17 * 60, 22 * 60)) and max(evening) <= 22 * 60 + 5 and min(evening) >= 16 * 60, (min(evening), max(evening)))
        late = on["light.office_0"]
        self.assertTrue({23 * 60 + 59, 0, 29} <= late and not late & set(range(36, 15 * 60)))

    def test_range_of_brightness(self):
        given = {None: None, "x": None, (30, 60): (30, 60), (60, 30): (30, 60), (-5, 400): (1, 100), (None, None): (40, 70)}
        for value, wanted in given.items():
            dim = {"from": value[0], "to": value[1]} if isinstance(value, tuple) else value
            lamps = normalize({"rooms": [{"id": "a", "type": "living", "lamps": [{"entity_id": "light.x", "dim": dim}, {"entity_id": "switch.y", "dim": dim}]}]})["rooms"][0]["lamps"]
            self.assertEqual([l["dim"] for l in lamps], [wanted and {"from": wanted[0], "to": wanted[1]}, None])

    def test_ambient_light_does_not_replace_other_lamps(self):
        cfg = flat(2)
        self.lamp(cfg, "living", 0, role="ambient", until="23:00")
        e, lamps = run(cfg, days=2)
        self.assertTrue(any(on and x == "light.living_1" for _, x, on in lamps.events))
        self.assertLessEqual(sum(x == "light.living_0" for _, x, _ in lamps.events), 6)

    def test_ambient_light_that_was_left_on(self):
        cfg = flat(1)
        self.lamp(cfg, "office", 0, role="ambient", until="18:00")
        _, lamps = run(cfg, days=0.05, start=(2026, 12, 10, 20), prepare=lambda lamps: lamps.update({"light.office_0": True}))
        self.assertFalse(lamps["light.office_0"])

    def test_television(self):
        cfg, seen = flat(2, tv_percent=60), {"on": 0, "watching": 0, "wrong": 0, "someone": 0}
        self.lamp(cfg, "living", 1, role="tv", chance=0)
        last = {"at": 0}

        def each(e, lamps, now):
            here = [p for p in e.people.values() if p.room == "living" and p.mode == "stay" and not p.transit]
            watching = any(p.tv for p in here) and e._needs_light("living")
            if watching != last.get("watching"):
                last.update(watching=watching, at=now)
            seen["on"] += bool(lamps["light.living_1"])
            seen["someone"] += bool(here) and e.dark
            seen["watching"] += watching
            seen["wrong"] += lamps["light.living_1"] != watching and now - last["at"] > 65
            self.assertFalse(any(p.tv for p in e.people.values() if p.room != "living"))
        run(cfg, days=4, each=each)
        self.assertGreater(seen["on"], 3600)
        self.assertEqual(seen["wrong"], 0)
        self.assertLess(seen["watching"], seen["someone"])

    def test_television_light_is_an_ordinary_lamp_as_well(self):
        cfg, seen = flat(2, tv_percent=50, forget_percent=0), {"tv": 0, "normal": 0, "alone": 0}
        room = next(r for r in cfg["rooms"] if r["id"] == "living")
        room["lamps"] = [{**room["lamps"][0], "role": "tv", "chance": 80}]             # the only one there

        def each(e, lamps, now):
            here = [p for p in e.people.values() if p.room == "living" and p.mode == "stay" and not p.transit]
            if lamps["light.living_0"]:
                watching = any(p.tv for p in here)
                seen["tv" if watching else "normal"] += bool(here)
                seen["alone"] += not any(p.room == "living" for p in e.people.values())
        _, lamps = run(cfg, days=4, each=each)
        self.assertGreater(seen["tv"], 1800)
        self.assertGreater(seen["normal"], 1800)                   # somebody reads
        self.assertLess(seen["alone"], 120)                        # not left on
        self.assertEqual(normalize({"rooms": [{"id": "a", "type": "living", "lamps": [{"entity_id": "switch.tv", "role": "tv", "chance": 0}]}]})["rooms"][0]["lamps"][0]["chance"], 0)

    def test_roles_are_cleaned(self):
        lamps = normalize({"rooms": [{"id": "a", "type": "living", "lamps": [{"entity_id": "light.a", "role": "ambient", "night": "on", "until": "25:00"}, {"entity_id": "light.b", "role": "x", "flicker": False}]}]})["rooms"][0]["lamps"]
        self.assertEqual([(l["role"], l["night"], l["until"], l["flicker"], l["chance"]) for l in lamps], [("ambient", None, "23:00", True, 80), (None, None, "23:00", False, 80)])


class EngineTest(unittest.TestCase):
    def test_only_switches_with_person_present(self):
        for seed in range(4):
            _, lamps = run(flat(forget_percent=20), seed=seed)
            self.assertGreater(len(lamps.events), 50)
            self.assertEqual(lamps.alone, [])

    def test_rooms_with_several_types(self):
        """An open living room with kitchen, a studio with bed, bath and desk, a hallway with a desk."""
        cfg = flat(1)
        cfg["rooms"][1]["also"] = [{"type": "kitchen"}, {"type": "kitchen"}, {"type": "living"}, {"type": "door"}, {"type": "nonsense"}, 5]
        cfg["rooms"][0]["also"] = [{"type": "office", "days": {"curve": [[[0, 50], [24, 50]]] * 7}}]
        cfg = normalize(cfg)
        self.assertEqual([a["type"] for a in cfg["rooms"][1]["also"]], ["kitchen"])
        self.assertEqual(cfg["rooms"][0]["also"][0]["days"]["curve"][3], [[0, 50], [24, 50]])
        self.assertEqual(cfg["rooms"][0]["also"][0]["days"]["stay"], suggested_days("office")["stay"])
        self.assertEqual(normalize(cfg), cfg)
        seen, visits = set(), {"living": [], "kitchen": []}

        def watch(e, lamps, now):
            p = e.people["p0"]
            if p.mode == "stay" and not p.transit and p.purpose == "normal" and p.room == "living":
                key = (p.kind, round(p.until))
                if watch.last != key and p.until - now > 5:
                    visits[p.kind].append(p.until - now)
                watch.last = key
            seen.add((p.room, p.kind))
        watch.last = None
        e, lamps = run(cfg, 5, each=watch)
        self.assertEqual(lamps.alone, [])
        self.assertTrue({("living", "living"), ("living", "kitchen"), ("hall", "office"), ("kitchen", "kitchen")} <= seen, seen)
        self.assertGreater(len(visits["kitchen"]), 8)
        average = {k: sum(v) / len(v) / 60 for k, v in visits.items()}
        self.assertGreater(average["living"], average["kitchen"] * 1.5)       # each with its own length of stay
        self.assertTrue(e._corridor("hall"))

        one = normalize({"rooms": [{"id": "all", "type": "living", "lamps": [{"entity_id": "light.all"}], "also": [{"type": k} for k in ("bedroom", "bathroom", "kitchen")]},
                                   {"id": "hall", "type": "hallway", "lamps": [{"entity_id": "light.hall"}]}],
                         "links": [{"a": "all", "b": "hall"}], "persons": [{"id": "a"}]})
        seen = set()
        e, lamps = run(one, 3, each=lambda e, lamps, now: seen.update((p.room, p.kind, p.mode) for p in e.people.values()))
        self.assertEqual(lamps.alone, [])
        self.assertEqual({k for r, k, m in seen if r == "all" and m == "sleep" and k}, {"bedroom"})
        self.assertTrue({("all", k, "stay") for k in ("living", "bathroom", "kitchen")} <= seen)

    def test_unforgotten_light_goes_off(self):
        unattended = []

        def check(e, lamps, now):
            for room in e.rooms:
                if e._lit(room) and not any(p.room == room for p in e.people.values()):
                    unattended.append((now, room))
        run(flat(forget_percent=0), each=check)
        self.assertEqual(unattended, [])

    def test_forgotten_light_is_fetched(self):
        since, longest, codes = {}, [0], set()

        def check(e, lamps, now):
            codes.update(x["code"] for x in list(e.log)[-3:])
            for room in e.rooms:
                if e._lit(room) and not any(p.room == room for p in e.people.values()):
                    longest[0] = max(longest[0], now - since.setdefault(room, now))
                else:
                    since.pop(room, None)
        run(flat(forget_percent=40), days=4, each=check)
        self.assertGreater(longest[0], 120)
        self.assertLess(longest[0], 6 * 3600)
        self.assertLessEqual({"forgot", "off_forgotten"}, codes)

    def test_dark_at_night(self):
        lit = []

        def check(e, lamps, now):
            if 2 <= datetime.fromtimestamp(now, TZ).hour < 6 and any(lamps.values()):
                lit.append(now)
        run(flat(night_trip_percent=0, forget_percent=30), days=4, each=check)
        self.assertEqual(lit, [])

    def test_no_light_in_daytime(self):
        def check(e, lamps, now):
            if 12 <= datetime.fromtimestamp(now, TZ).hour < 14:
                for entity, on in lamps.items():
                    if on:
                        self.assertEqual(lamps.room[entity], "bath")
        run(flat(), start=(2026, 6, 10, 9), days=2, each=check)

    def test_lamp_already_on_is_switched_off(self):
        _, lamps = run(flat(), days=1, prepare=lambda l: l.__setitem__("light.office_0", True))
        self.assertIn(("light.office_0", False), {(e, on) for _, e, on in lamps.events})

    def test_stay_follows_curve(self):
        stay = [[0, 10], [12, 10], [18, 90], [24, 10]]
        cfg = normalize({**flat(), "types": {"office": {"stay": [stay] * 7, "spread": [0] * 7}}})
        e = Engine(cfg, Lamps(cfg), TZ, 51.5, 10.0, 0, random.Random(1))
        self.assertEqual([round(e._dwell("office", datetime(2026, 12, 9, h, tzinfo=TZ).timestamp()) / 60) for h in (6, 12, 18)], [10, 10, 90])
        cfg["types"]["office"]["spread"] = [20] * 7
        e.update_config(cfg, 0)
        at_six = datetime(2026, 12, 9, 18, tzinfo=TZ).timestamp()
        values = [e._dwell("office", at_six) / 60 for _ in range(2000)]
        self.assertAlmostEqual(sum(values) / 2000, 90, delta=2)
        self.assertGreaterEqual(min(values), 54)
        self.assertLessEqual(max(values), 126)

    def test_unlinked_rooms_are_never_used(self):
        cfg = flat(persons=1)
        cfg["links"] = [l for l in cfg["links"] if l["b"] != "office"]
        _, lamps = run(cfg, days=2)
        self.assertFalse([e for e in lamps.events if "office" in e[1]])

    def test_times_per_weekday(self):
        cfg = flat(persons=1)
        cfg["persons"][0].update(jitter=0, wake=["06:00"] * 5 + ["09:00"] * 2, sleep=["22:00"] * 4 + ["00:30"] * 2 + ["22:00"])
        e = Engine(cfg, Lamps(cfg), TZ, 51.5, 10.0, 0, random.Random(1))
        p = e.people["p0"]

        def awake(day, hour, minute=0):   # 2026-12-07 is a Monday
            return bool(e._awake(p, datetime(2026, 12, day, hour, minute, tzinfo=TZ).timestamp()))
        self.assertTrue(awake(7, 7) and awake(11, 7))                          # Mon, Fri morning
        self.assertFalse(awake(12, 7) or awake(13, 7))                         # Sat, Sun morning
        self.assertTrue(awake(11, 23) and awake(12, 0, 15) and awake(12, 23))  # Fri and Sat night
        self.assertFalse(awake(10, 23) or awake(13, 23) or awake(14, 0, 15))   # Thu and Sun night
        self.assertFalse(awake(12, 1))
        self.assertTrue(awake(14, 7))

    def test_getting_up_around_midnight(self):
        cfg = flat(persons=1)
        cfg["persons"][0].update(jitter=30, wake=["00:10"] * 7, sleep=["18:00"] * 7)
        early = 0
        for seed in range(40):
            e = Engine(cfg, Lamps(cfg), TZ, 51.5, 10.0, 0, random.Random(seed))
            p, midnight = e.people["p0"], datetime(2026, 12, 10, tzinfo=TZ).timestamp()
            early += bool(e._awake(p, midnight - 1))
            self.assertTrue(e._awake(p, midnight + 2460))
            self.assertFalse(e._awake(p, midnight - 1860))
            slept = []

            def each(e, lamps, now):
                if now % 86400 == 43200 and e.people["p0"].mode == "sleep":
                    slept.append(now)
            if seed < 4:
                run(cfg, days=5, seed=seed, each=each)
            self.assertEqual(slept, [])
        self.assertTrue(4 < early < 25)                                        # 20 minutes of 60

    def test_times_after_midnight_when_the_clocks_change(self):
        cfg = self.with_door(1, out=True, out_days=[0, 1, 2, 3, 4, 5, 6], out_from=["20:00"] * 7, out_to=["00:15"] * 7, wake=["09:00"] * 7, sleep=["00:30"] * 7, jitter=0)
        night = normalize({**cfg, "persons": [{**cfg["persons"][0], "wake": ["18:00"] * 7, "sleep": ["09:00"] * 7, "out_from": ["01:00"] * 7, "out_to": ["04:00"] * 7}]})
        clock = lambda t: datetime.fromtimestamp(t, TZ).strftime("%d %H:%M")
        for year, month, days in ((2026, 10, (23, 24, 25, 26)), (2027, 3, (26, 27, 28, 29))):
            for day in days:
                e = Engine(cfg, Lamps(cfg), TZ, 51.5, 10.0, 0, random.Random(1))
                p, date = e.people["p0"], datetime(year, month, day).date()
                self.assertEqual(clock(e._window(p, date)[1]), f"{day + 1} 00:30")
                self.assertEqual([[clock(t) for t in o] for o in e._outings(p, date)], [[f"{day} 20:00", f"{day + 1} 00:15"]])
                e = Engine(night, Lamps(night), TZ, 51.5, 10.0, 0, random.Random(1))
                p = e.people["p0"]                                                            # goes to work after midnight
                self.assertEqual([clock(t) for t in e._window(p, date)], [f"{day} 18:00", f"{day + 1} 09:00"])
                self.assertEqual([[clock(t) for t in o] for o in e._outings(p, date)], [[f"{day + 1} 01:00", f"{day + 1} 04:00"]])

    def test_room_values_per_weekday(self):
        def share(day, types=None, **office):
            cfg = flat(persons=1)
            next(r for r in cfg["rooms"] if r["id"] == "office").update(office)
            cfg = normalize({**cfg, "types": types or {}})
            e = Engine(cfg, Lamps(cfg), TZ, 51.5, 10.0, 0, random.Random(1))
            p = e.people["p0"]
            p.room = "hall"
            now = datetime(2026, 12, day, 14, tzinfo=TZ).timestamp()
            return sum(e._choose(p, now) == "office" for _ in range(2000)) / 2000
        flat_day, never = [[0, 50], [24, 50]], [[0, 0], [24, 0]]
        never_wednesday = {"curve": [flat_day] * 2 + [never] + [flat_day] * 4}
        self.assertGreater(share(11), 1.5 * share(12))                                     # suggestion: Fri, Sat
        self.assertEqual(share(9, {"office": never_wednesday}), 0)                         # room type
        self.assertGreater(share(10, {"office": never_wednesday}), 0)
        self.assertGreater(share(9, {"office": never_wednesday}, days={"curve": [flat_day] * 7}), 0)  # room wins
        self.assertEqual(share(9, days=never_wednesday), 0)
        only_afternoon = {"curve": [[[0, 0], [13, 0], [14, 80], [15, 0], [24, 0]]] * 7}
        self.assertGreater(share(9, days=only_afternoon), 0.3)
        self.assertEqual(share(9, days={"curve": [[[0, 80], [12, 0], [16, 0], [24, 80]]] * 7}), 0)

    def test_stay_per_weekday(self):
        cfg = normalize({**flat(), "types": {"office": {"mean": [10] * 6 + [100], "sd": [0] * 7}}})
        e = Engine(cfg, Lamps(cfg), TZ, 51.5, 10.0, 0, random.Random(1))
        self.assertEqual([e._dwell("office", datetime(2026, 12, *d, tzinfo=TZ).timestamp()) / 60
                          for d in ((12, 23), (13, 0), (13, 12), (14, 0))], [10, 100, 100, 10])

    @staticmethod
    def with_door(persons=2, link=True, **person):
        cfg = flat(persons=persons)
        cfg["rooms"].append({"id": "door", "name": "door", "type": "door"})
        if link:
            cfg["links"].append({"a": "door", "b": "hall"})
        for p in cfg["persons"]:
            p.update(person)
        return normalize(cfg)

    def test_work_day(self):
        cfg = self.with_door(out=True, jitter=0)
        hours, codes = {}, set()

        def check(e, lamps, now):
            codes.update(x["code"] for x in list(e.log)[-3:])
            t = datetime.fromtimestamp(now, TZ)
            hours.setdefault((t.weekday() < 5, t.hour), []).append(sum(p.mode == "out" for p in e.people.values()))
            if all(p.mode == "out" for p in e.people.values()):
                self.assertFalse(any(lamps.values()), t)
        _, lamps = run(cfg, days=5, start=(2026, 12, 10, 4), each=check)     # Thu to Tue
        self.assertEqual(lamps.alone, [])
        self.assertEqual({min(hours[True, h]) for h in range(9, 17)}, {2})
        self.assertEqual({max(hours[True, h]) for h in (7, 18, 20, 22)}, {0})
        self.assertEqual({max(hours[False, h]) for h in range(24)}, {0})
        self.assertLessEqual({"out", "back"}, codes)

    def test_nobody_leaves_without_connected_door(self):
        for cfg in (self.with_door(link=False, out=True), normalize({**flat(), "persons": [{"id": "p", "out": True}]})):
            e, lamps = run(cfg, days=2, each=lambda e, *_: self.assertFalse(any(p.mode == "out" for p in e.people.values())))
            self.assertGreater(len(lamps.events), 10)

    def test_errands(self):
        trips = []
        run(self.with_door(persons=1, errand_percent=100), days=6,
            each=lambda e, l, now: trips.append(now) if any(p.mode == "out" for p in e.people.values()) else None)
        self.assertGreater(len(trips) / 6, 20 * 60)
        self.assertLess(len(trips) / 6, 240 * 60)

    def test_starts_away_and_returns_when_switched_off(self):
        cfg = self.with_door(persons=1, out=True, jitter=0)
        now = datetime(2026, 12, 10, 12, tzinfo=TZ).timestamp()
        e = Engine(cfg, Lamps(cfg), TZ, 51.5, 10.0, now, random.Random(1))
        self.assertEqual((e.people["p0"].mode, e.people["p0"].room), ("out", "door"))
        cfg["persons"][0]["out"] = False
        e.update_config(cfg, now)
        e.step(now + 1)
        self.assertEqual(e.people["p0"].mode, "stay")

    def test_night_shift(self):
        cfg = self.with_door(persons=1, out=True, jitter=0, wake="15:00", sleep="07:30", wake_weekend="15:00",
                             sleep_weekend="07:30", out_from="22:00", out_to="06:00", out_days=[0, 1, 2, 3, 4, 5, 6])
        cfg["settings"]["night_trip_percent"] = 0

        def check(e, lamps, now):
            mode, hour = e.people["p0"].mode, datetime.fromtimestamp(now, TZ).hour
            if hour in (23, 0, 3, 5):
                self.assertEqual(mode, "out")
            elif hour in (9, 12):
                self.assertEqual(mode, "sleep")
        run(cfg, days=3, each=check)

    def test_goes_out_on_some_days_only(self):
        cfg = self.with_door(persons=1, out=True, out_percent=[100, 0, 50, 100, 100, 100, 100])
        e, _ = run(cfg, days=0.001)
        p, monday = e.people["p0"], datetime(2026, 1, 5).date()
        share = [sum(bool(e._outings(p, monday + timedelta(days=7 * w + d))) for w in range(200)) / 200 for d in range(7)]
        self.assertEqual([share[d] for d in (0, 1, 3, 4, 5, 6)], [1, 0, 1, 1, 0, 0])
        self.assertTrue(0.4 < share[2] < 0.6, share)
        self.assertEqual(normalize({"persons": [{"id": "a", "out_percent": [500, -1, "x", 33.4, None, 7, 8]}]})["persons"][0]["out_percent"], [100, 0, 100, 33, 100, 7, 8])

    def test_door_is_no_short_cut_and_no_destination(self):
        cfg = self.with_door(persons=1)
        cfg["links"] = [l for l in cfg["links"] if l["b"] != "office"] + [{"a": "door", "b": "office"}]
        e, _ = run(cfg, days=2, each=lambda e, *_: self.assertNotIn(e.people["p0"].room, ("door", "office")))

    def test_stuck_lamp_does_not_keep_anyone_awake(self):
        class Stuck(Lamps):
            def set(self, entity, on):
                super().set(entity, on or entity == "light.office_0")
        cfg = flat(persons=1)
        lamps = Stuck(cfg)
        lamps["light.office_0"] = True
        now = datetime(2026, 12, 10, 20, tzinfo=TZ).timestamp()
        e = lamps.engine = Engine(cfg, lamps, TZ, 51.5, 10.0, now, random.Random(1))
        for i in range(6 * 3600):
            e.step(now + i)
        self.assertEqual(e.people["p0"].mode, "sleep")

    def test_degenerate_configs(self):
        only = {"rooms": [{"id": "a", "type": "living", "lamps": [{"entity_id": "light.a"}]}],
                "persons": [{"id": "p"}]}
        for cfg in (default_config(), normalize({}), normalize(only),
                    normalize({**only, "persons": []}),
                    normalize({**only, "persons": [{"id": "p", "wake": "14:00", "sleep": "06:00", "jitter": 120}]}),
                    normalize({**only, "persons": [{"id": "p", "wake": "08:00", "sleep": "08:00"}]})):
            _, lamps = run(cfg, days=1.5)
            self.assertEqual(lamps.alone, [])

    def test_config_change_while_running(self):
        cfg = flat()
        rng = random.Random(3)

        def change(e, lamps, now):
            if int(now) % 600 == 0:
                keep = {r["id"] for r in cfg["rooms"] if rng.random() < 0.7}
                e.update_config(normalize({
                    "rooms": [r for r in cfg["rooms"] if r["id"] in keep], "links": cfg["links"],
                    "persons": cfg["persons"][:rng.randint(0, 2)]}), now)
        run(cfg, days=2, each=change)

    def test_light_in_a_room_that_is_cut_off(self):
        cfg = flat(2)
        cut = normalize({**cfg, "links": [l for l in cfg["links"] if l["b"] not in ("living", "office")]})
        state = {"kept": 0}

        def each(e, lamps, now):
            lit = {r for r in ("living", "kitchen", "office") if e._lit(r)}
            if "at" not in state:
                if not lit and e.dark and not {p.room for p in e.people.values()} & {"living", "kitchen", "office"}:
                    lamps["light.living_0"] = lamps["light.office_0"] = lamps["light.kitchen_1"] = True
                    state["at"], state["events"] = now, len(lamps.events)
                    e.occupied = frozenset(["living"])               # a real person looks after the light there
                    e.update_config(cut, now)
                    e.occupied = frozenset()
                    self.assertEqual({n["room"] for n in e.log if n["code"] == "off_cut"}, {"kitchen", "office"})
            elif now > state["at"] + 200:
                self.assertFalse(e._lit("office") or e._lit("kitchen"))
                state["kept"] += e._lit("living")
        e, lamps = run(cfg, days=2, each=each)
        self.assertTrue(state["kept"])
        self.assertGreater(len(lamps.events), state["events"] + 20)      # life goes on in the other rooms

    def test_nobody_is_left(self):
        cfg = flat(2, forget_percent=100)
        nobody, state = normalize({**cfg, "persons": []}), {}

        def each(e, lamps, now):
            if "at" not in state and sum(map(e._lit, e.rooms)) > 2:
                state["at"] = now
                e.update_config(nobody, now)
            elif now > state.get("at", now) + 200:
                self.assertFalse(any(map(e._lit, e.rooms)))
        run(cfg, days=1, each=each)
        self.assertIn("at", state)

    def test_rooms_without_a_working_lamp_are_no_destination(self):
        cfg = flat(2, night_trip_percent=0)
        for r in cfg["rooms"]:
            for l in r["lamps"] if r["id"] == "office" else ():
                l["enabled"] = "off"
        cfg = scoped(normalize(cfg), None, {l["entity_id"] for r in cfg["rooms"] for l in r["lamps"] if l["enabled"] == "off"})
        self.assertTrue(next(r for r in cfg["rooms"] if r["id"] == "office")["unused"])
        visits = {}

        def each(e, lamps, now):
            for p in e.people.values():
                if p.mode == "stay" and not p.transit:
                    visits[p.room] = visits.get(p.room, 0) + 1
        _, lamps = run(cfg, days=3, each=each, prepare=lambda lamps: lamps.update({"light.kitchen_0": None, "light.kitchen_1": None}))
        self.assertEqual(set(visits) & {"office", "kitchen"}, set())
        self.assertGreater(len([1 for _, e, on in lamps.events if on]), 20)         # life goes on in the other rooms

    def test_real_people_are_left_alone(self):
        """While somebody is in the living room, ghosts neither enter it nor touch its lamps."""
        cfg, state = flat(3, forget_percent=60), {"since": None, "inside": set(), "entered": []}

        def each(e, lamps, now):
            hour = datetime.fromtimestamp(now, TZ).hour
            busy = frozenset(["living"]) if 18 <= hour < 21 else frozenset()
            if busy != e.occupied:
                e.occupy(busy)
                state["since"] = len(lamps.events) if busy else None
                state["inside"] = {p.id for p in e.people.values() if p.room == "living"}
            if busy:
                self.assertFalse([x for x in lamps.events[state["since"]:] if "living" in x[1]])
                here = {p.id for p in e.people.values() if p.room == "living"}
                state["entered"] += here - state["inside"]
                state["inside"] &= here
        _, lamps = run(cfg, days=3, each=each)
        self.assertEqual(state["entered"], [])
        used = {e.split(".")[1][:-2] for t, e, on in lamps.events if on and 19 <= datetime.fromtimestamp(t, TZ).hour < 21}
        self.assertLessEqual(used, {"hall", "bath", "bed", "office"})             # the kitchen is behind the living room
        self.assertIn("living", {e.split(".")[1][:-2] for _, e, _ in lamps.events})

    def test_nobody_starts_next_to_a_real_person(self):
        cfg, now = flat(3), datetime(2026, 12, 10, 18, tzinfo=TZ).timestamp()
        for busy in (["living"], ["bed"], ["hall"], ["bed", "hall", "living"], ["hall", "living", "kitchen", "bath", "office"]):
            started = set()
            for seed in range(30):
                e = Engine(cfg, Lamps(cfg), TZ, 51.5, 10.0, now, random.Random(seed), occupied=frozenset(busy))
                started |= {p.room for p in e.people.values()}
            self.assertFalse(started & set(busy), busy)
        e = Engine(cfg, Lamps(cfg), TZ, 51.5, 10.0, now, random.Random(1), occupied=frozenset(e.rooms))
        self.assertEqual({p.room for p in e.people.values()} - set(e.rooms), set())      # nowhere else to be
        e = Engine(cfg, Lamps(cfg), TZ, 51.5, 10.0, now + 9 * 3600, random.Random(1), occupied=frozenset(["bed"]))
        self.assertEqual({(p.mode, p.room) for p in e.people.values()}, {("sleep", "bed")})             # in bed all the same

    def test_sleeps_next_to_a_real_person(self):
        """The light belongs to the real person. Falling asleep does not depend on it, and it goes off once nobody is there."""
        cfg, state = flat(1, night_trip_percent=0), {}
        cfg["rooms"].append({"id": "stairs", "name": "stairs", "type": "hallway", "lamps": [{"entity_id": "light.stairs_0", "night": "on"}]})
        cfg["links"].append({"a": "hall", "b": "stairs"})
        cfg = normalize(cfg)

        def each(e, lamps, now):
            p, hour = e.people["p0"], datetime.fromtimestamp(now, TZ).hour
            if "at" not in state:
                if p.purpose == "bed" and p.room == "bed" and p.mode == "stay" and (lamps["light.bed_0"] or lamps["light.bed_1"]) and not e.pending:
                    e.occupy(frozenset(["bed"]))
                    state.update(at=now, events=len(lamps.events))
            elif now == state["at"] + 3600:
                self.assertEqual((p.mode, p.in_bed, e._lit("bed")), ("sleep", "bed", True))
                self.assertTrue(lamps["light.stairs_0"])                     # night light
                self.assertFalse([x for x in lamps.events[state["events"]:] if ".bed" in x[1]])
                e.occupy(frozenset())
            elif now == state["at"] + 3 * 3600:
                self.assertEqual((p.mode, e._lit("bed")), ("sleep", False))
                state["done"] = hour
        run(cfg, days=1, each=each)
        self.assertIn("done", state)

    def test_lamp_switched_on_by_hand_stays_on(self):
        cfg = flat(2, forget_percent=0)

        def each(e, lamps, now):
            if int(now) % 86400 == 61200:                          # 18:00
                lamps["light.office_0"] = True
                e.hands.add("light.office_0")
            if int(now) % 86400 == 72000:                          # 21:00: switched off again
                lamps["light.office_0"] = False
                e.hands.discard("light.office_0")
            if "light.office_0" in e.hands:
                self.assertTrue(lamps["light.office_0"])
                self.assertFalse(any(x == "light.office_1" and now - t < 1 and on for t, x, on in lamps.events[-3:]))     # it is bright already
        run(cfg, days=2, each=each)

    def test_unavailable_lamps(self):
        _, lamps = run(flat(), days=1, prepare=lambda l: l.update({k: None for k in l if "living" in k}))
        self.assertFalse([e for e in lamps.events if "living" in e[1]])


class ModelTest(unittest.TestCase):
    def test_lamp_only_once_and_clamped(self):
        c = normalize({"rooms": [
            {"id": "a", "mean": 1e9, "lamps": [{"entity_id": "light.x"}, {"entity_id": "lock.door"}]},
            {"id": "b", "mean": float("nan"), "lamps": [{"entity_id": "light.x", "chance": 500}]}],
            "links": [{"a": "a", "b": "b"}, {"a": "b", "b": "a"}, {"a": "a", "b": "zz"}]})
        self.assertEqual([len(r["lamps"]) for r in c["rooms"]], [1, 0])
        self.assertEqual(c["rooms"][0]["days"]["stay"], [[[0, 600], [24, 600]]] * 7)
        self.assertIsNone(c["rooms"][1]["days"])
        self.assertEqual(len(c["links"]), 1)
        self.assertEqual(normalize(c), c)

    def test_strange_numbers(self):
        for value, x in ((10 ** 400, 20000), (-10 ** 400, -20000), (1e308, 20000), (float("inf"), 0), (float("nan"), 0), ("5", 0), (True, 0)):
            room = normalize({"rooms": [{"id": "a", "type": "living", "x": value, "days": {"curve": [[[0, value], [24, 5]]] * 7}}]})["rooms"][0]
            self.assertEqual(room["x"], x)

    def test_old_config(self):
        c = normalize({"rooms": [{"id": "a", "type": "office", "mean": 50, "sd": 25, "weight": 1, "weight_weekend": 1},
                                 {"id": "b", "type": "office", "mean": 20, "sd": 25, "weight": 2, "weight_weekend": 0}],
                       "persons": [{"id": "p", "wake": "07:00", "sleep": "23:30"},
                                   {"id": "q", "wake": "07:00", "wake_weekend": "10:00", "sleep": "22:00", "sleep_weekend": "01:00"}]})
        self.assertIsNone(c["rooms"][0]["days"])
        days = c["rooms"][1]["days"]
        self.assertEqual((days["stay"], days["spread"]), ([[[0, 20], [24, 20]]] * 7, [125] * 7))
        self.assertEqual(days["curve"][5], [[x, 0] for x, _ in CURVES["office"][1]])
        self.assertEqual(days["curve"][0][3], [10, 99.0])     # 70 * sqrt(2)
        p, q = c["persons"]
        self.assertEqual((p["wake"][4:], p["sleep"][3:]), (["07:00", "08:30", "08:30"], ["23:30", "00:15", "00:15", "23:30"]))
        self.assertEqual((q["wake"][4:], q["sleep"][3:]), (["07:00", "10:00", "10:00"], ["22:00", "01:00", "01:00", "22:00"]))
        self.assertEqual(normalize(c), c)

    def test_usage_of_0_3_0_becomes_curves(self):
        old = {"mean": [50] * 7, "sd": [25] * 7, "usage": [1, 1, 0, 1, 1, 0.5, 2]}
        c = normalize({"types": {"office": old, "kitchen": {"mean": [15] * 7, "sd": [8] * 7, "usage": [1] * 5 + [1.5] * 2}},
                       "rooms": [{"id": "a", "type": "office", "days": None}]})
        self.assertEqual(list(c["types"]), ["office"])        # the kitchen was unchanged
        curve, base = c["types"]["office"]["curve"], suggested_days("office")["curve"]
        self.assertEqual([curve[d] == base[d] for d in range(7)], [True, True, False, True, True, True, False])
        self.assertEqual({y for _, y in curve[2]}, {0})
        self.assertEqual(curve[6][2][1], 70)                  # 35, four times as often
        self.assertEqual(normalize(c), c)

    def test_routine_rooms_keep_simple_usage(self):
        days = {"mean": [9] * 7, "sd": [5] * 7, "usage": [1, 0, 2, 1, 1, 1, 1]}
        c = normalize({"types": {"bathroom": days, "toilet": suggested_days("toilet")},
                       "rooms": [{"id": "a", "type": "bedroom", "days": {"usage": [9] * 7, "curve": 1}},
                                 {"id": "b", "type": "bathroom", "mean": 9, "sd": 5, "weight": 2}]})
        self.assertEqual(c["types"], {"bathroom": days})
        self.assertEqual(c["rooms"][0]["days"], {"mean": [10] * 7, "sd": [6] * 7, "usage": [3] * 7})
        self.assertEqual(c["rooms"][1]["days"]["usage"], [2] * 7)
        self.assertEqual(normalize(c), c)

    def test_curves(self):
        self.assertEqual(set(CURVES) | set(PROFILES), set(ROOM_TYPES))
        for rtype in CURVES:
            days = suggested_days(rtype)
            self.assertEqual(normalize({"types": {rtype: days}})["types"], {})
            self.assertTrue(set(STAYS) <= set(CURVES))
            for points in days["curve"] + days["stay"]:
                self.assertEqual((points[0][0], points[-1][0]), (0, 24))
                for (x0, y0), (x1, y1) in zip(points, points[1:]):
                    self.assertAlmostEqual(curve_at(points, x1), y1)
                    for i in range(11):                       # no overshoot
                        y = curve_at(points, x0 + (x1 - x0) * i / 10)
                        self.assertTrue(min(y0, y1) - 1e-9 <= y <= max(y0, y1) + 1e-9)

    def test_broken_curves(self):
        base = suggested_days("office")["curve"][0]

        def cleaned(curve):
            return normalize({"types": {"office": {"curve": [curve] * 7, "mean": [1] * 7}}})["types"]["office"]["curve"][0]
        for bad in (None, [], [[0, 1]], [[0, 1], [1]], [[0, 1], ["x", 2]], [[0, float("nan")], [24, 1]], [[i / 4, 1] for i in range(60)]):
            self.assertEqual(cleaned(bad), base)
        self.assertEqual(cleaned([[12, 500], [6.1, -3], [12, 40]]), [[0, 0], [6, 0], [12, 40], [24, 40]])

    def test_types_are_cleaned(self):
        c = normalize({"types": {"office": {"mean": [1e9] + [50] * 6, "usage": "x"}, "kitchen": {}, "door": {"mean": [9] * 7}, "zz": {}}})
        self.assertEqual(list(c["types"]), ["office"])
        self.assertEqual(c["types"]["office"]["stay"], [[[0, 600], [24, 600]]] + suggested_days("office")["stay"][1:])

    def test_rejects_broken_structure(self):
        for bad in ([], {"rooms": 1}, {"rooms": [{"id": "a b"}]}, {"rooms": [{"id": "a"}, {"id": "a"}]}, {"persons": [1]}):
            with self.assertRaises(ConfigError):
                normalize(bad)

    def test_sun(self):
        noon = datetime(2026, 6, 21, 13, 22, tzinfo=TZ).timestamp()
        self.assertAlmostEqual(elevation(noon, 51.5, 10.0), 61.9, delta=0.3)
        self.assertLess(elevation(noon + 43200, 51.5, 10.0), -10)


if __name__ == "__main__":
    unittest.main()
