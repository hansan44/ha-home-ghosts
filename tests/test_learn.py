"""Learning from lamps: homes with a known routine must be recognised (standard library only)."""
import os
import random
import sys
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "home_ghosts", "app"))
from engine import Engine  # noqa: E402
from learn import Learner, dim_range, merge, simplified, values_of  # noqa: E402
from model import curve_at, effective_days, normalize  # noqa: E402

BERLIN = ("Europe/Berlin", 52.5, 13.4)


def rooms(spec):
    return [{"id": i, "name": i, "type": t, "lamps": [{"entity_id": f"light.{i}_{k}", "chance": 100 if k == 0 else 50} for k in range(n)], **more}
            for i, t, n, more in ((*s, {})[:4] if len(s) == 3 else s for s in spec)]


def level(use, stay, spread=30):
    return {"curve": [[[0, use], [24, use]]] * 7, "stay": [[[0, stay], [24, stay]]] * 7, "spread": [spread] * 7}


FLAT = {"rooms": rooms([("hall", "hallway", 1), ("living", "living", 3), ("kitchen", "kitchen", 1), ("bath", "bathroom", 0), ("bed", "bedroom", 2),
                        ("office", "office", 1), ("door", "door", 0)]),
        "links": [{"a": "hall", "b": r} for r in ("living", "bath", "bed", "office", "door")] + [{"a": "living", "b": "kitchen"}]}


def person(i, **more):
    return {"id": i, "name": i, **more}


def live(cfg, days, start, place=BERLIN, seed=1):
    """Lamp and tracker history of a home whose people behave exactly like cfg."""
    tz, lat, lon = ZoneInfo(place[0]), place[1], place[2]
    history = {l["entity_id"]: [] for r in cfg["rooms"] for l in r["lamps"]}
    history.update({f"person.{p['id']}": [] for p in cfg["persons"]})

    class Lamps(dict):
        def set(self, entity, on):
            if self.get(entity) != on:
                self[entity] = on
                history[entity].append([engine.now + random.random(), "on" if on else "off"])

        def get(self, entity):
            return dict.get(self, entity, False)

    begin = datetime(*start, tzinfo=tz)
    now, end = begin.timestamp(), (begin + timedelta(days=days)).timestamp()
    for e in history:
        history[e].append([now, "home" if e.startswith("person.") else "off"])
    engine = Engine(cfg, Lamps(), tz, lat, lon, now, random.Random(seed))
    modes = {}
    while now < end:
        engine.step(now)
        for p in engine.people.values():
            home = "not_home" if p.mode == "out" else "home"
            if modes.get(p.id) != home:
                modes[p.id] = home
                history[f"person.{p.id}"].append([now, home])
        now += 5
    return history, begin.timestamp(), end


def learn(cfg, history, start, end, place=BERLIN, trackers=True, **more):
    return Learner({"config": cfg, "time_zone": place[0], "latitude": place[1], "longitude": place[2], "history": history, "start": start, "end": end,
                    "people": {p["id"]: f"person.{p['id']}" for p in cfg["persons"]} if trackers else {}, "helper": "input_boolean.home_ghosts", **more}).run()


ALL = {"usage", "stay", "times", "out", "lamps", "forget"}
minutes = lambda text: int(text[:2]) * 60 + int(text[3:])


def apart(a, b):
    d = abs(minutes(a) - minutes(b)) % 1440
    return min(d, 1440 - d)


class DimTest(unittest.TestCase):
    """Rows: hours, state, percent."""

    @staticmethod
    def range(*rows, **more):
        return dim_range([[h * 3600, s, p and p * 2.55] for h, s, p in rows], **more)

    def test_range_without_the_extremes(self):
        rows = [(0, "on", 100), (0.3, "on", 42), (5, "off", None), (6, "on", 58), (10, "off", None), (11, "on", 3), (11.3, "off", None), (12, "off", None)]
        self.assertEqual(self.range(*rows), {"from": 40, "to": 60})

    def test_always_full(self):
        self.assertIsNone(self.range((0, "on", 100), (2, "off", None), (3, "on", 98), (5, "off", None), (6, "on", 100), (7, "off", None)))

    def test_too_little_is_known(self):
        self.assertIs(self.range((0, "on", 40), (9, "off", None)), False)                                                            # once
        self.assertIs(self.range(*[(h, *x) for n in range(5) for h, x in ((n, ("on", 40)), (n + 0.1, ("off", None)))]), False)        # half an hour
        self.assertIs(self.range(*[(h, *x) for n in range(5) for h, x in ((n, ("on", None)), (n + 0.9, ("off", None)))]), False)      # does not say how bright
        self.assertIs(self.range(), False)

    def test_what_the_simulation_did_does_not_count(self):
        rows = [(h, *x) for n in range(0, 40, 2) for h, x in ((n, ("on", 80 if n < 20 else 30)), (n + 1, ("off", None)))]
        self.assertEqual(self.range(*rows, skip=[[20 * 3600, 41 * 3600]]), {"from": 80, "to": 80})
        self.assertEqual(self.range(*rows), {"from": 30, "to": 80})

    def test_apply(self):
        cfg = normalize({"rooms": [{"id": "a", "type": "living", "lamps": [{"entity_id": f"light.{x}", "dim": {"from": 10, "to": 20}} for x in "abc"]}]})
        learned = {**values_of(cfg), "dim": {"light.a": {"from": 40, "to": 60}, "light.b": None}}
        dims = lambda config: [l["dim"] for l in config["rooms"][0]["lamps"]]
        self.assertEqual(dims(merge(cfg, learned, {"dim"})), [{"from": 40, "to": 60}, None, {"from": 10, "to": 20}])
        self.assertEqual(dims(merge(cfg, learned, {"lamps"})), dims(cfg))
        old = {k: v for k, v in values_of(cfg).items() if k != "dim"}
        self.assertEqual(dims(merge(cfg, old, {"dim"})), dims(cfg))
        self.assertEqual(dims(merge(merge(cfg, learned, {"dim"}), values_of(cfg), {"dim"})), dims(cfg))


