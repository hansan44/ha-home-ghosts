"""Noticing lamps that do not react (standard library only)."""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "home_ghosts", "app"))
from model import normalize  # noqa: E402
from power import WAIT, PowerCheck, sensor_of, watts  # noqa: E402


def sensor(value, unit="W", kind="power"):
    return {"state": str(value), "attributes": {"device_class": kind, "unit_of_measurement": unit}}


class HA:
    def __init__(self, **states):
        self.states = {k.replace("__", "."): v for k, v in states.items()}

    def on(self, entity):
        return {"on": True, "off": False}.get(self.states.get(entity, {}).get("state"))


class PowerTest(unittest.TestCase):
    def setUp(self):
        self.ha = HA(switch__a={"state": "off"}, sensor__a_power=sensor(0))
        self.sent, self.told = [], []
        self.app = SimpleNamespace(
            ha=self.ha, state={}, save_state=lambda: None, spawn=lambda x: None, no_reaction=self.told.append,
            lamps=SimpleNamespace(call=lambda *a: self.sent.append(a)),
            config=normalize({"rooms": [{"id": "r", "type": "living", "lamps": [{"entity_id": "switch.a"}]}]}))
        self.check = PowerCheck(self.app)
        self.check.entries = {"switch.a": {"device_id": "d"}, "sensor.a_power": {"device_id": "d"}}
        self.now = 0.0

    def switch(self, on, after, seconds=2 * WAIT + 5):
        self.check.expect("switch.a", on, self.now)
        self.ha.states["switch.a"]["state"] = "on" if on else "off"
        for i in range(int(seconds)):
            self.now += 1
            if i == 40 and after is not None:
                self.ha.states["sensor.a_power"]["state"] = str(after)
            self.check.check(self.now)

    def test_working_lamp(self):
        for _ in range(3):
            self.switch(True, 7.5)
            self.switch(False, 0.4)
        self.assertEqual((self.sent, self.told, self.check.failed, self.check.open), ([], [], {}, {}))
        self.assertEqual(self.check.usual["switch.a"], 7.1)

    def test_broken_lamp_is_reported_and_forgiven(self):
        self.switch(True, 7.5)
        self.switch(False, 0)
        self.switch(True, None)
        self.assertEqual((self.sent, self.told, self.check.failed), ([("switch.a", True)], ["switch.a"], {"switch.a": True}))
        self.switch(False, None)                    # nothing to be measured
        self.switch(True, None)
        self.assertEqual(self.told, ["switch.a"])   # not again and again
        self.switch(False, None)
        self.switch(True, 7.5)
        self.assertEqual(self.check.failed, {})

    def test_never_seen_consumption_needs_several_failures(self):
        for n in range(3):
            self.assertEqual(self.told, [])
            self.switch(True, None)
            self.switch(False, None)
        self.assertEqual(self.told, ["switch.a"])

    def test_lamp_that_stays_on(self):
        self.switch(True, 60)
        self.switch(False, None)
        self.assertEqual((self.sent, self.check.failed), ([("switch.a", False)], {"switch.a": False}))

    def test_other_load_on_the_same_sensor(self):
        self.ha.states["sensor.a_power"] = sensor(100)
        self.switch(True, 108)
        self.switch(False, 100.5)
        self.assertEqual((self.sent, self.told), ([], []))

    def test_says_nothing_without_a_clear_case(self):
        self.switch(True, None, seconds=30)
        self.ha.states["switch.a"]["state"] = "off"             # somebody else switches it off
        for _ in range(300):
            self.now += 1
            self.check.check(self.now)
        self.assertEqual((self.sent, self.check.misses), ([], {}))
        self.ha.states["sensor.a_power"]["state"] = "unavailable"
        self.switch(True, None)
        self.assertEqual((self.sent, self.check.misses), ([], {}))
        self.ha.states["sensor.a_power"]["state"] = "0"
        self.check.expect("switch.a", True, self.now)           # is on already
        self.assertEqual(self.check.open, {})

    def test_can_be_switched_off(self):
        self.app.config["rooms"][0]["lamps"][0]["power"] = "none"
        self.switch(True, None)
        self.app.config["rooms"][0]["lamps"][0]["power"] = None
        self.app.config["settings"]["check_power"] = False
        self.ha.states["switch.a"]["state"] = "off"
        self.switch(True, None)
        self.assertEqual((self.sent, self.told, self.check.misses), ([], [], {}))

    def test_finds_the_sensor(self):
        entries = {e: {"device_id": d, "entity_category": c} for e, d, c in (
            ("switch.relay_1", "r", None), ("switch.relay_2", "r", None), ("switch.relay_child_lock", "r", "config"), ("sensor.relay_1_power", "r", None), ("sensor.relay_2_power", "r", None),
            ("sensor.relay_1_energy", "r", None), ("light.desk", "r", None), ("light.plug", "p", None), ("sensor.whatever", "p", None), ("light.hue", None, None), ("sensor.solar", None, None))}
        states = {e: sensor(1) if e.startswith("sensor.") else {"state": "off"} for e in entries}
        states["sensor.relay_1_energy"] = sensor(1, "kWh", "energy")
        found = {e: sensor_of(e, states, entries) for e in entries if not e.startswith("sensor.")}
        self.assertEqual(found, {"switch.relay_1": "sensor.relay_1_power", "switch.relay_2": "sensor.relay_2_power", "switch.relay_child_lock": None,
                                 "light.desk": None, "light.plug": "sensor.whatever", "light.hue": None})

    def test_units(self):
        self.assertEqual([watts(s) for s in (sensor(5), sensor(0.02, "kW"), sensor("unknown"), sensor(3, "kWh", "energy"), None, {"state": "1"}, sensor("nan"))],
                         [5, 20, None, None, None, None, None])


if __name__ == "__main__":
    unittest.main()
