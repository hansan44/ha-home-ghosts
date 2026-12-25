"""Shutters in the simulation (standard library only)."""
import os
import random
import sys
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "home_ghosts", "app")]
from engine import Engine  # noqa: E402
from model import normalize  # noqa: E402
from shutters import RealShutters, VirtualShutters, allowed  # noqa: E402
from sun import elevation  # noqa: E402
from test_engine import TZ, Lamps, flat  # noqa: E402

COVERED = ("living", "kitchen", "bed", "office")
LAT, LON = 51.5, 10.0


def home(persons=2, blackout=True, people=None, **settings):
    cfg = flat(persons)
    rooms = [{**r, "covers": [f"cover.{r['id']}_{k}" for k in range(2)] if r["id"] in COVERED else [], "blackout": blackout} for r in cfg["rooms"]]
    rooms.append({"id": "door", "type": "door"})
    persons = [{**p, **(people or {})} for p in cfg["persons"]]
    return normalize({**cfg, "rooms": rooms, "links": [*cfg["links"], {"a": "hall", "b": "door"}], "persons": persons, "settings": {**cfg["settings"], "shutter_skip_percent": 0, **settings}})


class Covers(VirtualShutters):
    broken = ()

    def __init__(self, engine_of, closed=False):
        super().__init__(closed)
        self.engine_of, self.events, self.alone, self.positions = engine_of, [], [], []
        self.blocked, self.reasons, self.wrong = {}, [], []

    def get(self, entity):
        return None if entity in self.broken else super().get(entity)

    target = get

    def limit(self, entity):
        return self.blocked.get(entity, 100), "binary_sensor.door"

    def set(self, entity, position, reason=""):
        super().set(entity, position)
        self.reasons.append((entity, reason))
        if position > self.limit(entity)[0]:
            self.wrong.append((self.engine_of().now, entity, position))
        e = self.engine_of()
        self.events.append((e.now, entity, position > 0))
        self.positions.append((e.now, entity, position))
        if not any(p.room == entity[6:-2] and p.mode not in ("sleep", "out") for p in e.people.values()):
            self.alone.append((e.now, entity))


def run(cfg, days, start, seed=1, active=True, each=None, closed=False, broken=()):
    box = {}
    covers = Covers(lambda: box["e"], closed)
    covers.broken = broken
    lamps, now = Lamps(cfg), datetime(*start, tzinfo=TZ).timestamp()
    e = box["e"] = lamps.engine = Engine(cfg, lamps, TZ, LAT, LON, now, random.Random(seed), covers=covers)
    e.shutters.active = active
    for i in range(0, int(days * 86400), 2):
        e.step(now + i)
        if each:
            each(e, now + i)
    return e, lamps, covers


hour = lambda ts: (lambda m: m.hour + m.minute / 60)(datetime.fromtimestamp(ts, TZ))


class MeddleTest(unittest.TestCase):
    def start(self, hour, **settings):
        cfg = home(1, people={"out": False, "errand_percent": 0}, **{"forget_minutes": 10, "shutter_delay": 1, **settings})
        self.covers, lamps = Covers(lambda: self.e, hour >= 17), Lamps(cfg)
        self.now = datetime(2026, 12, 10, hour, tzinfo=TZ).timestamp()
        self.e = lamps.engine = Engine(cfg, lamps, TZ, LAT, LON, self.now, random.Random(2), covers=self.covers)
        self.e.shutters.active = True
        self.go(60)

    def go(self, seconds):
        for _ in range(seconds):
            self.now += 1
            self.e.step(self.now)

    def settle(self, room, seconds):
        p = next(iter(self.e.people.values()))
        p.room, p.kind, p.mode, p.path, p.queue, p.transit, p.until, p.purpose = room, None, "stay", [], [], False, self.now + seconds, "normal"

    def test_put_right_later_unless_it_was_the_ghost_itself(self):
        for hour, position, usual in ((12, 60, 0), (20, 30, 100)):
            self.start(hour)
            self.settle("living", 5400)
            self.e.shutters.meddle("office", "cover.office_0", position, self.now, "Shutter")         # nobody there
            self.e.shutters.meddle("living", "cover.living_0", position, self.now, "Shutter")
            self.assertEqual([(x["code"], x["percent"]) for x in list(self.e.log)[-2:]], [("meddle_shut_alone", position), ("meddle_shut", position)])
            self.go(2)
            self.assertEqual((self.covers.get("cover.office_0"), self.covers.get("cover.living_0"), self.covers.reasons[-1][1]), (position, position, "user"))
            self.go(5000)
            self.assertEqual((self.covers.get("cover.office_0"), self.covers.get("cover.living_0")), (usual, position))
            self.assertEqual(self.covers.alone, [(t, c) for t, c in self.covers.alone if c == "cover.office_0"][:1])          # only the user moves something in an empty room

    def test_as_far_down_as_people_do_it_is_fine(self):
        self.start(20, shutter_full_percent=0, shutter_partial_from=70, shutter_partial_to=90)
        self.settle("living", 9000)
        self.e.shutters.meddle("office", "cover.office_0", 75, self.now, "Shutter")
        self.go(5000)
        self.assertEqual(self.covers.get("cover.office_0"), 75)


