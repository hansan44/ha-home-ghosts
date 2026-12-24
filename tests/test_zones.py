"""Homes with several zones, e.g. apartments (standard library only)."""
import os
import random
import sys
import unittest
from datetime import datetime

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "home_ghosts", "app")]
from engine import Engine  # noqa: E402
from model import normalize  # noqa: E402
from scope import scoped  # noqa: E402
from test_engine import TZ, Lamps, flat, run  # noqa: E402

HOUSE = ("stairwell", "door")


def house(visits=(), people=2, **settings):
    """Two apartments with the same rooms, a stairwell between them and one front door."""
    def room(i, t, zones, n=2, **kw):
        return {"id": i, "name": i, "type": t, "zones": zones, "lamps": [{"entity_id": f"light.{i}_{k}"} for k in range(n)], **kw}
    rooms, links = [room("stairwell", "hallway", ["a", "b"], 1), room("door", "door", ["a", "b"], 0)], [("stairwell", "door")]
    for z in "ab":
        rooms += [room(f"{z}_{t}", t, [z], windowless=t == "bathroom") for t in ("hallway", "living", "kitchen", "bathroom", "bedroom")]
        links += [("stairwell", f"{z}_hallway"), *((f"{z}_hallway", f"{z}_{t}") for t in ("living", "bathroom", "bedroom")), (f"{z}_living", f"{z}_kitchen")]
    return normalize({"zones": [{"id": "a", "name": "Ground floor"}, {"id": "b", "name": "Upstairs"}], "rooms": rooms, "links": [{"a": a, "b": b} for a, b in links],
                      "persons": [{"id": f"{z}{i}", "zone": z, "visits": list(visits), "visit_percent": 40, "wake": "07:00", "sleep": "23:00", "errand_percent": 100} for z in "ab" for i in range(people)], "settings": settings})


