"""Conditions the main switch follows (needs aiohttp, like the app)."""
import os
import sys
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "home_ghosts", "app"))
from follow import SETTLE, Follow, combine, holds  # noqa: E402
from model import normalize  # noqa: E402

T = 1_800_000_000


def c(entity, value="on", op="is", minutes=0):
    return {"entity": entity, "op": op, "value": value, "minutes": minutes}


def group(kind, *items):
    return {"type": kind, "items": list(items)}


class Switch:
    name = "Home Ghosts"

    def __init__(self):
        self.on, self.helper, self.calls = False, "input_boolean.home_ghosts", []

    async def switch(self, on):
        self.on = on
        self.calls.append(on)


class FollowTest(unittest.TestCase):
    def app(self, rule, on=True, **states):
        def spawn(coro):
            try:
                coro.send(None)
            except StopIteration:
                pass
        main = Switch()
        app = SimpleNamespace(config=normalize({"follow": {"on": on, "rule": rule}}), main=main, switches=[main], state={}, save_state=lambda: None, spawn=spawn,
                              ha=SimpleNamespace(connected=True, states={}, CommandError=RuntimeError))
        self.set(app, 0, **states)
        app.follow = Follow(app)
        return app

    @staticmethod
    def set(app, at, **states):
        for name, value in states.items():
            app.ha.states[name.replace("__", ".")] = {"state": value, "last_changed": datetime.fromtimestamp(T + at, timezone.utc).isoformat()}

    def test_logic(self):
        for kind, results, expected in (("and", (True, True), True), ("and", (True, None), None), ("and", (False, None), False), ("or", (False, True), True), ("or", (True, None), True), ("or", (False, None), None),
                                        ("not", (False, False), True), ("not", (False, True), False), ("not", (None, True), False), ("not", (False, None), None), ("and", (), None)):
            self.assertIs(combine(kind, list(results)), expected, (kind, results))
        state = lambda v: {"state": v}
        for cond, value, expected in ((c("a.b", "home"), "home", True), (c("a.b", "home", "not"), "Work", True), (c("a.b", "5", "above"), "5.1", True), (c("a.b", "5", "below"), "5.1", False),
                                      (c("a.b", "5", "above"), "x", None), (c("a.b", "home", "not"), "unavailable", None), (c("a.b", "unavailable"), "unavailable", True)):
            self.assertIs(holds(cond, state(value)), expected, (cond, value))
        self.assertIsNone(holds(c("a.b"), None))

    def test_switches_only_when_the_result_changes(self):
        app = self.app(group("and", c("person.a", "home", "not"), group("or", c("input_boolean.trip"), c("sensor.lux", "10", "below")), group("or")), person__a="home", input_boolean__trip="off", sensor__lux="50")
        app.follow.check(T)
        self.assertEqual((app.follow.result, app.main.calls, app.state["followed"]), (False, [], False))
        self.set(app, 1, person__a="not_home")
        app.follow.check(T + 1)
        self.assertEqual(app.main.calls, [])
        self.assertEqual(app.follow.parts["0"], True)
        self.assertEqual(app.follow.parts["1.0"], False)
        self.set(app, 2, sensor__lux="5")
        app.follow.check(T + 2)
        self.assertEqual(app.main.calls, [True])
        app.main.on = False                                  # by hand
        app.follow.check(T + 3)
        self.assertEqual(app.main.calls, [True])
        self.set(app, 4, person__a="unavailable")            # not certain: nothing happens
        app.follow.check(T + 4)
        self.assertEqual((app.follow.result, app.main.calls), (None, [True]))
        self.set(app, 5, person__a="home")
        app.main.on = True
        app.follow.check(T + 5)
        self.assertEqual(app.main.calls, [True, False])

    def test_minutes_and_restart(self):
        app = self.app(group("and", c("person.a", "home", "not", minutes=10)), person__a="not_home")
        app.follow.check(T + 599)
        self.assertEqual(app.main.calls, [])
        self.set(app, 599, person__a="Work")                 # still not at home
        app.follow.check(T + 600)
        self.assertEqual(app.main.calls, [True])

    def test_switched_off_edited_and_own_switch(self):
        app = self.app(group("and", c("input_boolean.x")), on=False, input_boolean__x="on", input_boolean__home_ghosts="on")
        app.follow.check(T)
        self.assertEqual((app.follow.result, app.main.calls), (True, []))
        app.config = normalize({"follow": {"on": True, "rule": group("not", c("input_boolean.y"))}})
        self.set(app, 1, input_boolean__y="off")
        app.follow.check(T + 1)
        app.follow.check(T + SETTLE)
        self.assertEqual(app.main.calls, [])                 # may still be typing
        app.follow.check(T + 1 + SETTLE)
        self.assertEqual(app.main.calls, [True])
        app = self.app(group("and", c("input_boolean.home_ghosts")), input_boolean__home_ghosts="on")
        app.follow.check(T)
        self.assertIsNone(app.follow.result)

    def test_setup(self):
        deep = c("a.b")
        for _ in range(6):
            deep = group("or", deep)
        rule = normalize({"follow": {"on": 1, "rule": group("xor", c("bad"), c("sensor.x", " 3,5 ", "above", 1e9), c("sensor.x", "abc", "below"), {"entity": "a.b", "value": None}, 7, deep)}})["follow"]
        self.assertEqual((rule["on"], rule["rule"]["type"]), (False, "and"))
        self.assertEqual(rule["rule"]["items"][:3], [c("sensor.x", "3.5", "above", 10080), c("sensor.x", "0", "below"), c("a.b")])
        self.assertEqual(rule["rule"]["items"][3], group("or", group("or", group("or"))))
        self.assertEqual(normalize({"follow": rule})["follow"], rule)


if __name__ == "__main__":
    unittest.main()