class ShutterTest(unittest.TestCase):
    def test_inactive_module_changes_nothing(self):
        with_covers, without = home(), home()
        for r in without["rooms"]:
            r["covers"] = []
        _, a, covers = run(with_covers, 2, (2026, 12, 10, 12), active=False)
        _, b, _ = run(without, 2, (2026, 12, 10, 12))
        self.assertEqual(covers.events, [])
        self.assertEqual(a.events, b.events)

    def test_every_shutter_moves_twice_a_day_with_somebody_there(self):
        for seed in range(3):
            _, _, covers = run(home(), 5, (2026, 3, 9, 12), seed=seed)
            self.assertEqual(covers.alone, [])
            for room in COVERED:
                for k in (0, 1):
                    events = [(t, closed) for t, c, closed in covers.events if c == f"cover.{room}_{k}"]
                    self.assertEqual([c for _, c in events], [True, False] * 5, (room, seed))
                    for t, closed in events:
                        if closed:                   # dusk plus the usual delay
                            self.assertLess(elevation(t, LAT, LON), 0)
                            self.assertLess(hour(t) if hour(t) > 12 else 24, 21)
                        else:
                            self.assertTrue(6.5 < hour(t) < 11, hour(t))
            times = [round(hour(t), 2) for t, c, closed in covers.events if closed and c.endswith("_0")]
            self.assertGreater(len(set(times)), 10)          # not all at once

    def test_no_light_in_covered_rooms(self):
        seen, since = {"dark": 0}, {}

        def check(e, now):
            for r in COVERED:
                if e.shutters.shaded(r) and any(lamp for name, lamp in e.lamps.items() if f".{r}_" in name):
                    self.assertLess(now - since.setdefault(r, now), 15, r)       # just being switched off
                else:
                    since.pop(r, None)
                seen["dark"] += e.shutters.shaded(r)
        _, lamps, _ = run(home(forget_percent=40), 3, (2026, 12, 10, 12), each=check)
        self.assertGreater(seen["dark"], 1000)
        self.assertEqual(lamps.alone, [])
        self.assertTrue(any(on and "hall" in e for _, e, on in lamps.events))      # rooms without shutters as always
        self.assertTrue(any(on and "living" in e for _, e, on in lamps.events))    # between dusk and closing

    def test_shutters_with_gaps_or_without_the_rule_keep_the_light(self):
        for cfg in (home(blackout=False), home(shutter_light=False)):
            count = [0]
            run(cfg, 1, (2026, 12, 10, 15), each=lambda e, now: count.__setitem__(0, count[0] + (e._lit("living") and e.shutters.covers.get("cover.living_0") == 100)))
            self.assertGreater(count[0], 500)

    def test_bedroom_in_summer_and_long_sleep(self):
        asleep = []
        cfg = home(1, people={"wake": ["09:30"] * 7, "sleep": ["21:15"] * 7, "jitter": 0})

        def check(e, now):
            p = next(iter(e.people.values()))
            if p.mode == "sleep":
                asleep.append(e.shutters.covers.get("cover.bed_0"))
        _, _, covers = run(cfg, 3, (2026, 6, 20, 12), each=check)
        self.assertTrue(asleep and all(asleep))              # closed before the sun is down, open only after getting up
        opened = [hour(t) for t, c, closed in covers.events if c == "cover.bed_0" and not closed]
        self.assertEqual(len(opened), 3)
        self.assertTrue(all(9.4 < h < 11 for h in opened), opened)

    def test_leaving_before_sunrise_opens_them(self):
        cfg = home(1, people={"wake": ["05:30"] * 7, "sleep": ["22:00"] * 7, "jitter": 0, "out": True, "out_days": list(range(7)), "out_from": ["06:30"] * 7, "out_to": ["15:00"] * 7})
        noon = []
        run(cfg, 3, (2026, 12, 14, 18), each=lambda e, now: noon.append(e.shutters.covers.get("cover.living_0")) if abs(hour(now) - 12) < 0.01 else None)
        self.assertTrue(noon and not any(noon))

    def test_only_shade_rule(self):
        _, lamps, covers = run(home(shutter_drive=False), 1, (2026, 12, 10, 15), closed=True)
        self.assertEqual(covers.events, [])
        self.assertFalse(any("living" in e for _, e, _ in lamps.events))

    def test_some_are_left_open(self):
        _, _, covers = run(home(shutter_skip_percent=50), 8, (2026, 3, 9, 12))
        closings = sum(closed for _, c, closed in covers.events if c == "cover.living_0")
        self.assertTrue(1 <= closings <= 7, closings)

    def test_real_person_prevents_the_last_round(self):
        """The shutters of their room are none of our business. The ghost goes to bed, or to work, all the same."""
        for people, mode, end in (({"jitter": 0}, "sleep", 2), ({"jitter": 0, "wake": "14:00", "sleep": "12:00", "out": True, "out_days": list(range(7)), "out_from": ["22:00"] * 7, "out_to": ["06:00"] * 7}, "out", 23)):
            cfg, state = home(1, people=people, night_trip_percent=0), {}

            def each(e, now):
                p, time = e.people["p0"], hour(now)
                if "room" not in state and time < 16 and p.room in COVERED and p.mode == "stay" and not p.transit:
                    state["room"] = p.room
                    e.occupy(frozenset(COVERED if mode == "out" else e.rooms))
                elif "room" in state and int(now) % 86400 // 3600 == end - 1:                       # UTC
                    state["mode"] = p.mode
            _, _, covers = run(cfg, 0.6, (2026, 12, 10, 14, 30), each=each)
            self.assertEqual(state["mode"], mode)
            self.assertFalse([c for _, c, _ in covers.events if state["room"] in c])

    def test_broken_shutter_blocks_nobody(self):
        moves = []
        e, _, covers = run(home(), 3, (2026, 3, 9, 12), broken=("cover.living_0", "cover.kitchen_0", "cover.kitchen_1"), each=lambda e, now: moves.append(len(e.log)))
        self.assertIn("cover.living_1", {c for _, c, _ in covers.events})
        self.assertLess(e.log_count, 1500)
        self.assertTrue(all(p.mode in ("stay", "leaving", "sleep", "out") for p in e.people.values()))

    def test_partly_closed(self):
        lit, cfg = [0], home(shutter_full_percent=0, shutter_partial_from=85, shutter_partial_to=60, forget_percent=30)

        def check(e, now):
            lit[0] += e._lit("living") and 60 <= e.shutters.covers.get("cover.living_0") <= 85
        _, lamps, covers = run(cfg, 5, (2026, 12, 10, 12), each=check)
        self.assertEqual((covers.alone, lamps.alone), ([], []))
        for room in ("living", "kitchen", "office"):
            moves = [p for _, c, p in covers.positions if c == f"cover.{room}_0"]
            self.assertEqual([p > 0 for p in moves], [True, False] * 5, room)          # opens again completely
            self.assertTrue(all(p == 0 or 60 <= p <= 85 for p in moves), moves)
            self.assertGreater(len(set(moves)), 3)
            other = [p for _, c, p in covers.positions if c == f"cover.{room}_1" and p]
            self.assertNotEqual([p for p in moves if p], other)                          # every shutter for itself
        self.assertGreater(lit[0], 1000)                                               # the lamps stay in use
        self.assertIn(100, [p for _, c, p in covers.positions if c == "cover.bed_0"])  # sleeping in the dark

    def test_partly_closed_sometimes_and_only_where_possible(self):
        def levels(cfg, adjustable, days=8):
            box = {}
            covers = Covers(lambda: box["e"])
            covers.adjustable = lambda c: adjustable
            now = datetime(2026, 3, 9, 12, tzinfo=TZ).timestamp()
            lamps = Lamps(cfg)
            e = box["e"] = lamps.engine = Engine(cfg, lamps, TZ, LAT, LON, now, random.Random(3), covers=covers)
            e.shutters.active = True
            for i in range(0, days * 86400, 5):
                e.step(now + i)
            return [p for _, c, p in covers.positions if p and "living" in c]
        some = levels(home(shutter_full_percent=70), True, 40)
        self.assertTrue(all(p == 100 or 70 <= p <= 90 for p in some), some)
        self.assertTrue(.55 < some.count(100) / len(some) < .85, some)
        self.assertEqual(set(levels(home(), True)), {100})                             # the default
        self.assertEqual(set(levels(home(shutter_full_percent=0), False)), {100})

    def test_setting_of_the_previous_version(self):
        for given, full in (({"shutter_partial_percent": 30}, 70), ({"shutter_partial_percent": 0}, 100), ({}, 100), ({"shutter_partial_percent": 30, "shutter_full_percent": 5}, 5)):
            settings = normalize({"settings": given})["settings"]
            self.assertEqual(settings["shutter_full_percent"], full)
            self.assertNotIn("shutter_partial_percent", settings)

    def test_editing_leaves_the_shutters_alone(self):
        cfg, now, covers = home(shutter_skip_percent=100), datetime(2026, 3, 9, 16, tzinfo=TZ).timestamp(), VirtualShutters()
        e = Engine(cfg, Lamps(cfg), TZ, LAT, LON, now, random.Random(1), covers=covers)
        e.lamps.engine, e.shutters.active = e, True
        for i in range(0, 6 * 3600, 2):
            if i % 3600 == 0:
                e.update_config(cfg, now + i)
            e.step(now + i)
        self.assertFalse(any(v for c, v in covers.items() if "bed" not in c), dict(covers))

    def test_config_change_while_running(self):
        cfg, now = home(), datetime(2026, 3, 9, 20, tzinfo=TZ).timestamp()
        covers = VirtualShutters()
        e = Engine(cfg, Lamps(cfg), TZ, LAT, LON, now, random.Random(1), covers=covers)
        e.lamps.engine = e
        e.shutters.active = True
        for i in range(7200):
            if i == 600:
                e.update_config({**cfg, "rooms": [{**r, "covers": []} if r["id"] == "living" else {**r, "covers": ["cover.new"]} if r["id"] == "hall" else r for r in cfg["rooms"]]}, now + i)
            e.step(now + i)
        self.assertTrue(covers["cover.new"])

    def test_only_shutters_are_ever_touched(self):
        class App:
            class ha:
                states = {f"cover.{k}": {"state": s, "attributes": {"device_class": k}} for k, s in
                          (("garage", "open"), ("gate", "open"), ("window", "open"), ("door", "open"), ("awning", "open"), ("shutter", "closing"), ("blind", "closed"))}
            spawn = staticmethod(lambda c: self.fail("moved") or c.close())
        real = RealShutters(App)
        for kind in ("garage", "gate", "window", "door", "awning"):
            real.set(f"cover.{kind}", True)
            self.assertIsNone(real.target(f"cover.{kind}"))
        self.assertEqual((real.get("cover.shutter"), real.target("cover.shutter"), real.get("cover.blind")), (0, 100, 100))

    def test_clean_setup(self):
        cfg = normalize({"rooms": [{"id": "a", "type": "living", "covers": ["cover.x", "cover.x", "light.y", 7]}, {"id": "b", "type": "door", "covers": ["cover.z"]}, {"id": "c", "covers": ["cover.x"]}],
                         "automations": {"automation.a": "never", "automation.b": "x", "light.c": "always"}, "settings": {"pause_automations": "yes"}})
        self.assertEqual([r["covers"] for r in cfg["rooms"]], [["cover.x"], [], []])
        self.assertEqual((cfg["automations"], cfg["settings"]["pause_automations"]), ({"automation.a": "never"}, False))


