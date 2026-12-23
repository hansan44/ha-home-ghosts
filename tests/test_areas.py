"""Assigning entities to areas (standard library only)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "home_ghosts/app"))
from areas import finder

AREAS = [{"area_id": "bath", "name": "Bad"}, {"area_id": "bath_up", "name": "Bad oben"}, {"area_id": "kitchen", "name": "Küche", "aliases": ["Kochecke"]}, {"area_id": "x", "name": "OG"}]


class AreaTest(unittest.TestCase):
    def find(self, entity, name="", members=None, entities=None, devices=None):
        states = {entity: {"attributes": {"friendly_name": name, **({"entity_id": members} if members is not None else {})}}}
        return finder(states, entities or {}, devices or {}, AREAS)(entity)

    def test_assigned(self):
        self.assertEqual(self.find("light.a", "Bad", entities={"light.a": {"area_id": "kitchen"}}), "kitchen")
        self.assertEqual(self.find("light.a", entities={"light.a": {"area_id": None, "device_id": "d"}}, devices={"d": {"area_id": "bath"}}), "bath")
        self.assertIsNone(self.find("light.a", entities={"light.a": {"area_id": "deleted", "device_id": None}}))

    def test_group(self):
        both = {"light.a": {"area_id": "kitchen"}, "light.b": {"area_id": "kitchen"}, "light.c": {"area_id": "bath"}}
        self.assertEqual(self.find("light.g", members=["light.a", "light.b"], entities=both), "kitchen")
        self.assertIsNone(self.find("light.g", members=["light.a", "light.c"], entities=both))
        self.assertIsNone(self.find("light.g", members=["light.g"]))
        self.assertIsNone(self.find("light.g", members=[]))

    def test_name(self):
        self.assertEqual(self.find("light.a", "Deckenlicht Küche"), "kitchen")
        self.assertEqual(self.find("light.a", "Kochecke-Spot"), "kitchen")
        self.assertEqual(self.find("light.a", "Bad oben Spiegel"), "bath_up")
        self.assertEqual(self.find("light.a", "Bad Spiegel"), "bath")
        self.assertIsNone(self.find("light.a", "Badlampe"))
        self.assertIsNone(self.find("light.a", "OG Lampe"))          # too short to be sure
        self.assertIsNone(self.find("light.a"))
        self.assertIsNone(self.find("switch.a", "Küche do not disturb"))


if __name__ == "__main__":
    unittest.main()
