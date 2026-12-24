"""The analysis of automations: what they do, what starts them, and the score. Needs nothing but Python."""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "home_ghosts" / "app"))
from analyze import RECOMMENDED, Home, analyse, by_hand  # noqa: E402

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc).timestamp()
LAMPS = ("light.sofa", "light.shelf", "light.desk", "switch.star")


def state(entity, value="on", **attributes):
    return entity, {"entity_id": entity, "state": value, "attributes": attributes}


STATES = dict([*(state(l, friendly_name=l.split(".")[1].title()) for l in LAMPS), state("light.garden"), state("cover.sofa"), state("lock.door"), state("switch.pump"),
               state("light.living", entity_id=["light.sofa", "light.shelf"]), state("group.all", entity_id=["light.living", "light.desk", "switch.star"]),
               state("light.zone", is_hue_group=True, lights=["Sofa", "Desk"]), state("scene.movie", entity_id=["light.living", "media_player.tv"]),
               state("binary_sensor.hall", device_class="motion"), state("binary_sensor.kitchen_smoke", device_class="smoke"),
               state("automation.a", last_triggered="2026-12-19T18:00:00+00:00")])
ENTITIES = [{"id": "uuid1", "entity_id": "light.desk", "device_id": "d1", "area_id": None, "labels": ["evening"]}, {"id": "uuid2", "entity_id": "light.sofa", "area_id": "living"}]
DEVICES, AREAS = [{"id": "d1", "area_id": "office"}], [{"area_id": "living", "name": "Living room", "floor_id": "ground"}, {"area_id": "office", "name": "Office", "floor_id": "ground"}]
SCRIPTS = {"script.bye": {"sequence": [{"action": "script.dark"}]}, "script.dark": {"sequence": [{"action": "light.turn_off", "target": {"entity_id": "group.all"}}, {"action": "script.bye"}]}}
TIMER, BUTTON = {"trigger": "time", "at": "22:00"}, {"trigger": "event", "event_type": "zha_event"}
OFF = {"action": "light.turn_off", "target": {"entity_id": "light.sofa"}}