class StopTest(unittest.TestCase):
    """The door is opened while a real shutter goes down."""
    COVER, DOOR = "cover.terrace", "binary_sensor.door"

    def setUp(self):
        self.sent, self.now = [], 1000.0
        ha = SimpleNamespace(states={self.COVER: {"state": "open", "attributes": {"device_class": "shutter"}}, self.DOOR: {"state": "off"}}, CommandError=RuntimeError, call=self.call)
        app = SimpleNamespace(ha=ha, spawn=self.spawn, problems=SimpleNamespace(once=lambda *a: None),
                              config={"cover_options": {self.COVER: {"blockers": [{"entity": self.DOOR, "limit": None}], "via": "cover"}}})
        self.real, self.states = RealShutters(app), ha.states
        patch = mock.patch("shutters.time.time", lambda: self.now)
        patch.start()
        self.addCleanup(patch.stop)

    async def call(self, kind, service, **more):
        self.sent.append((round(self.now - 1000), service))

    @staticmethod
    def spawn(coro):
        try:
            coro.send(None)
        except StopIteration:
            pass

    def wait(self, seconds):
        for _ in range(seconds):
            self.now += 1
            self.real.check(self.now)

    def stops(self):
        return [t for t, service in self.sent if service == "stop_cover"]

    def set(self, state, entity=COVER, **attributes):
        self.states[entity] = {"state": state, "attributes": {"device_class": "shutter", **attributes}}
        self.real.check(self.now)

    def test_door_is_opened_before_the_shutter_says_that_it_moves(self):
        self.real.set(self.COVER, 100)
        self.wait(1)
        self.set("on", self.DOOR)
        self.assertEqual(self.stops(), [1])
        self.set("closing")                         # the command to stop was too early
        self.wait(2)
        self.assertEqual(self.stops(), [1])
        self.wait(1)
        self.assertEqual(self.stops(), [1, 4])
        self.set("open")
        self.wait(300)
        self.assertEqual(self.stops(), [1, 4])      # it stands: not again, that may mean "favourite position"
        self.assertEqual(self.sent[0], (0, "close_cover"))
        self.assertEqual(len(self.sent), 3)

    def test_shutter_that_never_says_that_it_moves(self):
        for more in ({}, {"assumed_state": True}):
            self.sent.clear()
            self.now = 1000.0
            self.set("off", self.DOOR)
            self.set("open", **more)
            self.real.set(self.COVER, 100)
            if more:
                self.set("closed", **more)          # only a guess
            self.wait(20)
            self.set("on", self.DOOR)
            self.wait(300)
            self.assertEqual(self.stops(), [20], more)

    def test_no_stop_while_it_stands(self):
        for moved in (True, False):
            self.sent.clear()
            self.now = 1000.0
            self.set("off", self.DOOR)
            self.set("open")
            self.real.set(self.COVER, 100)
            if moved:                               # somebody stops it halfway
                self.set("closing")
                self.wait(5)
                self.set("open", current_position=40)
            self.real.wanted.clear()
            self.wait(10 if moved else 95)
            self.set("on", self.DOOR)
            self.real.stop(self.COVER)
            self.wait(300)
            self.assertEqual(self.stops(), [], moved)

    def test_stop_is_not_repeated_forever(self):
        self.real.set(self.COVER, 100)
        self.set("closing")
        self.set("on", self.DOOR)
        self.wait(100)
        self.assertEqual(self.stops(), [0, 3, 6])

    def test_almost_closed_is_closed(self):
        """Many shutters stay at 1 to 5 percent and say "open"."""
        told = []
        self.real.app.problems.once = lambda *a: told.append(a)
        for position in (1, 5):
            self.now = 1000.0
            self.set("open", current_position=100)
            self.real.set(self.COVER, 100)
            self.set("closing", current_position=position)
            self.assertLess(self.real.get(self.COVER), 100)
            self.set("open", current_position=position)
            self.assertEqual(self.real.get(self.COVER), 100)
            self.wait(400)
            self.assertEqual((told, self.real.wanted), ([], {}))
        self.set("open", current_position=6)
        self.assertEqual(self.real.get(self.COVER), 94)
        self.set("open", current_position=100, supported_features=15)
        self.real.set(self.COVER, 95)                # a gap that is wanted
        self.set("open", current_position=5, supported_features=15)
        self.assertEqual(self.real.get(self.COVER), 95)

    def test_opening_and_closed_doors(self):
        self.set("closed")
        self.real.set(self.COVER, 0)
        self.set("on", self.DOOR)
        self.wait(50)
        self.set("open")
        self.set("off", self.DOOR)
        self.real.set(self.COVER, 100)
        self.set("closing")
        self.wait(30)
        self.set("closed")
        self.set("on", self.DOOR)
        self.wait(200)
        self.assertEqual([s for _, s in self.sent], ["open_cover", "close_cover"])