class LearnTest(unittest.TestCase):
    def close(self, a, b, most):
        self.assertLessEqual(apart(a, b), most, f"{a} instead of {b}")

    def test_finds_a_known_routine(self):
        base = normalize({**FLAT, "persons": [person("p", wake="07:00", sleep="23:00", jitter=30)]})
        truth = normalize({**FLAT, "types": {"living": level(40, 40), "kitchen": level(30, 15), "office": level(90, 80)}, "settings": {"forget_percent": 5},
                           "persons": [person("p", wake=["05:30"] * 5 + ["08:00"] * 2, sleep=["21:30"] * 4 + ["23:45"] * 2 + ["21:30"], jitter=15,
                                              out=True, out_days=[0, 1, 2, 3], out_from="07:00", out_to="15:30")]})
        history, start, end = live(truth, 21, (2026, 11, 30))
        result = learn(base, history, start, end)
        p = result["proposal"]["persons"]["p"]
        for d in range(7):
            self.close(p["wake"][d], truth["persons"][0]["wake"][d], 25)
            self.close(p["sleep"][d], truth["persons"][0]["sleep"][d], 40)
        self.assertEqual((p["out"], p["out_days"]), (True, [0, 1, 2, 3]))
        self.close(p["out_from"][0], "07:00", 15)
        self.close(p["out_to"][0], "15:30", 30)
        after = merge(base, result["proposal"], ALL)
        days = {r["id"]: effective_days(after, r) for r in after["rooms"] if r["type"] != "door"}
        at = lambda room, key, hour: curve_at(days[room][key][1], hour, 600)
        self.assertGreater(at("office", "curve", 18), at("living", "curve", 18) * 1.25)     # was the other way round
        self.assertGreater(at("office", "stay", 18), 50)
        self.assertLess(at("kitchen", "stay", 18), 25)
        self.assertGreater(result["compare"]["score"]["after"], result["compare"]["score"]["before"] + 15)
        self.assertGreater(result["compare"]["score"]["after"], 70)
        self.assertEqual(result["days"], 21)

    def test_right_values_stay_about_right(self):
        truth = normalize({**FLAT, "persons": [person("a"), person("b", wake="07:30", sleep="23:45")]})
        result = learn(truth, *live(truth, 14, (2026, 1, 12)))
        self.assertGreater(result["compare"]["score"]["after"], result["compare"]["score"]["before"] - 6)
        for i, p in enumerate(truth["persons"]):
            self.close(result["proposal"]["persons"][p["id"]]["sleep"][1], p["sleep"][1], 45)
            self.assertFalse(result["proposal"]["persons"][p["id"]]["out"])

    def test_getting_up_by_daylight(self):
        cfg = normalize({**FLAT, "persons": [person("p", wake="07:00", wake_weekend="09:00", sleep="23:00", jitter=40)]})
        p = learn(cfg, *live(cfg, 28, (2026, 10, 26)), sweeps=10)["proposal"]["persons"]["p"]
        self.close(p["wake"][0], "07:00", 25)
        self.close(p["wake"][6], "09:00", 40)          # not just the rare early days
        self.close(p["sleep"][0], "23:00", 25)

    def test_other_homes(self):
        """Southern summer, large house without trackers, studio without bedroom or hallway."""
        house = {"rooms": rooms([("h0", "hallway", 1), ("st", "stairs", 1), ("h1", "hallway", 1), ("liv", "living", 4), ("kit", "kitchen", 2), ("din", "dining", 1),
                                 ("wc", "toilet", 1, {"windowless": True}), ("gar", "garage", 1), ("bed", "bedroom", 2), ("k1", "kids", 1), ("k2", "kids", 1),
                                 ("bath", "bathroom", 2), ("cellar", "storage", 1, {"windowless": True}), ("shed", "other", 1)]),
                 "links": [{"a": a, "b": b} for a, b in (("h0", "liv"), ("h0", "kit"), ("kit", "din"), ("din", "liv"), ("h0", "wc"), ("h0", "gar"), ("h0", "st"),
                                                         ("st", "h1"), ("h1", "bed"), ("h1", "k1"), ("h1", "k2"), ("h1", "bath"), ("st", "cellar"))]}
        studio = {"rooms": rooms([("all", "living", 2), ("bath", "bathroom", 1, {"windowless": True}), ("kit", "kitchen", 1)]),
                  "links": [{"a": "all", "b": "bath"}, {"a": "all", "b": "kit"}]}
        for name, home, people, place in (("house", house, 4, ("America/Denver", 39.7, -105.0)), ("south", FLAT, 1, ("Australia/Adelaide", -34.9, 138.6)),
                                          ("studio", studio, 1, ("Asia/Kathmandu", 27.7, 85.3))):
            with self.subTest(name):
                cfg = normalize({**home, "persons": [person(f"p{i}", sleep=f"22:{i * 15:02d}") for i in range(people)]})
                result = learn(cfg, *live(cfg, 10, (2026, 12, 4), place), place, trackers=False, sweeps=12)
                after = merge(cfg, result["proposal"], ALL)
                self.assertEqual([r["id"] for r in after["rooms"]], [r["id"] for r in cfg["rooms"]])
                self.assertGreater(result["compare"]["score"]["after"], 50)
                self.close(after["persons"][-1]["sleep"][1], cfg["persons"][-1]["sleep"][1], 60)
                if name == "house":            # two rooms of a type get values of their own
                    self.assertTrue({"k1", "k2"} <= set(result["proposal"]["rooms"]))
                    self.assertNotIn("kids", result["proposal"]["types"])
                    self.assertNotIn("shed", result["proposal"]["rooms"])          # not connected

    def test_room_with_several_types(self):
        home = {"rooms": rooms([("hall", "hallway", 1), ("all", "living", 3, {"also": [{"type": "kitchen"}, {"type": "dining"}]}), ("bath", "bathroom", 1, {"windowless": True}),
                                ("bed", "bedroom", 2, {"also": [{"type": "office"}]})]), "links": [{"a": "hall", "b": r} for r in ("all", "bath", "bed")]}
        base = normalize({**home, "persons": [person("p")]})
        truth = normalize({**home, "types": {"living": level(35, 40), "kitchen": level(20, 15), "office": level(90, 80)}, "persons": [person("p")]})
        result = learn(base, *live(truth, 14, (2026, 11, 30)), trackers=False, sweeps=12)
        self.assertTrue({"living", "kitchen", "dining", "office", "bedroom"} <= set(result["proposal"]["types"]))
        after = merge(base, result["proposal"], ALL)
        evening = lambda cfg, kind: curve_at(effective_days(cfg, {"type": kind, "days": None})["curve"][1], 18, 100)
        self.assertGreater(evening(after, "office") / evening(after, "living"), 1.3 * evening(base, "office") / evening(base, "living"))
        self.assertGreater(result["compare"]["score"]["after"], result["compare"]["score"]["before"])
        own = normalize({**base, "rooms": [{**r, "also": [{**a, "days": level(12, 34)} for a in r["also"]]} for r in base["rooms"]]})
        self.assertEqual(merge(merge(own, {**result["proposal"], "rooms": {"all/kitchen": level(1, 2)}}, ALL), values_of(own), ALL), own)
        self.assertEqual(merge(own, {**result["proposal"], "rooms": {"all/kitchen": level(1, 2)}}, ALL)["rooms"][1]["also"][0]["days"]["stay"], level(1, 2)["stay"])

    def test_clocks_ghosts_and_outages_are_ignored(self):
        cfg = normalize({**FLAT, "persons": [person("p")]})
        history, start, end = live(cfg, 12, (2026, 12, 7))
        clean = learn(cfg, history, start, end, sweeps=10)
        for d in range(12):
            t = start + d * 86400
            history["light.office_0"] += [[t + 3 * 3600, "on"], [t + 3.5 * 3600, "off"]]            # timer in the middle of the night
            history["light.bed_0"] += [[t + 7 * 3600 + 600 * k, "unavailable"] for k in range(0, 60, 2)]
        history["input_boolean.home_ghosts"] = [[start, "off"], [end - 2 * 86400, "on"]]
        history["light.living_0"] += [[end - 86400 + 60 * k, "on" if k % 20 == 0 else "off"] for k in range(0, 1400, 10)]
        result = learn(cfg, history, start, end, sweeps=10)
        self.assertEqual((result["days"], result["skipped"]["ghost"]), (10, 2))
        tested = learn(cfg, {**history, "input_boolean.home_ghosts": []}, start, end, tests=[[end - 3 * 86400, end]])
        self.assertEqual(tested["skipped"]["ghost"], 3)
        self.assertIn("light.office_0", result["timed"])
        for key in ("wake", "sleep"):
            self.close(result["proposal"]["persons"]["p"][key][1], clean["proposal"]["persons"]["p"][key][1], 20)

    def test_night_lights_say_nothing_about_people(self):
        setup = {**FLAT, "rooms": [{**r, "lamps": [*r["lamps"], {"entity_id": "light.night", "chance": 0, "night": "on"}]} if r["id"] == "hall" else r for r in FLAT["rooms"]]}
        cfg = normalize({**setup, "persons": [person("p")]})
        history, start, end = live(cfg, 12, (2026, 12, 7))
        result = learn(cfg, history, start, end, sweeps=10)
        self.assertGreater(sum(on == "on" for _, on in history["light.night"]), 9)
        self.assertEqual(result["always_on"], ["light.night"])
        self.assertNotIn("light.night", result["proposal"]["lamps"])
        for key, value in (("wake", "07:00"), ("sleep", "23:00")):
            self.close(result["proposal"]["persons"]["p"][key][1], value, 30)
        # A new night light that has been an ordinary lamp so far still counts.
        new = normalize({**cfg, "rooms": [{**r, "lamps": [{**l, "night": "on"} for l in r["lamps"]]} if r["id"] == "living" else r for r in cfg["rooms"]]})
        self.assertEqual(learn(new, history, start, end, sweeps=5)["always_on"], ["light.night"])

    def test_holidays_and_useless_data(self):
        cfg = normalize({**FLAT, "persons": [person("p")]})
        history, start, end = live(cfg, 12, (2026, 12, 7))
        away = [start + 5 * 86400, start + 9 * 86400]
        for e in history:
            history[e] = [x for x in history[e] if not away[0] < x[0] < away[1]]
        history["person.p"] += [[away[0], "not_home"], [away[1], "home"]]
        history["light.hall_0"] += [[away[0] + 7000 * k, "on" if k % 2 else "off"] for k in range(40)]   # e.g. a cat sitter's timer
        for lamp in ("light.office_0", "light.living_0"):
            history[lamp].append([away[0] + 1, "off"])
        result = learn(cfg, history, start, end, sweeps=10)
        self.assertGreaterEqual(result["skipped"]["quiet"], 3)
        self.assertFalse(result["proposal"]["persons"]["p"]["out"])
        for broken, reason in (({}, "no_data"), ({"light.hall_0": [[start, "off"]]}, "too_few_days"), ({"light.gone": [[start, "on"]]}, "no_data")):
            with self.assertRaises(LookupError) as err:
                learn(cfg, broken, start, end)
            self.assertEqual(err.exception.args[0], reason)
        with self.assertRaises(LookupError):
            learn(normalize({**FLAT, "persons": []}), history, start, end)

    def test_merge_takes_only_chosen_parts_and_can_be_undone(self):
        cfg = normalize({**FLAT, "persons": [person("p")]})
        proposal = {"types": {"living": level(10, 99)}, "rooms": {"kitchen": level(20, 7), "gone": level(1, 1)}, "lamps": {"light.living_0": 33}, "forget": {"hall": 1, "gone": 5},
                    "persons": {"p": {"wake": ["04:00"] * 7, "out": True}, "gone": {}}, "settings": {"forget_minutes": 77}}
        some = merge(cfg, proposal, {"usage"})
        self.assertEqual(some["types"]["living"]["curve"], level(10, 99)["curve"])
        self.assertNotEqual(some["types"]["living"]["stay"], level(10, 99)["stay"])
        self.assertEqual((some["persons"], some["settings"]), (cfg["persons"], cfg["settings"]))
        every = merge(cfg, proposal, ALL)
        self.assertEqual(every["persons"][0]["wake"][0], "04:00")
        self.assertEqual({r["id"]: r["forget"] for r in every["rooms"]}["hall"], 1)
        self.assertEqual(every["settings"]["forget_minutes"], 77)
        self.assertEqual(merge(every, values_of(cfg), ALL), cfg)

    def test_simplified_curve_is_close(self):
        values = [50 + 40 * ((s % 17) / 17) for s in range(49)]
        points = simplified(values, 100, lambda a, b: abs(a - b) / 4)
        self.assertLessEqual(len(points), 12)
        self.assertEqual((points[0][0], points[-1][0]), (0, 24))


if __name__ == "__main__":
    unittest.main()