class ZoneTest(unittest.TestCase):
    def rooms_of(self, cfg, days=2, **kw):
        """Rooms every person has been in, and the steps from one room to another that no connection allows."""
        seen = {}

        def each(e, lamps, now):
            for p in e.people.values():
                seen.setdefault(p.id, set()).add(p.room)
        e, lamps = run(cfg, days, each=each, **kw)
        return seen, lamps, e

    def test_nobody_enters_the_other_apartment(self):
        seen, lamps, _ = self.rooms_of(house())
        for person, rooms in seen.items():
            self.assertLessEqual(rooms, {r for r in rooms if r.startswith(person[0] + "_")} | set(HOUSE))
            self.assertIn(f"{person[0]}_living", rooms)
            self.assertIn("door", rooms)                      # through the shared stairwell
        self.assertEqual(lamps.alone, [])
        self.assertTrue(any(e == "light.stairwell_0" for _, e, _ in lamps.events))

    def test_visits(self):
        seen, lamps, _ = self.rooms_of(house(visits=["b"]))
        self.assertIn("b_living", seen["a0"] | seen["a1"])
        self.assertNotIn("b_bedroom", seen["a0"] | seen["a1"])
        self.assertFalse([r for p in ("b0", "b1") for r in seen[p] if r.startswith("a_")])        # not the other way round
        self.assertEqual(lamps.alone, [])

    def test_visitors_sleep_at_home(self):
        def each(e, lamps, now):
            for p in e.people.values():
                if p.mode == "sleep":
                    self.assertEqual(p.room, f"{p.id[0]}_bedroom")
        run(house(visits=["a", "b"]), 3, each=each)

    def test_only_what_is_on(self):
        cfg = scoped(house(), {"a"})
        self.assertEqual({r["id"][:2] for r in cfg["rooms"]} - {"a_"}, {"st", "do"})
        self.assertEqual({p["id"] for p in cfg["persons"]}, {"a0", "a1"})
        self.assertTrue(all(r["zones"] == ["a"] for r in cfg["rooms"]))
        self.assertEqual(normalize(cfg), cfg)
        _, lamps, _ = self.rooms_of(cfg)
        self.assertFalse([e for _, e, _ in lamps.events if ".b_" in e])
        self.assertEqual(scoped(house(), set())["rooms"], [])
        plain = flat()
        self.assertIs(scoped(plain, None), plain)

    def test_modules_of_a_zone(self):
        cfg = house()
        for r in cfg["rooms"]:
            r["covers"] = [f"cover.{r['id']}"] if r["id"] != "door" else []
        cfg["zones"][1].update(lamps=False)
        cfg["zones"][0].update(shutters=False)
        rooms = {r["id"]: r for r in scoped(normalize(cfg))["rooms"]}
        self.assertEqual((len(rooms["a_living"]["lamps"]), rooms["a_living"]["covers"]), (2, []))
        self.assertEqual((rooms["b_living"]["lamps"], len(rooms["b_living"]["covers"])), ([], 1))
        self.assertEqual((len(rooms["stairwell"]["lamps"]), len(rooms["stairwell"]["covers"])), (1, 1))

    def test_shared_room_never_flickers(self):
        """The light of a shared room goes on only when somebody is there, and off when the last one of all has left."""
        cfg, lit = house(forget_percent=0, people=3), []

        def each(e, lamps, now):
            inside = [p for p in e.people.values() if p.room == "stairwell" and p.mode not in ("sleep", "out")]
            if lamps.get("light.stairwell_0") and not inside:
                lit.append(now)
        _, lamps, _ = run(cfg, 3, each=each)[1], None, None
        self.assertEqual(lit, [])

    def test_zone_goes_on_and_off_while_running(self):
        full, lamps = house(), None
        now = datetime(2026, 12, 10, 18, tzinfo=TZ).timestamp()
        lamps = Lamps(full)
        only = {z: scoped(full, z) for z in (frozenset("a"), frozenset("ab"), frozenset("b"), frozenset())}
        e = lamps.engine = Engine(only[frozenset("a")], lamps, TZ, 51.5, 10.0, now, random.Random(3))
        for zones, begin in ((frozenset("ab"), "ab"), (frozenset("b"), "b"), (frozenset(), ""), (frozenset("a"), "a")):
            now += 5400
            for i in range(5400):
                e.step(now - 5400 + i)
            before = {p.id: p.room for p in e.people.values()}
            e.update_config(only[zones], now)
            self.assertEqual({p.id[0] for p in e.people.values()}, set(begin))
            for p in e.people.values():
                if p.id in before:
                    self.assertEqual(p.room, before[p.id])      # whoever goes on living there does not notice
            count = len(lamps.events)
            for i in range(600):
                e.step(now + i)
            self.assertFalse([x for x in lamps.events[count:] if x[1][6] in "ab" and x[1][7] == "_" and x[1][6] not in begin])

    def test_sleepers_upstairs_do_not_matter_below(self):
        """"No light left on while sleeping" counts for each apartment."""
        cfg = house(forget_percent=100, forget_minutes=600)
        for p in cfg["persons"]:
            p.update(sleep=["20:00" if p["zone"] == "b" else "23:59"] * 7, errand_percent=0, jitter=0)
        late = [0]

        def each(e, lamps, now):
            if datetime.fromtimestamp(now, TZ).hour in (21, 22) and any(r.startswith("a_") for r in e.forgotten):
                late[0] += 1
            if datetime.fromtimestamp(now, TZ).hour in (21, 22):
                self.assertFalse([r for r in e.forgotten if r.startswith("b_") and e._lit(r) and e.forgotten[r] < now - 600])
        run(cfg, 1, each=each)
        self.assertGreater(late[0], 600)

    def test_clean_setup(self):
        cfg = normalize({"zones": [{"id": "a"}, {"id": "b", "name": " B ", "music": False, "color": "red"}], "rooms": [{"id": "x"}, {"id": "y", "zones": ["b", "nope", "a", "b"]}],
                         "persons": [{"id": "p", "zone": "b", "visits": ["b", "a", "c"]}, {"id": "q", "zone": 7}]})
        self.assertEqual([r["zones"] for r in cfg["rooms"]], [["a"], ["a", "b"]])
        self.assertEqual([(p["zone"], p["visits"]) for p in cfg["persons"]], [("b", ["a"]), ("a", [])])
        self.assertEqual([(z["name"], z["music"], z["lamps"]) for z in cfg["zones"]], [("Zone 1", True, True), ("B", False, True)])
        self.assertEqual(normalize(cfg), cfg)
        without = normalize({**cfg, "zones": []})
        self.assertEqual(([r["zones"] for r in without["rooms"]], [p["zone"] for p in without["persons"]]), ([[], []], [None, None]))

    def test_learning_from_one_zone(self):
        """What is learned below must not change the rooms upstairs."""
        try:
            from learnjob import both_on, only_here
        except ImportError:
            self.skipTest("needs aiohttp")
        rows = both_on([[0, "off"], [10, "on"], [50, "off"]], [[0, "on"], [20, "off"], [30, "on"]])
        self.assertEqual(rows, [[0, "off"], [10, "on"], [20, "off"], [30, "on"], [50, "off"]])
        cfg = house()
        proposal = {"types": {"living": {"curve": 1}, "office": {"curve": 2}}, "rooms": {}, "settings": {"forget_minutes": 5}}
        only_here(cfg, "a", proposal)
        self.assertEqual(proposal, {"types": {"office": {"curve": 2}}, "rooms": {"a_living": {"curve": 1}}, "settings": {}})


if __name__ == "__main__":
    unittest.main()