class BlockerTest(unittest.TestCase):
    DOOR = "cover.living_0"

    def evening(self, limits, days=1, cfg=None, **kw):
        """limits(hour): percent the terrace shutter may be closed at most."""
        def each(e, now):
            limit = limits(hour(now))
            e.shutters.covers.blocked = {} if limit == 100 else {self.DOOR: limit}
        return run(cfg or home(), days, (2026, 12, 10, 12), each=each, **kw)

    def test_open_door_keeps_the_shutter_open(self):
        e, _, covers = self.evening(lambda h: 0)
        self.assertNotIn(self.DOOR, [c for _, c, _ in covers.events])
        self.assertIn("cover.living_1", [c for _, c, _ in covers.events])
        self.assertEqual(covers.wrong, [])
        notes = [n for n in e.log if n["code"] == "shut_held"]
        self.assertEqual([(n["what"], n["room"]) for n in notes], [("binary_sensor.door", "living")])      # once, not again and again

    def test_closed_later(self):
        _, _, covers = self.evening(lambda h: 0 if 12 <= h < 20 else 100, days=0.45)
        self.assertEqual([down for _, c, down in covers.events if c == self.DOOR], [True])
        at = next(t for t, c, _ in covers.events if c == self.DOOR)
        self.assertTrue(20 <= hour(at) < 21, hour(at))
        self.assertEqual((covers.alone, covers.wrong), ([], []))

    def test_tilted_window(self):
        _, _, covers = self.evening(lambda h: 60 if 12 <= h < 20 else 100, days=0.45)
        self.assertEqual([p for _, c, p in covers.positions if c == self.DOOR], [60, 100])
        self.assertEqual(covers.wrong, [])

    def test_opening_is_never_blocked(self):
        _, _, covers = self.evening(lambda h: 0 if h < 12 else 100)
        self.assertEqual([down for _, c, down in covers.events if c == self.DOOR], [True, False])

    def test_earliest_time_and_minutes_of_darkness(self):
        first = lambda covers: min(hour(t) for t, _, down in covers.events if down)
        cfg = home(shutter_delay=0)
        usual = first(self.evening(lambda h: 100, days=0.45, cfg=cfg)[2])
        cfg = home(shutter_delay=0, shutter_dark_minutes=45)
        self.assertAlmostEqual(first(self.evening(lambda h: 100, days=0.45, cfg=cfg)[2]), usual + 0.75, delta=0.2)
        cfg["rules"]["shutter_from"] = {"from": ["12:00"] * 3 + ["19:30"] + ["12:00"] * 3}             # it is Thursday
        _, _, covers = self.evening(lambda h: 100, days=1, cfg=cfg)
        self.assertTrue(19.5 <= first(covers) < 20)
        self.assertEqual({down for t, _, down in covers.events if 5 < hour(t) < 12}, {False})
        self.assertLessEqual({r for _, r in covers.reasons}, {"evening", "bedtime", "morning"})

    def test_sensor_for_darkness(self):
        cfg = home(shutter_delay=0, shutter_darkness=True, shutter_dark_minutes=30)
        cfg["rules"]["darkness"] = {"entity": "sensor.lux", "op": "below", "value": "9"}

        def each(e, now):
            e.sense = lambda zone: hour(now) >= 21
        _, _, covers = run(cfg, 0.45, (2026, 12, 10, 12), each=each)
        self.assertGreaterEqual(min(hour(t) for t, _, down in covers.events if down and "bed" not in _), 21.45)

    def test_what_blocks(self):
        state = lambda s, **a: {"state": s, "attributes": a}
        for now, limit, most in ((None, None, 0), (state("unavailable"), 50, 0), (state("off"), None, 100), (state("on"), None, 0), (state("on"), 40, 40), (state("open"), 40, 0),
                                 (state("tilted"), 40, 40), (state("tilted"), None, 0), (state("closed"), 40, 100), (state("on", window_state="tilted"), 40, 40), (state("on", window_state="open"), 40, 0)):
            self.assertEqual(allowed(now, limit), most, (now, limit))

    def test_options_are_cleaned(self):
        cfg = home()
        raw = {"cover.living_0": {"blockers": [{"entity": "binary_sensor.a", "limit": 250}, {"entity": "x"}, 7], "via": "light.x"}, "cover.living_1": {"via": "event"}, "cover.bed_0": {"blockers": []}, "cover.other": {"via": "event"}}
        self.assertEqual(normalize({**cfg, "cover_options": raw})["cover_options"],
                         {"cover.living_0": {"blockers": [{"entity": "binary_sensor.a", "limit": 99}], "via": "cover"}, "cover.living_1": {"blockers": [], "via": "event"}})

if __name__ == "__main__":
    unittest.main()
