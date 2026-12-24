"""Assigning entities to areas (standard library only)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "home_ghosts/app"))
from areas import finder, lamp_likeness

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
        self.assertEqual(self.find("switch.a", "Küche Decke"), "kitchen")

    def test_switches(self):
        def score(name, platform="shelly", **attributes):
            return lamp_likeness("switch.x", {"attributes": {"friendly_name": name, **attributes}}, {"platform": platform})
        for name in ("Deckenlicht Küche", "Esstischlampe", "Hall light", "Leuchte 2", "Stehlampe Steckdose"):
            self.assertEqual(score(name), 2, name)
        for name in ("Küchenzeile", "Wohnzimmer", "Decke", "Shelly Kinderzimmer Channel 1", "Vitrine", "Dach"):
            self.assertEqual(score(name), 1, name)
        for name in ("Waschmaschine", "Steckdose Büro", "Echo Do not disturb switch", "Adaptive Lighting: Küche", "Lichtautomatik", "TV", "Kühlschrank", "Haustür Schloss", "Rollladen links", "Router WLAN"):
            self.assertEqual(score(name), 0, name)
        for name in ("Lumière salon", "Luz del pasillo", "Lámpara de pie", "Luce cucina", "Verlichting gang", "Éclairage terrasse"):
            self.assertEqual(score(name), 2, name)
        for name in ("Prise bureau", "Enchufe cocina", "Lavatrice", "Vaatwasser", "Volet chambre", "Persiana salón", "Stopcontact", "Modalità notte", "Caméra entrée"):
            self.assertEqual(score(name), 0, name)
        self.assertEqual(score("Ecke", device_class="outlet"), 0)
        self.assertEqual(score("Ecke", platform="fritz"), 0)
        self.assertEqual(lamp_likeness("switch.x", {}, {}, {"entry_type": "service"}), 0)
        self.assertEqual(lamp_likeness("light.x", {}, {}), 2)


if __name__ == "__main__":
    unittest.main()
