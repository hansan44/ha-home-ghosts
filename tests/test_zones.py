"""Homes with several zones, e.g. apartments (standard library only)."""
import os
import random
import sys
import unittest
from datetime import datetime

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "home_ghosts", "app")]
from engine import Engine  # noqa: E402
from model import in_window, normalize  # noqa: E402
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

    def test_light_where_nobody_lives(self):
        """A cellar with a zone of its own: whoever visits it sees to the light as well, also at night."""
        cfg = flat(2, forget_percent=100, forget_minutes=30)
        for r in cfg["rooms"]:
            r["zones"] = ["cellar"] if r["id"] == "office" else ["home"]
        cfg = normalize({**cfg, "zones": [{"id": "home", "name": "Home"}, {"id": "cellar", "name": "Cellar"}], "persons": [{**p, "zone": "home", "visits": ["cellar"], "visit_percent": 8} for p in cfg["persons"]]})
        for night in (True, False):
            cfg["settings"]["night_lights_off"], state = night, {"since": None, "longest": 0, "lit": 0}

            def each(e, lamps, now):
                alone = e._lit("office") and not any(p.room == "office" for p in e.people.values())
                state["since"] = (state["since"] or now) if alone else None
                state["lit"] += alone
                asleep = all(p.mode == "sleep" for p in e.people.values())
                if state["since"] and (night or not asleep):
                    state["longest"] = max(state["longest"], now - state["since"])
            _, lamps = run(cfg, days=4, seed=2, each=each)
            self.assertTrue(state["lit"])
            self.assertEqual(lamps.alone, [])
            self.assertLess(state["longest"], 5 * 3600 if night else 14 * 3600)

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


class RulesTest(unittest.TestCase):
    def test_hours_for_lamps(self):
        """Nothing is on outside the hours, and what is on at the end goes off within minutes, forgotten or not."""
        cfg = flat(2, forget_percent=80, forget_minutes=300)
        cfg["rules"]["window"] = {"days": [3, 4, 5], "from": ["17:30"] * 7, "to": ["21:00"] * 5 + ["01:00"] + ["21:00"]}      # Thursday to Saturday
        used = set()

        def each(e, lamps, now):
            at = datetime.fromtimestamp(now, TZ)
            if any(lamps.values()):
                used.add((at.weekday(), at.hour, at.minute))
        run(cfg, days=5, each=each)
        self.assertLessEqual({d for d, _, _ in used}, {3, 4, 5, 6})
        for day, hour, minute in used:
            clock = hour * 60 + minute
            if day in (3, 4):
                self.assertTrue(17 * 60 + 30 <= clock <= 21 * 60 + 4, (day, hour, minute))
            elif day == 5:
                self.assertGreaterEqual(clock, 17 * 60 + 30)
            else:
                self.assertLessEqual(clock, 64)               # Saturday night
        self.assertIn(21, {h for d, h, _ in used if d == 5})

    def test_window(self):
        window = {"days": [0], "from": ["22:00"] * 7, "to": ["02:00"] * 7}
        at = lambda day, hour: in_window(window, datetime(2026, 12, 13 + day, hour, tzinfo=TZ))         # day 1 is a Monday
        self.assertEqual([at(1, 1), at(1, 21), at(1, 23), at(2, 1), at(2, 2), at(2, 23)], [False, False, True, True, False, False])
        self.assertTrue(in_window(None, datetime.now()))

    def test_window_of_the_day_before(self):
        """Only counts after midnight, and only if it lasts that long."""
        at = lambda window, day, hour: in_window(window, datetime(2026, 12, 13 + day, hour, tzinfo=TZ))         # day 1 is a Monday
        monday = {"days": [0], "from": ["16:30"] * 7, "to": ["23:30"] * 7}
        self.assertEqual([at(monday, 1, 17), at(monday, 2, 17), at(monday, 3, 17)], [True, False, False])
        longer = {"days": list(range(7)), "from": ["16:30"] * 7, "to": ["22:00"] * 5 + ["23:30", "22:00"]}
        self.assertEqual([at(longer, 5, 23), at(longer, 6, 23), at(longer, 7, 23), at(longer, 7, 21)], [False, True, False, True])
        always = {"days": [2], "from": ["12:00"] * 7, "to": ["12:00"] * 7}                                      # around the clock
        self.assertEqual([at(always, 3, 11), at(always, 3, 12), at(always, 4, 11), at(always, 4, 12)], [False, True, True, False])

    def test_darkness_sensor_replaces_the_sun(self):
        cfg = flat(2)
        cfg["rules"]["darkness"] = {"entity": "sensor.lux", "op": "below", "value": "50"}
        state = {"dark": True}
        e, lamps = run(cfg, days=0.2, start=(2026, 6, 15, 11), each=lambda e, lamps, now: setattr(e, "sense", lambda zone: state["dark"]))
        self.assertTrue(any(on and "bath" not in lamp for _, lamp, on in lamps.events))              # around noon in June
        state["dark"] = None                                               # not known: the sun decides
        now = e.now
        for i in range(3600):
            e.step(now + i)
        self.assertFalse(e.dark)

    def test_zones_have_their_own_hours(self):
        cfg = house()
        cfg["zones"][1]["rules"] = {"window": {"days": list(range(7)), "from": ["19:00"] * 7, "to": ["20:00"] * 7}}
        cfg = normalize(cfg)
        self.assertEqual(cfg["zones"][0]["rules"], {})
        _, lamps = run(cfg, 2)
        hours = {z: {datetime.fromtimestamp(t, TZ).hour for t, e, on in lamps.events if on and e.startswith(f"light.{z}_")} for z in "ab"}
        self.assertEqual(hours["b"], {19})
        self.assertGreater(len(hours["a"]), 4)
        shared = {datetime.fromtimestamp(t, TZ).hour for t, e, on in lamps.events if on and "stairwell" in e}
        self.assertTrue(shared - {19})                        # goes by the zone that allows more

    def test_rules_are_cleaned(self):
        rules = normalize({"rules": {"darkness": {"entity": "nonsense"}, "window": {"from": "17:00", "days": [9, 1]}}, "zones": [{"id": "z", "rules": {"window": None, "x": 1}}]})
        self.assertIsNone(rules["rules"]["darkness"])
        self.assertEqual((rules["rules"]["window"]["days"], rules["rules"]["window"]["from"][3], rules["rules"]["window"]["to"][3]), ([1], "17:00", "23:30"))
        self.assertEqual(rules["zones"][0]["rules"], {"window": None})

if __name__ == "__main__":
    unittest.main()
