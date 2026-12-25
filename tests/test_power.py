"""Noticing lamps that do not react (standard library only)."""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "home_ghosts", "app"))
from model import normalize  # noqa: E402
from power import PowerCheck, sensor_of, watts  # noqa: E402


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
            ha=self.ha, state={}, save_state=lambda: None, spawn=lambda x: None, no_reaction=self.told.append, flicker=SimpleNamespace(next={}),
            lamps=SimpleNamespace(owned=set(), call=lambda *a: self.sent.append(a)),
            config=normalize({"rooms": [{"id": "r", "type": "living", "lamps": [{"entity_id": "switch.a"}]}]}))
        self.check = PowerCheck(self.app)
        self.check.entries = {"switch.a": {"device_id": "d"}, "sensor.a_power": {"device_id": "d"}}
        self.now = 0.0

    def switch(self, on, after, seconds=600, delay=40):
        self.check.expect("switch.a", on, self.now)
        self.ha.states["switch.a"]["state"] = "on" if on else "off"
        for i in range(int(seconds)):
            self.now += 1
            if i == delay and after is not None:
                self.ha.states["sensor.a_power"]["state"] = str(after)
            self.check.check(self.now)

    def learned(self, delay=20):
        for _ in range(4):
            self.switch(True, 7.5, delay=delay, seconds=delay + 200)
            self.switch(False, 0, delay=delay, seconds=delay + 200)

    def test_working_lamp(self):
        self.learned()
        self.assertEqual((self.sent, self.told, self.check.failed, self.check.open), ([], [], {}, {}))
        self.assertEqual((self.check.usual["switch.a"], self.check.patience("switch.a", True)), (7.5, 63))

    def test_broken_lamp_is_reported_and_forgiven(self):
        self.learned()
        self.switch(True, None)
        self.assertEqual((self.sent, self.told), ([("switch.a", True)], []))           # may happen once
        self.switch(False, None)                    # nothing to be measured
        self.switch(True, None)
        self.assertEqual((self.told, self.check.failed), (["switch.a"], {"switch.a": True}))
        self.switch(False, None)
        self.switch(True, None)
        self.assertEqual(self.told, ["switch.a"])   # not again and again
        self.switch(False, None)
        self.switch(True, 7.5)
        self.assertEqual(self.check.failed, {})

    def test_slow_sensor(self):
        """Homematic: with small loads the new value comes after up to an hour."""
        for delay in (2500, 5, 2100, 900, 2900, 30, 1400, 2700, 5, 5, 5, 3000, 2000):
            self.switch(True, 2.8, delay=delay, seconds=delay + 1500)
            self.switch(False, None, seconds=600)               # not reported before the lamp is on again
            self.switch(True, None, seconds=900)
            self.switch(False, 0, delay=delay, seconds=delay + 1500)
        self.assertEqual((self.told, self.check.failed), ([], {}))

    def test_suddenly_slow(self):
        self.learned(delay=5)
        for _ in range(4):
            self.switch(True, 7.5, delay=2000, seconds=2500)
            self.switch(False, 0, delay=5)
        self.assertEqual((self.told, self.check.failed), ([], {}))
        self.assertGreater(self.check.patience("switch.a", True), 3600)

    def test_broken_from_the_start(self):
        for n in range(2):
            self.assertEqual(self.told, [])
            self.switch(True, None, seconds=2 * 3600 + 60)
            self.switch(False, None)
        self.assertEqual(self.told, ["switch.a"])

    def test_lamp_that_stays_on(self):
        self.learned()
        for _ in range(2):
            self.switch(True, 7.5)
            self.switch(False, None)
            self.ha.states["sensor.a_power"]["state"] = "0"
        self.assertEqual((self.sent, self.check.failed), ([("switch.a", False)] * 2, {"switch.a": False}))

    def test_other_load_on_the_same_sensor(self):
        self.ha.states["sensor.a_power"] = sensor(100)
        self.switch(True, 108)
        self.switch(False, 100.5)
        self.assertEqual((self.sent, self.told), ([], []))

    def test_says_nothing_without_a_clear_case(self):
        self.learned()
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

    def test_single_failure_of_a_lamp_known_well(self):
        for _ in range(2):
            self.learned(delay=5)
        self.assertEqual(self.check.patience("switch.a", True), 45)
        self.switch(True, None, seconds=80)
        self.assertEqual((self.sent, self.told), ([("switch.a", True)], []))
        self.switch(False, None)
        self.switch(True, None, seconds=95)
        self.assertEqual(self.told, ["switch.a"])

    def test_relay_without_a_lamp(self):
        """The relay itself needs a little; that is no lamp."""
        for _ in range(2):
            self.switch(True, 0.45, seconds=2 * 3600 + 60)
            self.switch(False, 0)
        self.assertEqual((self.told, self.check.usual), (["switch.a"], {}))
        self.app.config["settings"]["min_power"] = 0.4                 # but this may be a tiny one
        self.switch(True, 0.45)
        self.assertEqual((self.check.failed, self.check.usual), ({}, {"switch.a": 0.5}))

    def test_flickering_lamp_may_use_less(self):
        """The light of a television is dimmed all the time."""
        for _ in range(8):
            self.switch(True, 7.5, delay=5)
            self.switch(False, 0.0, delay=5)
        self.switch(True, 7.5, delay=5)
        self.app.lamps.owned.add("switch.a")
        self.app.flicker.next["switch.a"] = 0
        self.ha.states["sensor.a_power"] = sensor(0.4)
        for _ in range(100):
            self.now += 10
            self.check.check(self.now)
        self.assertEqual(self.told, [])

    def test_plug_is_pulled_while_the_lamp_is_on(self):
        self.learned(delay=5)
        self.app.lamps.owned.add("switch.a")
        self.switch(True, 7.5, delay=5)
        self.assertEqual(self.check.failed, {})
        self.ha.states["sensor.a_power"]["state"] = "0"
        for _ in range(60):
            self.now += 1
            self.check.check(self.now)
        self.assertEqual((self.told, self.check.failed), (["switch.a"], {"switch.a": True}))
        self.ha.states["sensor.a_power"]["state"] = "7.4"
        self.check.check(self.now + 1)
        self.assertEqual(self.check.failed, {})

    def test_several_sensors(self):
        self.ha.states["sensor.b_power"] = sensor(0)
        self.app.config["rooms"][0]["lamps"][0]["power"] = ["sensor.a_power", "sensor.b_power"]
        self.switch(True, 8)
        self.assertEqual(self.check.usual, {"switch.a": 8.0})
        self.assertEqual(self.check.value(["sensor.x", "sensor.b_power"]), 0)
        self.assertIsNone(self.check.value(["sensor.x"]))
        lamp = lambda power: normalize({"rooms": [{"id": "r", "lamps": [{"entity_id": "switch.a", "power": power}]}]})["rooms"][0]["lamps"][0]["power"]
        self.assertEqual([lamp(p) for p in (["sensor.a", "sensor.b", "sensor.a"], ["sensor.a"], [], ["light.a", 5], "none", "sensor.a", None)],
                         [["sensor.a", "sensor.b"], "sensor.a", None, None, "none", "sensor.a", None])

    def test_other_lamps_of_the_same_kind_tell_how_fast_sensors_are(self):
        self.app.config["rooms"][0]["lamps"].append({"entity_id": "switch.new", "power": None})
        self.check.entries.update({"switch.a": {"device_id": "d", "platform": "matter"}, "switch.new": {"platform": "matter"}})
        self.assertEqual(self.check.patience("switch.new", True), 3600)
        for _ in range(2):
            self.learned(delay=5)
        self.assertEqual(self.check.patience("switch.new", True), 45)

    def test_other_lamps_do_not_tell_that_this_one_is_broken(self):
        """Sensors of the same kind can be much slower with a small load. As long as this one is not known, it gets its time."""
        self.app.config["rooms"][0]["lamps"].append({"entity_id": "switch.other", "power": None})
        self.check.entries.update({"switch.a": {"device_id": "d", "platform": "matter"}, "switch.other": {"platform": "matter"}})
        for on in ("on", "off"):
            self.check.delays[f"switch.other {on}"] = [4] * 8
        self.check.usual["switch.a"] = 6.7
        for delay in (2000, 3000):
            for on, after in ((True, 6.7), (False, 0)):
                self.switch(on, None, seconds=900)                      # not reported before it is switched again
                self.check.open.clear()
                self.switch(on, after, delay=delay, seconds=delay + 60)
        self.assertEqual((self.told, self.check.failed), ([], {}))
        self.switch(True, None, seconds=8000)
        self.switch(False, None)
        self.switch(True, None, seconds=8000)
        self.assertEqual(self.told, ["switch.a"])                       # really broken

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

    def test_finds_the_sensor_by_name(self):
        states = {"switch.desk": {"state": "off"}, "sensor.desk_power": sensor(0), "sensor.desk_voltage": sensor(230, "V", "voltage"), "sensor.desktop_power": sensor(90),
                  "switch.tv": {"state": "off"}, "sensor.tv_power": sensor(0), "sensor.tv_box_power": sensor(0), "light.lamp": {"state": "off"}, "sensor.lamp_power": sensor(0)}
        self.assertEqual(sensor_of("switch.desk", states, {}), "sensor.desk_power")
        self.assertEqual(sensor_of("light.lamp", states, {"light.lamp": {"device_id": "x"}}), "sensor.lamp_power")
        self.assertEqual(sensor_of("switch.tv", states, {}), "sensor.tv_power")                         # the box is something else

    def test_other_devices_with_a_similar_name(self):
        for name, own in (("fridge_power", False), ("fridge", False), ("max_power", False), ("power_strip_power", False), ("power", True), ("power_2", True), ("active_power", True), ("leistung", True), ("aktuelle_leistung", True),
                          ("power_consumption", True), ("current_consumption", True), ("energy_power", True), ("stromverbrauch", True), ("puissance", True), ("potencia", True), ("potenza", True), ("vermogen", True), ("w", True)):
            for entries in ({}, {"light.kitchen": {"device_id": "x"}}):
                states = {"light.kitchen": {"state": "on"}, f"sensor.kitchen_{name}": sensor(80)}
                self.assertEqual(sensor_of("light.kitchen", states, entries), f"sensor.kitchen_{name}" if own else None, name)

    def test_units(self):
        self.assertEqual([watts(s) for s in (sensor(5), sensor(0.02, "kW"), sensor("unknown"), sensor(3, "kWh", "energy"), None, {"state": "1"}, sensor("nan"))],
                         [5, 20, None, None, None, None, None])


if __name__ == "__main__":
    unittest.main()