class AnalyzeTest(unittest.TestCase):
    def look(self, trigger, *actions, observed=None, covers=(), states=None, **more):
        home = Home({**STATES, **(states or {})}, ENTITIES, DEVICES, AREAS, SCRIPTS)
        config = {"triggers": trigger, "actions": list(actions), **more}
        return analyse(home, {"automation.a": config}, LAMPS, covers, {"input_boolean.home_ghosts"}, observed and {"automation.a": observed}, NOW)["automation.a"]

    def hits(self, action, **kw):
        found = self.look(TIMER, action, **kw)
        return found["entities"], next((r["code"] for r in found["reasons"]), None)

    def test_finds_the_lamps(self):
        both = ["light.shelf", "light.sofa"]
        for action, expected in (
                (OFF, (["light.sofa"], "off")),
                ({"service": "light.turn_on", "entity_id": "light.living"}, (both, "on")),
                ({"action": "homeassistant.toggle", "target": {"entity_id": ["switch.star", "switch.pump"]}}, (["switch.star"], "toggle")),
                ({"action": "light.turn_off", "target": {"entity_id": "all"}}, (["light.desk", "light.shelf", "light.sofa"], "off")),
                ({"action": "light.turn_off", "target": {"area_id": "living"}}, (["light.sofa"], "off")),
                ({"action": "light.turn_off", "target": {"floor_id": "ground"}}, (["light.desk", "light.sofa"], "off")),
                ({"action": "light.turn_off", "target": {"label_id": "evening"}}, (["light.desk"], "off")),
                ({"action": "light.turn_off", "target": {"device_id": "d1"}}, (["light.desk"], "off")),
                ({"action": "light.turn_off", "target": {"entity_id": "light.zone"}}, (["light.desk", "light.sofa"], "off")),
                ({"type": "turn_off", "domain": "light", "device_id": "d1", "entity_id": "uuid1"}, (["light.desk"], "off")),
                ({"scene": "scene.movie"}, (both, "scene")), ({"action": "scene.turn_on", "target": {"entity_id": "scene.movie"}}, (both, "scene")),
                ({"action": "scene.apply", "data": {"entities": {"light.desk": "on"}}}, (["light.desk"], "scene")),
                ({"action": "script.bye"}, (sorted(LAMPS)[:3], "off")), ({"action": "script.turn_on", "target": {"entity_id": "script.dark"}}, (sorted(LAMPS)[:3], "off")),
                ({"choose": [{"conditions": [], "sequence": [OFF]}], "default": []}, (["light.sofa"], "off")),
                ({"if": [], "then": [{"repeat": {"count": 2, "sequence": [{"parallel": [OFF]}]}}]}, (["light.sofa"], "off")),
                ({"action": "light.turn_off", "target": {"entity_id": "{{ expand('light.living') | map(attribute='entity_id') | list }}"}}, (both, "off_maybe")),
                ({"action": "light.turn_{{ 'on' if x else 'off' }}", "target": {"entity_id": "light.desk"}}, (["light.desk"], "toggle_maybe")),
                ({"repeat": {"for_each": ["light.desk"], "sequence": [{"action": "light.turn_off", "target": {"entity_id": "{{ repeat.item }}"}}]}}, (["light.desk"], "off_maybe")),
                ({**OFF, "enabled": False}, ([], None)), ({"action": "light.turn_off", "target": {"entity_id": "light.garden"}}, ([], None)),
                ({"action": "switch.turn_off", "target": {"entity_id": "light.sofa"}}, ([], None)), ({"condition": "device", "domain": "light", "type": "is_on", "entity_id": "uuid1"}, ([], None)),
                ({"action": "notify.phone", "data": {"message": "{{ states('light.sofa') }}"}}, ([], None)), ({"delay": 5}, ([], None))):
            self.assertEqual(self.hits(action), expected, action)

    def test_starts_without_anybody(self):
        score = lambda *t, **kw: self.look(list(t), OFF, **kw)["score"]
        motion = {"trigger": "state", "entity_id": "binary_sensor.hall", "to": "on"}
        for t in (TIMER, {"platform": "sun", "event": "sunset"}, {"trigger": "time_pattern", "minutes": "/5"}, {"trigger": "template", "value_template": "{{ now().hour == 5 }}"},
                  {"trigger": "state", "entity_id": "light.sofa", "to": "on"}, {"trigger": "state", "entity_id": "input_datetime.alarm"}):
            self.assertGreaterEqual(score(t), 95, t)
        for t in (BUTTON, {"platform": "event", "event_type": "homematic.keypress"}, {"trigger": "device", "type": "remote_button_short_press", "subtype": "turn_on"}, {"trigger": "tag", "tag_id": "x"}):
            self.assertLess(score(t), 30, t)
        self.assertTrue(30 < score(motion) < RECOMMENDED)
        self.assertGreaterEqual(score(BUTTON, TIMER), 95)                                 # one that starts by itself is enough
        self.assertEqual(score(TIMER) - score(TIMER, conditions=[{"condition": "state", "entity_id": "person.a", "state": "home"}]), 30 + 0)
        self.assertLessEqual(score({"trigger": "state", "entity_id": "binary_sensor.kitchen_smoke", "to": "on"}), 10)
        self.assertLess(self.look(TIMER, {**OFF, "action": "light.turn_on"})["score"], score(TIMER))

    def test_what_looks_like_a_hand(self):
        for source in ("event 'zha_event'", "state of event.hall_button", "state of binary_sensor.hall_button_2", "state of input_button.night", "state of binary_sensor.pushbutton", "state of sensor.dial_click", "tag kitchen", "state of button.signal",
                       "state of sensor.remote_action", "device long press of button 1", "device double_clicked", "state of binary_sensor.keypress"):
            self.assertTrue(by_hand(source), source)
        for source in (None, "", "time", "sun", "state of binary_sensor.motion", "numeric state of sensor.air_pressure", "state of sensor.air_pressure", "state of switch.espresso_machine", "state of binary_sensor.compressor",
                       "state of sensor.remote_temperature", "state of sensor.button_battery", "numeric state of sensor.remote_x", "state of sensor.montag changed", "state of media_player.express"):
            self.assertFalse(by_hand(source), source)
        score = lambda kind: self.look({"trigger": "device", "type": kind}, OFF)["score"]
        for kind in ("pressure", "remote_temperature", "keyframe"):
            self.assertEqual(score(kind), score("other"), kind)
        for kind in ("remote_button_short_press", "clicked", "pressed", "key", "switch"):
            self.assertLess(score(kind), score("other"), kind)

    def test_what_else_it_does_and_when_it_ran(self):
        plain = self.look(TIMER, OFF)
        door = self.look(TIMER, OFF, {"action": "lock.lock", "target": {"entity_id": "lock.door"}})
        self.assertLess(door["score"], RECOMMENDED)
        self.assertIn("also_security", [r["code"] for r in door["reasons"]])
        old = self.look(TIMER, OFF, states=dict([state("automation.a", last_triggered="2024-01-01T00:00:00+00:00")]))
        never = self.look(TIMER, OFF, states=dict([state("automation.a")]))
        self.assertTrue(never["score"] == old["score"] < plain["score"])

    def test_seen_and_locked(self):
        self.assertGreaterEqual(self.look({"trigger": "mqtt", "topic": "x"}, {"action": "mqtt.publish"}, observed="off")["score"], 95)
        self.assertLessEqual(self.look(TIMER, OFF, observed="hand")["score"], 20)
        for action in ("input_boolean.turn_on", "homeassistant.turn_off"):
            found = self.look({"trigger": "zone", "entity_id": "person.a", "event": "leave"}, OFF, {"action": action, "target": {"entity_id": "input_boolean.home_ghosts"}})
            self.assertEqual((found["score"], found["locked"]), (0, True))

    def test_shutters_and_nonsense(self):
        close = {"action": "cover.close_cover", "target": {"entity_id": "cover.sofa"}}
        self.assertEqual(self.look(TIMER, close)["score"], 0)
        self.assertEqual(self.look(TIMER, close, covers=["cover.sofa"])["reasons"][0]["code"], "cover")
        home = Home(STATES)
        for config in (None, {}, {"actions": None}, {"actions": "x", "triggers": "y"}, {"actions": [None, 5, {"action": 7}, {"action": "light.turn_off"}, {"action": "light.turn_off", "target": "{{ x }}"}], "triggers": [{}, None]},
                       {"actions": [{"action": "light.turn_off", "target": {"entity_id": None}, "data": "{{ x }}"}]}, {"actions": [{"action": "scene.apply", "data": "{{ x }}"}]}, "x", [5]):
            self.assertEqual(analyse(home, {"automation.a": config}, LAMPS)["automation.a"]["score"], 0, config)

    def test_one_that_cannot_be_read_does_not_spoil_the_others(self):
        broken = {"triggers": TIMER, "actions": [{"action": "light.turn_off", "target": {"entity_id": "light.sofa"}, "extra": {"scene": 1}}]}
        real = Home.targets

        def targets(home, action, mentioned):
            if "extra" in action:
                raise RuntimeError("unforeseen")
            return real(home, action, mentioned)
        with mock.patch.object(Home, "targets", targets), self.assertLogs("analyze", "WARNING"):
            found = analyse(Home(STATES), {"automation.a": broken, "automation.b": {"triggers": TIMER, "actions": [OFF]}}, LAMPS)
        self.assertEqual(found["automation.a"], {"score": 0, "reasons": [], "entities": [], "locked": False})
        self.assertGreaterEqual(found["automation.b"]["score"], RECOMMENDED)


if __name__ == "__main__":
    unittest.main()
