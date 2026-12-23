import os
import random
import sys
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "home_ghosts", "app"))
from engine import Engine  # noqa: E402
from model import ConfigError, default_config, normalize  # noqa: E402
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


class EngineTest(unittest.TestCase):
    def test_only_switches_with_person_present(self):
        for seed in range(4):
            _, lamps = run(flat(forget_percent=20), seed=seed)
            self.assertGreater(len(lamps.events), 50)
            self.assertEqual(lamps.alone, [])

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

    def test_unlinked_rooms_are_never_used(self):
        cfg = flat(persons=1)
        cfg["links"] = [l for l in cfg["links"] if l["b"] != "office"]
        _, lamps = run(cfg, days=2)
        self.assertFalse([e for e in lamps.events if "office" in e[1]])

    def test_weekend_times(self):
        cfg = flat(persons=1)
        cfg["persons"][0].update(jitter=0, wake="06:00", sleep="22:00", wake_weekend="09:00", sleep_weekend="00:30")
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

    def test_rooms_differ_at_the_weekend(self):
        def share(day, **office):
            cfg = flat(persons=1)
            next(r for r in cfg["rooms"] if r["id"] == "office").update(office)
            e = Engine(cfg, Lamps(cfg), TZ, 51.5, 10.0, 0, random.Random(1))
            p = e.people["p0"]
            p.room = "hall"
            now = datetime(2026, 12, day, 14, tzinfo=TZ).timestamp()
            return sum(e._choose(p, now) == "office" for _ in range(2000)) / 2000
        self.assertGreater(share(11), 2 * share(12))
        self.assertEqual(share(12, weight_weekend=0), 0)
        self.assertGreater(share(11, weight_weekend=0), 0)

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
        self.assertEqual(c["rooms"][0]["mean"], 600)
        self.assertEqual(c["rooms"][1]["mean"], 10)
        self.assertEqual(len(c["links"]), 1)
        self.assertEqual(normalize(c), c)

    def test_old_config_gets_weekend_values(self):
        c = normalize({"rooms": [{"id": "a", "weight": 2}], "persons": [{"id": "p", "wake": "07:00", "sleep": "23:30"}]})
        self.assertEqual((c["persons"][0]["wake_weekend"], c["persons"][0]["sleep_weekend"]), ("08:30", "00:15"))
        self.assertEqual(c["rooms"][0]["weight_weekend"], 2)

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
