"""Server against a fake Home Assistant (needs aiohttp)."""
import json
import asyncio
import os
import socket
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "home_ghosts", "app")]
import main as app_module  # noqa: E402
from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from fake_ha import FakeHA  # noqa: E402
from model import normalize  # noqa: E402
from test_learn import live  # noqa: E402

PORT = int(os.environ.get("TEST_PORT", 18123))
ROOMS = {"rooms": [{"id": "a", "type": "living", "mean": 5, "sd": 1, "windowless": True, "lamps": [{"entity_id": "light.stehlampe", "chance": 100}]},
                   {"id": "b", "type": "kitchen", "mean": 5, "sd": 1, "windowless": True, "lamps": [{"entity_id": "light.kueche", "chance": 100}]}],
         "links": [{"a": "a", "b": "b"}],
         "persons": [{"id": "p", "wake": "00:00", "sleep": "23:59", "wake_weekend": "00:00", "sleep_weekend": "23:59", "jitter": 0}]}


async def until(check, timeout=8):
    end = time.time() + timeout
    while not check():
        if time.time() > end:
            raise AssertionError("timeout")
        await asyncio.sleep(0.05)


class AppTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.ha = FakeHA()
        self.runner = await self.ha.start(PORT)
        self.tasks = []
        self.patches = [mock.patch.object(app_module, "RETRY_DELAYS", (0.5, 0.5, 0.5)),
                        mock.patch("engine.Engine._awake", lambda s, p, now: now + 9e6)]
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)
        await self.launch()

    async def launch(self):
        self.app = app_module.App(self.dir.name, f"http://127.0.0.1:{PORT}/api/websocket", "x", dev=True)
        self.tasks = [asyncio.create_task(self.app.ha.run()), asyncio.create_task(self.app.loop())]
        self.http = TestClient(TestServer(self.app.web_app()))
        await self.http.start_server()

    async def stop(self):
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.http.close()

    async def asyncTearDown(self):
        await self.stop()
        await self.runner.cleanup()

    def lamp(self, name):
        return self.ha.states[name]["state"]

    async def configure(self):
        await until(lambda: self.app.helper)
        r = await self.http.put("/api/config", json={"rev": self.app.rev, "config": ROOMS})
        self.assertEqual(r.status, 200)

    async def light_on(self):
        with mock.patch("random.Random.uniform", lambda s, a, b: a):
            await self.ha.set("input_boolean.home_ghosts", "on")
            await until(lambda: "on" in (self.lamp("light.stehlampe"), self.lamp("light.kueche")))

    async def test_helper_switches_simulation_and_cleans_up(self):
        await self.configure()
        self.assertEqual(self.ha.helpers[0]["name"], "Anwesenheitssimulation")
        await self.ha.set("light.vitrine", "on")            # not part of the setup
        await self.light_on()
        r = await self.http.post("/api/switch", json={"on": False})
        self.assertEqual(r.status, 200)
        await until(lambda: not self.app.lamps.owned)
        self.assertEqual({self.lamp("light.stehlampe"), self.lamp("light.kueche")}, {"off"})
        self.assertEqual(self.lamp("light.vitrine"), "on")
        self.assertEqual(self.ha.states["input_boolean.home_ghosts"]["state"], "off")

    async def test_zones(self):
        await self.configure()
        config = json.loads(json.dumps(self.app.config))
        config["zones"] = [{"id": "z1", "name": "Unten"}, {"id": "z2", "name": "Music", "follow": {"on": False, "rule": {"type": "and", "items": [{"entity": "input_boolean.trip"}]}}}]
        config["rooms"] = [{**config["rooms"][0], "zones": ["z1"]}, {**config["rooms"][1], "zones": ["z2"]}]
        config["persons"] = [{**config["persons"][0], "id": z, "zone": z} for z in ("z1", "z2")]
        put = lambda: self.http.put("/api/config", json={"rev": self.app.rev, "config": config})
        await self.ha.set("input_boolean.trip", "off")
        self.assertEqual((await put()).status, 200)
        await until(lambda: all(s.helper for s in self.app.zones.switches.values()))
        self.assertEqual([h["entity_id"] for h in self.ha.helpers], ["input_boolean.home_ghosts", "input_boolean.home_ghosts_unten", "input_boolean.home_ghosts_music_2"])
        self.assertEqual(self.ha.helpers[1]["name"], "Anwesenheitssimulation Unten")
        await until(lambda: self.ha.states["input_boolean.home_ghosts_unten"]["state"] == "on")          # everything goes on as before
        r = await self.http.post("/api/switch", json={"on": False, "part": "zone:z2"})
        self.assertEqual(r.status, 200)
        self.assertEqual((await self.http.post("/api/switch", json={"on": False, "part": "zone:z3"})).status, 400)
        self.ha.calls.clear()
        with mock.patch("random.Random.uniform", lambda s, a, b: a):
            await self.ha.set("input_boolean.home_ghosts", "on")
            await until(lambda: self.lamp("light.stehlampe") == "on")
            await asyncio.sleep(2)
            self.assertFalse([c for c in self.ha.calls if c[0] == "light.kueche"])                       # the other apartment
            config["zones"][1]["follow"]["on"] = True
            self.assertEqual((await put()).status, 200)
            await self.ha.set("input_boolean.trip", "on")
            await until(lambda: self.lamp("light.kueche") == "on", 12)
        self.assertEqual(set(self.app.engine.people), {"z1", "z2"})
        await self.ha.set("input_boolean.home_ghosts_unten", "off")
        await until(lambda: self.lamp("light.stehlampe") == "off")
        self.assertEqual(self.lamp("light.kueche"), "on")
        await until(lambda: self.ha.states.get("sensor.home_ghosts_status", {}).get("attributes", {}).get("zones") == {"Unten": "off", "Music": "running"})
        config["zones"] = config["zones"][1:]
        self.assertEqual((await put()).status, 200)
        await until(lambda: [h["entity_id"] for h in self.ha.helpers] == ["input_boolean.home_ghosts", "input_boolean.home_ghosts_music_2"])
        self.assertEqual({r["zones"][0] for r in self.app.config["rooms"]}, {"z2"})

    async def test_lamp_that_is_not_set_up(self):
        await self.configure()
        r = await self.http.post("/api/lamp_switch", json={"lamp": "light.stehlampe"})
        entity = (await r.json())["entity"]
        self.assertEqual((entity, self.ha.helpers[-1]["name"]), ("input_boolean.home_ghosts_stehlampe", "Stehlampe steht bereit"))
        self.assertEqual((await self.http.post("/api/lamp_switch", json={"lamp": "light.other"})).status, 400)
        config = json.loads(json.dumps(self.app.config))
        config["rooms"][0]["lamps"][0]["enabled"] = entity
        put = lambda: self.http.put("/api/config", json={"rev": self.app.rev, "config": config})
        self.assertEqual((await put()).status, 200)
        await until(lambda: self.ha.states[entity]["state"] == "on" and not self.app.ready.out())
        with mock.patch("random.Random.uniform", lambda s, a, b: a), mock.patch("engine.Engine._choose", lambda s, p, now: "a"):
            await self.ha.set("input_boolean.home_ghosts", "on")
            await until(lambda: self.lamp("light.stehlampe") == "on")
        await self.ha.set(entity, "off")
        await until(lambda: self.lamp("light.stehlampe") == "off")
        self.assertEqual(self.app.live()["out"], {"light.stehlampe": "not_set_up"})
        self.assertFalse(self.app.engine._usable("a"))
        await self.ha.set(entity, "unavailable")                # says nothing new
        await asyncio.sleep(0.2)
        self.assertEqual(self.app.live()["out"], {"light.stehlampe": "not_set_up"})
        config["rooms"][0]["lamps"][0]["enabled"] = None
        config["settings"]["lamp_label"] = "vacation"
        self.assertEqual((await put()).status, 200)
        await until(lambda: all(h["entity_id"] != entity for h in self.ha.helpers))       # nobody needs it any more
        await until(lambda: set(self.app.ready.out().values()) == {"no_label"})
        self.ha.labels["light.kueche"] = ["vacation"]
        await self.ha.event("entity_registry_updated", action="update")
        await until(lambda: self.app.ready.out() == {"light.stehlampe": "no_label"})

    async def test_lamps_with_the_same_name_get_switches_of_their_own(self):
        await self.configure()
        self.ha.states["light.kueche"]["attributes"]["friendly_name"] = "Stehlampe"
        await self.ha.set("light.kueche", "off")
        await until(lambda: self.app.name_of("light.kueche") == "Stehlampe")

        async def create(lamp):
            return (await (await self.http.post("/api/lamp_switch", json={"lamp": lamp})).json())["entity"]
        first = await create("light.stehlampe")
        self.assertEqual([await create("light.kueche"), await create("light.stehlampe"), await create("light.kueche")], [f"{first}_2", first, f"{first}_2"])
        config = json.loads(json.dumps(self.app.config))
        config["rooms"][0]["lamps"][0]["enabled"] = first
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        with mock.patch("ready.GRACE", 0, create=True):
            self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
            await until(lambda: [h["entity_id"] for h in self.ha.helpers] == ["input_boolean.home_ghosts", first])      # nobody needs the other one
        await self.stop()
        await self.launch()
        await until(lambda: self.app.ha.connected)
        self.assertEqual([await create("light.stehlampe"), await create("light.kueche")], [first, f"{first}_2"])

    async def test_another_change_while_a_switch_is_created(self):
        await self.configure()
        config = json.loads(json.dumps(self.app.config))
        put = lambda: self.http.put("/api/config", json={"rev": self.app.rev, "config": config})
        entity = (await (await self.http.post("/api/lamp_switch", json={"lamp": "light.stehlampe"})).json())["entity"]
        self.assertEqual((await put()).status, 200)                  # does not know about it yet
        await asyncio.sleep(0.3)
        self.assertIn(entity, self.ha.states)
        config["rooms"][0]["lamps"][0]["enabled"] = entity
        self.assertEqual((await put()).status, 200)
        config["rooms"][0]["lamps"][0]["enabled"] = None
        self.assertEqual((await put()).status, 200)
        await until(lambda: entity not in self.ha.states)            # now nobody needs it any more

    async def test_unavailable_lamp_is_not_bombarded(self):
        await self.configure()
        await self.light_on()
        lamp = next(e for e in ("light.stehlampe", "light.kueche") if self.lamp(e) == "on")
        await until(lambda: lamp not in self.app.lamps.wanted)
        await self.ha.set(lamp, "unavailable")
        await until(lambda: self.app.ha.on(lamp) is None)
        self.ha.calls.clear()
        self.app.lamps.set(lamp, False)
        await asyncio.sleep(2.5)                                 # longer than all retries
        self.assertEqual([c for c in self.ha.calls if c[0] == lamp], [])
        await self.ha.set(lamp, "on")
        await until(lambda: self.lamp(lamp) == "off")
        self.assertEqual([c for c in self.ha.calls if c[0] == lamp][0], (lamp, False))
        await self.ha.set(lamp, "unavailable")
        await until(lambda: self.app.ha.on(lamp) is None)
        with mock.patch.object(app_module, "LATE", 0.5):
            self.app.lamps.set(lamp, True)
            await until(lambda: lamp not in self.app.lamps.wanted)           # nobody waits for the light any more

    async def test_lamp_check(self):
        await self.configure()
        config = json.loads(json.dumps(self.app.config))
        watt = lambda name, value: {"entity_id": name, "state": str(value), "attributes": {"device_class": "power", "unit_of_measurement": "W"}}
        lamps = ["light.stehlampe", "light.kueche", "light.vitrine", "light.kallax", "light.flur"]
        config["rooms"][0]["lamps"] = [{"entity_id": e, "power": f"sensor.w_{e[6:]}" if e in ("light.stehlampe", "light.kueche") else "none"} for e in lamps]
        config["rooms"][1]["lamps"] = []
        for name, value in (("sensor.w_stehlampe", 0.4), ("sensor.w_kueche", 0)):
            self.ha.states[name] = watt(name, value)
            await self.ha.set(name, str(value))
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        self.app.power.delays["light.kueche on"] = [0, 0, 0]                 # known to report at once
        await self.ha.set("light.vitrine", "on")
        await self.ha.set("light.kallax", "unavailable")
        self.ha.ignore = {"light.flur": 99}
        with mock.patch("lampcheck.AGAIN", 0.5), mock.patch("lampcheck.TIMEOUT", 1.5), mock.patch("lampcheck.MEASURE", (0.5, 1)), mock.patch("livetest.REPEAT", 0.5):
            self.assertEqual((await self.http.post("/api/check", json={})).status, 200)
            self.assertEqual((await self.http.post("/api/check", json={})).status, 409)           # one at a time
            await until(lambda: self.lamp("light.kueche") == "on")
            await self.ha.set("sensor.w_stehlampe", "12.5")
            self.assertIn("light.kueche", self.app._load("state.json")["live_before"])        # survives a crash
            await until(lambda: self.app.check.result and not self.app.livetest.busy)
            self.assertEqual(self.app.check.result["lamps"], {"light.stehlampe": "ok", "light.kueche": "no_load", "light.vitrine": "not_measurable", "light.kallax": "unavailable", "light.flur": "does_not_switch"})
            self.assertEqual([self.lamp(e) for e in lamps], ["off", "off", "on", "unavailable", "off"])                              # as before
            await until(lambda: self.ha.states.get("binary_sensor.home_ghosts_lamp_check", {}).get("state") == "on")
            self.assertEqual(set(self.app.check.problems()), {"light.kueche", "light.kallax", "light.flur"})
            self.ha.calls.clear()
            await self.ha.event("home_ghosts_check_lamps")
            await until(lambda: self.app.check.running)
            await until(lambda: not self.app.livetest.busy)
            self.ha.calls.clear()
            config["settings"]["check_at_start"] = True
            self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
            await self.ha.set("input_boolean.home_ghosts", "on")
            await until(lambda: self.app.check.running)
            self.assertIsNone(self.app.engine)                    # waits until the check is over
            await until(lambda: self.app.engine is not None, 12)
        self.assertEqual((await self.http.post("/api/check", json={"zone": "x"})).status, 400)

    async def test_lamp_check_with_sensors_that_have_not_reported(self):
        """Many sensors take minutes or hours with a small load. Then an old value tells nothing about the lamp."""
        await self.configure()
        config = json.loads(json.dumps(self.app.config))
        #             before, reported while on, delays known, result
        cases = {"silent": (0, None, [], "not_measurable"), "stale": (7, None, [], "not_measurable"), "empty": (0, 0.4, [], "no_load"), "fine": (0, 7, [], "ok"),
                 "late": (0, None, [0, 0, 900], "not_measurable"), "broken": (0, None, [0, 0, 0], "no_load"), "burning": (7, None, [], "ok")}
        config["rooms"][0]["lamps"] = [{"entity_id": f"light.{n}", "power": f"sensor.w_{n}"} for n in cases]
        config["rooms"][1]["lamps"] = []
        for n, (before, _, delays, _) in cases.items():
            self.ha.states[f"sensor.w_{n}"] = {"entity_id": f"sensor.w_{n}", "state": str(before), "attributes": {"device_class": "power", "unit_of_measurement": "W"}}
            await self.ha.set(f"sensor.w_{n}", str(before))
            await self.ha.set(f"light.{n}", "on" if n == "burning" else "off")
            self.app.power.delays[f"light.{n} on"] = delays
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        with mock.patch("lampcheck.STEADY", 0.5), mock.patch("lampcheck.MEASURE", (0.5, 2)), mock.patch("livetest.REPEAT", 0.5):
            self.assertEqual((await self.http.post("/api/check", json={})).status, 200)
            await until(lambda: self.app.check.phase == "measure")
            for n, (_, now, _, _) in cases.items():
                await self.ha.set(f"sensor.w_{n}", str(cases[n][0] if now is None else now))          # something else about the sensor may change, e.g. how well it is received
            await until(lambda: self.app.check.result and not self.app.livetest.busy)
        self.assertEqual(self.app.check.result["lamps"], {f"light.{n}": result for n, (*_, result) in cases.items()})

    async def test_lamp_check_waits_for_the_simulation(self):
        """Checking when switched on: not while people at home pause it, not again when they leave, and not for a zone that was just created."""
        await self.configure()
        config = json.loads(json.dumps(self.app.config))
        config["settings"].update(check_at_start=True, presence_hold=0)
        config["home"] = ["person.anna"]
        put = lambda: self.http.put("/api/config", json={"rev": self.app.rev, "config": config})
        await self.ha.set("person.anna", "home")
        self.assertEqual((await put()).status, 200)
        await until(lambda: "" in self.app.presence.homes)
        started = []
        with mock.patch.object(self.app.check, "start", lambda zones=None: started.append(zones)):
            await self.ha.set("input_boolean.home_ghosts", "on")
            await asyncio.sleep(1.5)
            self.assertEqual(started, [])
            await self.ha.set("person.anna", "not_home")
            await until(lambda: started == [None])
            for state in ("home", "not_home"):
                await self.ha.set("person.anna", state)
                await until(lambda: self.app.active is (state == "not_home"))
                await asyncio.sleep(1.2)
            self.assertEqual(started, [None])
            for zones in ([{"id": "z1", "name": "One"}], [{"id": "z1", "name": "One"}, {"id": "z2", "name": "Two"}], []):
                config["zones"] = zones
                self.assertEqual((await put()).status, 200)
                await until(lambda: all(s.helper for s in self.app.zones.switches.values()))
                await asyncio.sleep(1.2)
            self.assertEqual(started, [None])
            config["zones"] = [{"id": "z1", "name": "One"}, {"id": "z2", "name": "Two"}]
            self.assertEqual((await put()).status, 200)
            await until(lambda: all(s.helper and s.wish is None for s in self.app.zones.switches.values()))
            for on in (False, True):
                await self.http.post("/api/switch", json={"on": on, "part": "zone:z2"})
                await asyncio.sleep(1.2)
            self.assertEqual(started, [None, {"z2"}])

    async def test_real_presence(self):
        await self.configure()
        config = json.loads(json.dumps(self.app.config))
        config["rooms"][0]["presence"], config["home"], config["settings"]["presence_hold"] = ["binary_sensor.motion"], ["person.anna"], 0
        put = lambda: self.http.put("/api/config", json={"rev": self.app.rev, "config": config})
        await self.ha.set("binary_sensor.motion", "off")
        await self.ha.set("person.anna", "Work")                   # a zone of Home Assistant, not at home
        self.assertEqual((await put()).status, 200)
        with mock.patch("random.Random.uniform", lambda s, a, b: a), mock.patch("engine.Engine._choose", lambda s, p, now: "a"):
            await self.ha.set("input_boolean.home_ghosts", "on")
            await until(lambda: self.lamp("light.stehlampe") == "on")
            await self.ha.set("binary_sensor.motion", "on")
            await until(lambda: self.app.live()["occupied"] == ["a"])
            self.ha.calls.clear()
            await self.http.post("/api/switch", json={"on": False})
            await until(lambda: not self.app.lamps.owned)
            await asyncio.sleep(0.5)
            self.assertEqual((self.ha.calls[1:], self.lamp("light.stehlampe")), ([], "on"))        # not switched off under them
            await self.ha.set("light.stehlampe", "off")
            await self.ha.set("binary_sensor.motion", "off")
            await until(lambda: not self.app.live()["occupied"])
            await self.http.post("/api/switch", json={"on": True})
            await until(lambda: self.lamp("light.stehlampe") == "on")
            await self.ha.set("person.anna", "home")
            await until(lambda: self.lamp("light.stehlampe") == "off" and self.app.engine is None)
            self.assertTrue(self.app.main.on)
            await until(lambda: self.ha.states.get("sensor.home_ghosts_status", {}).get("attributes", {}).get("code") == "home")
            await self.ha.set("person.anna", "not_home")
            await until(lambda: self.app.engine is not None, 12)

    async def test_somebody_is_there_when_the_simulation_starts(self):
        await self.configure()
        config = json.loads(json.dumps(self.app.config))
        config["rooms"][1]["presence"] = ["binary_sensor.motion"]
        await self.ha.set("binary_sensor.motion", "on")
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        for _ in range(3):
            await self.http.post("/api/switch", json={"on": True})
            await until(lambda: self.app.engine)
            self.assertEqual({p.room for p in self.app.engine.people.values()}, {"a"})
            await self.http.post("/api/switch", json={"on": False})
            await until(lambda: self.app.engine is None)

    async def test_switched_on_by_hand(self):
        await self.configure()
        config = json.loads(json.dumps(self.app.config))
        config["rooms"][0]["lamps"].append({"entity_id": "light.vitrine", "chance": 1})
        put = lambda: self.http.put("/api/config", json={"rev": self.app.rev, "config": config})
        self.assertEqual((await put()).status, 200)
        await self.light_on()
        await self.ha.set("light.vitrine", "on", "x", "anna")
        await asyncio.sleep(0.3)
        self.assertEqual(self.app.live()["hands"], [])                       # only on request
        await self.ha.set("light.vitrine", "off", "x", "anna")
        config["settings"]["respect_hand"] = True
        self.assertEqual((await put()).status, 200)
        await self.ha.set("light.vitrine", "on", "x", "anna")
        await until(lambda: self.app.live()["hands"] == ["light.vitrine"])
        await self.http.post("/api/switch", json={"on": False})
        await until(lambda: not self.app.lamps.owned)
        self.assertEqual(self.lamp("light.vitrine"), "on")
        await self.ha.set("light.vitrine", "off")
        await until(lambda: self.app.live()["hands"] == [])
        await self.http.post("/api/switch", json={"on": True})
        await until(lambda: self.app.engine is not None)
        await self.ha.trigger("automation.evening", "time", "run1")
        await self.ha.set("light.vitrine", "on", "run1")
        await asyncio.sleep(0.3)
        self.assertEqual(self.app.live()["hands"], [])                       # that was an automation

    async def respecting_hands(self):
        await self.configure()
        config = json.loads(json.dumps(self.app.config))
        config["settings"]["respect_hand"], config["persons"] = True, []
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        await self.ha.set("input_boolean.home_ghosts", "on")
        await until(lambda: self.app.engine is not None)

    async def test_lamp_goes_off_while_the_app_is_away(self):
        """Then nobody uses it any more, although it was once switched on by hand."""
        await self.respecting_hands()
        for lamp in ("light.stehlampe", "light.kueche"):
            await self.ha.set(lamp, "off", "a", "anna")
            await self.ha.set(lamp, "on", "b", "anna")
        await until(lambda: len(self.app.presence.hands) == 2)
        await self.stop()
        await self.ha.set("light.kueche", "off")
        await self.launch()
        await until(lambda: self.app.engine is not None)
        self.assertEqual(self.app.presence.hands, {"light.stehlampe"})
        self.assertEqual(self.app._load("state.json")["hands"], ["light.stehlampe"])

    async def test_first_time_by_hand_after_the_start(self):
        await self.respecting_hands()
        await self.stop()
        await self.launch()
        await until(lambda: self.app.engine is not None)
        await self.ha.set("light.stehlampe", "on", "a", "anna")
        await until(lambda: self.app.presence.hands == {"light.stehlampe"}, 2)
        config = json.loads(json.dumps(self.app.config))
        config["rooms"][0]["lamps"].append({"entity_id": "light.vitrine"})               # the same for a new one
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        await self.ha.set("light.vitrine", "on", "b", "anna")
        await until(lambda: "light.vitrine" in self.app.presence.hands, 2)

    async def test_darkness_sensor(self):
        await self.configure()
        config = json.loads(json.dumps(self.app.config))
        config["rules"] = {"darkness": {"entity": "sensor.lux", "op": "below", "value": "50"}}
        await self.ha.set("sensor.lux", "20")
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        await self.ha.set("input_boolean.home_ghosts", "on")
        await until(lambda: self.app.engine and self.app.engine.dark)
        self.app.engine.settings["sun_elevation"] = -90            # what the sun says does not matter
        await self.ha.set("sensor.lux", "900")
        await until(lambda: self.app.darkness.answers and [a[1] for a in self.app.darkness.answers.values()] == [False])
        self.assertEqual(self.app.live()["darkness"], {"": True})      # may be a passing cloud
        with mock.patch("darkness.STEADY", 0):
            await until(lambda: self.app.live()["darkness"] == {"": False} and not self.app.engine.dark)
            await self.ha.set("sensor.lux", "unavailable")
            await until(lambda: self.app.live()["darkness"] == {"": None})

    async def test_shutters_wait_for_doors_and_can_be_delegated(self):
        await self.with_shutters()
        config = json.loads(json.dumps(self.app.config))
        config["cover_options"] = {"cover.living": {"blockers": [{"entity": "binary_sensor.terrace", "limit": None}]}, "cover.kitchen": {"via": "event"}}
        put = lambda: self.http.put("/api/config", json={"rev": self.app.rev, "config": config})
        await self.ha.set("binary_sensor.terrace", "on")
        self.assertEqual((await put()).status, 200)
        covers = self.app.covers
        covers.set("cover.living", 100, "evening")                 # whoever asks
        covers.set("cover.kitchen", 100, "evening")
        await until(lambda: self.ha.fired)
        self.assertEqual(self.ha.fired, [("home_ghosts_shutter_request", {"cover": "cover.kitchen", "target": 0, "reason": "evening"})])
        self.assertEqual((self.moved(), covers.target("cover.kitchen"), covers.wanted), ([], 100, {}))
        await self.ha.set("cover.living", "closed")
        await until(lambda: covers.get("cover.living") == 100)
        covers.set("cover.living", 0)                              # opening is never blocked
        await until(lambda: self.moved() == [("cover.living", True)])
        await self.ha.set("binary_sensor.terrace", "off")
        await until(lambda: covers.limit("cover.living") == (100, None))
        await self.ha.set("cover.living", "closing")
        await until(lambda: self.ha.states["cover.living"]["state"] == "closing" == self.app.ha.states["cover.living"]["state"])
        covers.stop("cover.living")
        await until(lambda: self.moved()[-1] == ("cover.living", "stop"))
        self.ha.calls.clear()
        config["cover_options"] = {"cover.living": {"via": "script.shutter"}, "cover.kitchen": {"via": "input_boolean.kitchen_down"}}
        self.assertEqual((await put()).status, 200)
        await self.ha.set("input_boolean.kitchen_down", "off")
        await self.ha.set("cover.living", "open")
        covers.asked.clear()
        covers.set("cover.living", 100, "bedtime")
        covers.set("cover.kitchen", 100, "bedtime")
        await until(lambda: self.ha.told and self.lamp("input_boolean.kitchen_down") == "on")
        self.assertEqual(self.ha.told, [("script.shutter", {"cover": "cover.living", "target": 0, "reason": "bedtime"})])
        covers.check(time.time() + 1000)
        self.assertEqual(self.moved(), [])

    async def dimmed(self, **lamp):
        """The simulation is on, and the lamp of the first room with it, within a range."""
        self.ha.states["light.stehlampe"]["attributes"].update(supported_color_modes=["color_temp", "xy"], color_mode="color_temp", color_temp_kelvin=2700, brightness=230)
        await self.ha.set("light.stehlampe", "off")
        await self.configure()
        config = json.loads(json.dumps(self.app.config))
        config["rooms"][0]["lamps"][0].update(dim={"from": 20, "to": 30}, **lamp)
        config["rooms"][1]["lamps"][0]["dim"] = {"from": 20, "to": 30}                 # only knows on and off
        config["settings"].update(tv_percent=100, tv_flicker_seconds=1)
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        await until(lambda: self.app.ha.states["light.stehlampe"]["attributes"].get("brightness") == 230)

    async def on_in(self, room):
        with mock.patch("random.Random.uniform", lambda s, a, b: a), mock.patch("engine.Engine._choose", lambda s, p, now: room), mock.patch("engine.ON_AFTER", {"tv": (0, 0)}):
            await self.ha.set("input_boolean.home_ghosts", "on")
            await until(lambda: "on" in (self.lamp("light.stehlampe"), self.lamp("light.kueche")), 100)

    async def test_lamps_are_switched_on_within_their_range(self):
        await self.dimmed()
        await self.ha.set("light.stehlampe", "on")                             # how people use it
        await until(lambda: "light.stehlampe" in self.app.flicker.usual)
        await self.ha.set("light.stehlampe", "off")
        await until(lambda: self.app.ha.on("light.stehlampe") is False)
        await self.on_in("a")
        self.assertEqual([e for e, _ in self.ha.dimmed], ["light.stehlampe"])
        self.assertTrue(20 <= self.ha.dimmed[0][1]["brightness_pct"] <= 30 and len(self.ha.dimmed[0][1]) == 1)
        with mock.patch("flicker.SETTLE", 0):
            await asyncio.sleep(2.5)
            self.assertEqual(len(self.ha.dimmed), 1)                          # stays like that, also after a restart
            await self.stop()
            await self.launch()
            await until(lambda: self.app.engine)
            await asyncio.sleep(1.5)
            self.assertEqual([d for _, d in self.ha.dimmed[1:] if "brightness_pct" not in d], [])
            await self.ha.set("input_boolean.home_ghosts", "off")
            await until(lambda: self.lamp("light.stehlampe") == "off" and not self.app.lamps.owned)
            count = len(self.ha.dimmed)
            await self.ha.set("light.stehlampe", "on")                         # somebody is back
            await until(lambda: len(self.ha.dimmed) > count)
            self.assertEqual(self.ha.dimmed[-1][1], {"brightness": 230, "color_temp_kelvin": 2700, "transition": 1})
            self.assertEqual(self.app.flicker.before, {})

    async def test_lamp_without_brightness_is_just_switched_on(self):
        await self.dimmed()
        await self.on_in("b")
        self.assertEqual((self.ha.dimmed, self.lamp("light.kueche")), ([], "on"))
        # What it was like before is not known: nothing is given back.
        self.app.lamps.set("light.stehlampe", True)
        await until(lambda: self.lamp("light.stehlampe") == "on")
        self.assertIsNone(self.app.flicker.before["light.stehlampe"]["look"])
        with mock.patch("flicker.SETTLE", 0):
            await self.ha.set("input_boolean.home_ghosts", "off")
            await until(lambda: self.lamp("light.stehlampe") == "off" and not self.app.lamps.owned)
            await self.ha.set("light.stehlampe", "on")
            await until(lambda: not self.app.flicker.before)
            self.assertEqual(len(self.ha.dimmed), 1)

    async def test_television_light_with_a_range(self):
        """The range is for the time when it does not flicker."""
        await self.dimmed(role="tv", chance=100)
        with mock.patch("flicker.SETTLE", 0):
            await self.on_in("a")
            await until(lambda: len(self.ha.dimmed) > 3, 20)
            first, *others = [d["brightness_pct"] for _, d in self.ha.dimmed]
            self.assertTrue(20 <= first <= 30 and all(35 <= x <= 75 for x in others), (first, others))
            self.app.engine.people["p"].tv = False
            self.app.engine.people["p"].until = time.time() + 1000
            await until(lambda: "light.stehlampe" not in self.app.engine.duty and "brightness" in self.ha.dimmed[-1][1])
            back = self.ha.dimmed[-1][1]
            self.assertEqual((back["brightness"], back["color_temp_kelvin"], self.lamp("light.stehlampe")), (round(first * 2.55), 2700, "on"))
            count = len(self.ha.dimmed)
            await asyncio.sleep(2)
            self.assertEqual(len(self.ha.dimmed), count)
        # It goes off while it flickers: the next time it is not bluish.
        entry = self.app.flicker.before["light.stehlampe"]
        entry["static"] = {"brightness": 60, "color_temp_kelvin": 2700}
        data = self.app.flicker.dimmed("light.stehlampe", time.time())
        self.assertEqual((data["color_temp_kelvin"], "brightness" in data, 20 <= data["brightness_pct"] <= 30, "static" in entry), (2700, False, True, False))

    async def test_live_test_with_a_range(self):
        await self.dimmed()
        await self.ha.set("light.stehlampe", "on")
        await until(lambda: "light.stehlampe" in self.app.flicker.usual)
        with mock.patch("flicker.SETTLE", 0), mock.patch("livetest.PAUSE", 0.1), mock.patch("livetest.REPEAT", 0.5):
            await self.live()
            await until(lambda: self.ha.dimmed and self.lamp("light.stehlampe") == "on", 60)
            self.assertTrue(all("brightness_pct" in d for _, d in self.ha.dimmed))
            await self.http.post("/api/preview", json={"action": "stop"})
            await until(lambda: not self.app.livetest.busy)
            await until(lambda: self.ha.states["light.stehlampe"]["attributes"]["brightness"] == 230 and self.lamp("light.stehlampe") == "on")

    async def test_looks_at_the_brightness_now_and_then(self):
        await self.dimmed()
        book, now = self.app.brightness, time.time() + 1000
        with mock.patch.object(self.app, "_drive"):                            # nobody else looks
            await self.ha.set("light.stehlampe", "on")
            await until(lambda: self.app.ha.on("light.stehlampe"))
            seen = lambda: dict(next(iter(book.stored["days"].values()))["light.stehlampe"])
            with mock.patch.object(book, "_used", wraps=book._used) as used:
                for second in range(121):
                    book.check(now + second)
            self.assertEqual((used.call_count, seen()), (5, {"times": 1, "90": 120}))
            book.check(now + 1000)                                             # was away: not known what happened
            self.assertEqual(seen(), {"times": 1, "90": 120})
            book.check(now + 500)                                              # the clock has been set back
            book.check(now + 531)
            self.assertEqual(seen(), {"times": 1, "90": 151})

    @mock.patch("brightness.EVERY", 0)
    async def test_writes_down_how_bright_lamps_are(self):
        """Home Assistant does not keep it. Only what people do counts."""
        await self.dimmed()
        lamp, book = self.ha.states["light.stehlampe"]["attributes"], self.app.brightness
        seen = lambda: next(iter(book.stored["days"].values()), {}).get("light.stehlampe", {})
        self.assertEqual((book.stored["days"], book.since), ({}, datetime.now(self.app.tz).date().isoformat()))
        await self.ha.set("light.kueche", "on")                                # only knows on and off
        await self.ha.set("light.stehlampe", "on")
        await until(lambda: seen().get("90", 0) > 1.5)
        lamp["brightness"] = 102
        await self.ha.set("light.stehlampe", "on")
        await until(lambda: seen().get("40", 0) > 0.5)
        self.assertEqual((seen()["times"], [list(d) for d in book.stored["days"].values()]), (1, [["light.stehlampe"]]))
        await self.ha.set("light.stehlampe", "off")
        await self.ha.set("light.kueche", "off")
        await until(lambda: not book.shining)
        before = dict(seen())
        await self.on_in("a")                                                  # the simulation
        await asyncio.sleep(2.5)
        self.assertEqual((seen(), self.lamp("light.stehlampe")), (before, "on"))
        await self.ha.set("input_boolean.home_ghosts", "off")
        await until(lambda: self.lamp("light.stehlampe") == "off" and not self.app.lamps.owned)
        with mock.patch("livetest.PAUSE", 0.1), mock.patch("livetest.REPEAT", 0.5):
            await self.live()
            await until(lambda: self.lamp("light.stehlampe") == "on", 60)
            await asyncio.sleep(1.5)
            await self.http.post("/api/preview", json={"action": "stop"})
            await until(lambda: not self.app.livetest.busy)
        self.assertEqual(seen(), before)
        await self.ha.set("light.stehlampe", "on")
        await until(lambda: seen()["times"] == 2)
        book.shut_down()
        await self.stop()
        await self.launch()
        self.assertEqual(self.app.brightness.stored["days"].keys(), book.stored["days"].keys())
        self.assertEqual(self.app._load("brightness.json")["days"], book.stored["days"])
        await until(lambda: self.app.brightness.today)
        await self.ha.set("light.stehlampe", "off")
        await until(lambda: not self.app.brightness.shining)
        book, days = self.app.brightness, [(datetime.now(self.app.tz) - timedelta(days=n)).date().isoformat() for n in (184, 183)]
        book.stored["days"].update({d: {"light.stehlampe": {"times": 1}} for d in days})
        book.save(time.time(), datetime.now(self.app.tz).date() - timedelta(days=1))
        self.assertIn(days[0], self.app._load("brightness.json")["days"])
        book.today, book.saved = None, 0                                       # the next day, without any lamp
        await until(lambda: days[0] not in book.stored["days"])
        self.assertIn(days[1], self.app._load("brightness.json")["days"])
        about = (await (await self.http.get("/api/learn")).json())["brightness"]
        self.assertEqual((about["lamps"], about["since"]), (1, datetime.now(self.app.tz).date().isoformat()))
        self.assertGreater(about["bytes"], 50)
        self.assertEqual(await (await self.http.delete("/api/learn/brightness")).json(), {"brightness": None})
        self.assertEqual(self.app.brightness.stored["days"], {})
        await self.ha.set("light.stehlampe", "on")                             # begins anew
        await until(lambda: self.app.brightness.about())
        self.assertEqual(list(self.app.brightness.stored["days"].values())[0]["light.stehlampe"]["times"], 1)

    async def test_television_light_flickers(self):
        await self.configure()
        self.ha.states["light.stehlampe"]["attributes"].update(supported_color_modes=["color_temp", "xy"], color_mode="color_temp", color_temp_kelvin=2700, brightness=230)
        await self.ha.set("light.stehlampe", "off")
        config = json.loads(json.dumps(self.app.config))
        config["rooms"][0]["lamps"][0]["role"] = "tv"
        config["settings"].update(tv_percent=100, tv_flicker_seconds=1)
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        with mock.patch("random.Random.uniform", lambda s, a, b: a), mock.patch("engine.Engine._choose", lambda s, p, now: "a"), mock.patch("engine.ON_AFTER", {"tv": (0, 0)}):
            await self.ha.set("input_boolean.home_ghosts", "on")
            await until(lambda: self.lamp("light.stehlampe") == "on" and len(self.ha.dimmed) > 2, 100)
        self.assertEqual({e for e, _ in self.ha.dimmed}, {"light.stehlampe"})
        self.assertGreater(len({d["brightness_pct"] for _, d in self.ha.dimmed}), 1)
        self.assertTrue(all(35 <= d["brightness_pct"] <= 75 and len(d["hs_color"]) == 2 for _, d in self.ha.dimmed))
        await self.ha.set("input_boolean.home_ghosts", "off")
        await until(lambda: self.lamp("light.stehlampe") == "off" and not self.app.flicker.next)
        own = {"brightness": 230, "color_temp_kelvin": 2700, "transition": 1}
        self.assertEqual(self.app.state["flicker"]["light.stehlampe"]["look"], {k: own[k] for k in ("brightness", "color_temp_kelvin")})
        self.assertNotIn(own, [d for _, d in self.ha.dimmed])                  # it is off: later
        with mock.patch("flicker.SETTLE", 0):
            await self.ha.set("light.stehlampe", "on")
            await until(lambda: self.ha.dimmed[-1][1] == own)
            self.assertEqual(self.app.flicker.before, {})
            # Somebody has chosen another brightness: that one stays.
            count = len(self.ha.dimmed)
            self.app.flicker.before["light.stehlampe"] = {"look": {"brightness": 100}, "told": 90, "at": 0}
            await until(lambda: not self.app.flicker.before)
            self.assertEqual(len(self.ha.dimmed), count)
        await self.ha.set("light.stehlampe", "off")
        boot = await (await self.http.get("/api/bootstrap")).json()
        self.assertEqual({e["entity_id"]: e["dim"] for e in boot["entities"] if e["entity_id"] in ("light.stehlampe", "light.kueche")}, {"light.stehlampe": True, "light.kueche": False})

    async def test_problems_are_reported(self):
        await self.configure()
        config = json.loads(json.dumps(self.app.config))
        config["rules"]["darkness"] = {"entity": "sensor.lux", "op": "below", "value": "50"}
        put = lambda: self.http.put("/api/config", json={"rev": self.app.rev, "config": config})
        await self.ha.set("sensor.lux", "20")
        self.assertEqual((await put()).status, 200)
        shown = lambda: [(s, m.get("notification_id"), m.get("message")) for d, s, m in self.ha.messages if d == "persistent_notification"]
        fired = lambda: [(d["kind"], d["severity"], d["entity_id"], d["room"]) for e, d in self.ha.fired if e == "home_ghosts_problem"]
        with mock.patch("problems.LASTS", {"lamp_unavailable": 0, "entity_unavailable": 0, "shutter_held": 0, "no_reaction": 0}), mock.patch("problems.GATHER", 0.3):
            await self.ha.set("input_boolean.home_ghosts", "on")
            await until(lambda: self.app.engine)
            await self.ha.set("sensor.lux", "unavailable")
            await self.ha.set("light.stehlampe", "unavailable")
            await until(lambda: len(shown()) == 2 and len(fired()) == 2)
            self.assertEqual({s[1] for s in shown()}, {"home_ghosts_lamp_unavailable", "home_ghosts_entity_unavailable"})
            self.assertIn("Lampe nicht erreichbar: Stehlampe", [s[2] for s in shown()])
            self.assertEqual({f[:3] for f in fired()}, {("lamp_unavailable", "warning", "light.stehlampe"), ("entity_unavailable", "warning", "sensor.lux")})
            await self.ha.set("light.stehlampe", "off")
            await until(lambda: shown()[-1][:2] == ("dismiss", "home_ghosts_lamp_unavailable"))
            await self.ha.set("light.stehlampe", "unavailable")                # not again within six hours
            await until(lambda: "light.stehlampe" in self.app.problems.told["lamp_unavailable"])
            await asyncio.sleep(0.8)
            self.assertEqual((len(shown()), len(fired())), (3, 2))
            # Information is only sent on request, the event always.
            self.app.problems.once("automation", "automation.x")
            await until(lambda: len(fired()) == 3)
            self.assertEqual(len(shown()), 3)
            config["settings"].update(notify="notify.mobile_app_phone", notify_level="info")
            self.assertEqual((await put()).status, 200)
            self.app.problems.once("automation", "automation.y")
            await until(lambda: self.ha.messages[-1][:2] == ("notify", "mobile_app_phone"))
            self.assertIn("automation.y", self.ha.messages[-1][2]["message"])
            self.assertEqual((await self.http.post("/api/notify_test")).status, 200)
            await self.ha.set("notify.telegram", "unknown")
            config["settings"]["notify"] = "notify.telegram"
            self.assertEqual((await put()).status, 200)
            await until(lambda: "notify.telegram" in self.app.ha.states)
            self.assertEqual((await self.http.post("/api/notify_test")).status, 200)
            self.assertEqual((self.ha.messages[-1][1], self.ha.messages[-1][2]["entity_id"]), ("send_message", "notify.telegram"))
            before = len(self.ha.messages)
            config["settings"]["notify"] = "off"
            self.assertEqual((await put()).status, 200)
            await self.app.problems.shut_down()
            self.assertEqual((fired()[-1][0], len(self.ha.messages)), ("stopped", before))
        boot = await (await self.http.get("/api/bootstrap")).json()
        self.assertEqual([n["id"] for n in boot["notify"]], ["notify.mobile_app_phone", "notify.telegram"])

    async def test_message_disappears_after_a_restart(self):
        """What the app has shown before it was started again, e.g. for an update, is still its own."""
        await self.configure()
        shown = lambda: [(s, m.get("notification_id"), m.get("message")) for d, s, m in self.ha.messages if d == "persistent_notification"]
        with mock.patch("problems.LASTS", {"lamp_unavailable": 0, "entity_unavailable": 0, "shutter_held": 0, "no_reaction": 0}), mock.patch("problems.GATHER", 0.3):
            await self.ha.set("input_boolean.home_ghosts", "on")
            await self.ha.set("light.stehlampe", "unavailable")
            await until(lambda: len(shown()) == 1)
            await self.stop()
            await self.launch()
            await until(lambda: self.app.engine)
            await asyncio.sleep(1.5)
            self.assertEqual(len(shown()), 1)                   # still true, and already told
            await self.stop()
            await self.ha.set("light.stehlampe", "off")
            await self.launch()
            await until(lambda: shown()[-1][:2] == ("dismiss", "home_ghosts_lamp_unavailable"))
            await self.stop()
            await self.launch()
            await until(lambda: self.app.engine)
            await asyncio.sleep(1.5)
            self.assertEqual(len(shown()), 2)

    async def test_nothing_is_reported_while_everything_is_fine(self):
        await self.configure()
        with mock.patch("problems.LASTS", {"lamp_unavailable": 0, "entity_unavailable": 0, "shutter_held": 0, "no_reaction": 0}), mock.patch("problems.GATHER", 0):
            await self.light_on()
            await self.ha.set("light.vitrine", "unavailable")                  # not part of the setup
            await asyncio.sleep(1.5)
        self.assertEqual((self.ha.messages, [f for f in self.ha.fired if f[0] == "home_ghosts_problem"]), ([], []))

    async def test_named_setups(self):
        await self.configure()
        post = lambda path, **body: self.http.post("/api/saves" + path, json=body)
        first = json.loads(json.dumps(self.app.config))
        r = await post("", name="  Holiday  2026 ", rev=self.app.rev)
        item, = await r.json()
        self.assertEqual((item["name"], item["current"], item["rooms"], item["auto"]), ("Holiday 2026", True, len(first["rooms"]), False))
        self.assertEqual([(await post("", name=n, rev=v)).status for n, v in ((" ", self.app.rev), ("x", self.app.rev - 1))], [400, 409])
        changed = {**first, "rooms": first["rooms"][:1], "links": [], "zones": [{"id": "z", "name": "Upstairs"}]}
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": changed})).status, 200)
        changed = json.loads(json.dumps(self.app.config))
        self.assertEqual((await post(f"/{item['id']}/load", rev=self.app.rev - 1)).status, 409)
        # Loading keeps what was there, and going back works the same way.
        self.assertEqual((await post(f"/{item['id']}/load", rev=self.app.rev)).status, 200)
        self.assertEqual(self.app.config, first)
        auto = next(s for s in await (await self.http.get("/api/saves")).json() if s["auto"])
        self.assertEqual(auto["new_zones"], ["Upstairs"])
        self.assertEqual((await post("/auto/load", rev=self.app.rev)).status, 200)
        self.assertEqual(self.app.config, changed)
        self.assertEqual(len(self.app.saves.items), 2)
        # The same name replaces the old one; a file joins the list without being used.
        self.assertEqual(len(await (await post("", name="holiday 2026", rev=self.app.rev)).json()), 2)
        item = next(s for s in self.app.saves.items if s["id"] != "auto")
        r = await self.http.get(f"/api/saves/{item['id']}/file")
        self.assertIn("attachment", r.headers["Content-Disposition"])
        file = await r.json()
        self.assertEqual((file["app"], file["name"], file["config"]), ("home_ghosts", "holiday 2026", changed))
        file["config"]["settings"]["forget_percent"] = 9000                    # somebody has edited it
        rev = self.app.rev
        self.assertEqual((await post("", name="From a file", config=file["config"])).status, 200)
        self.assertEqual((self.app.rev, self.app.config), (rev, changed))
        self.assertEqual(self.app.saves.items[0]["config"]["settings"]["forget_percent"], 100)
        for broken in ({}, {"rooms": 7}, [], "x", {"rooms": [{"id": "?"}]}):
            self.assertEqual((await post("", name="Broken", config=broken)).status, 400, broken)
        self.assertEqual((await self.http.delete(f"/api/saves/{item['id']}")).status, 200)
        self.assertEqual((await self.http.delete(f"/api/saves/{item['id']}")).status, 404)
        await self.stop()
        await self.launch()
        self.assertEqual({s["name"] for s in self.app.saves.items} - {"From a file"}, {next(s["name"] for s in self.app.saves.items if s["id"] == "auto")})

    async def test_zone_disappears_while_its_switch_is_created(self):
        await self.configure()
        plain = json.loads(json.dumps(self.app.config))
        zones = {**plain, "zones": [{"id": "z", "name": "Upstairs"}]}
        with self.assertNoLogs("main", "ERROR"):
            for _ in range(4):
                for config in (zones, plain):
                    self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
            await until(lambda: not self.app.tasks)
        self.assertEqual([h["id"] for h in self.ha.helpers if "upstairs" in h["id"]], [])            # nothing is left over

    async def test_zone_is_deleted_while_home_assistant_is_away(self):
        await self.configure()
        plain = json.loads(json.dumps(self.app.config))
        put = lambda *zones: self.http.put("/api/config", json={"rev": self.app.rev, "config": {**plain, "zones": [{"id": z, "name": z} for z in zones]}})
        self.assertEqual((await put("Up", "Down")).status, 200)
        await until(lambda: len(self.ha.helpers) == 3 and not self.app.tasks)
        await self.runner.cleanup()
        await until(lambda: not self.app.ha.connected)
        self.assertEqual((await put("Up")).status, 200)
        self.assertEqual((await put("Up", "Down")).status, 200)            # it is back, with a switch of its own
        self.assertEqual((await put("Down")).status, 200)
        await self.stop()                                                  # not even a restart makes a difference
        self.runner = await self.ha.start(PORT)
        self.ha.helper_ready = False                                       # still starting
        await self.launch()
        await until(lambda: self.app.ha.connected)
        await asyncio.sleep(0.3)
        self.assertEqual(len(self.ha.helpers), 3)
        self.ha.helper_ready = True
        with mock.patch.object(app_module, "HELPER_RETRY", 0.5):
            await until(lambda: [h["id"] for h in self.ha.helpers] == ["home_ghosts", "home_ghosts_down"] and self.app.zones.switches["Down"].helper, 20)
        self.assertEqual((self.app.zones.switches["Down"].on, self.ha.states["input_boolean.home_ghosts_down"]["state"]), (True, "on"))
        self.assertFalse(self.app.state["unused_helpers"])

    async def test_lost_command_is_repeated(self):
        await self.configure()
        self.ha.ignore = {"light.stehlampe": 1, "light.kueche": 1}
        await self.light_on()
        self.assertGreaterEqual(len([c for c in self.ha.calls if c[1] and c[0].startswith("light.")]), 2)

    async def test_lamp_that_does_not_go_off_is_left_alone_for_a_while(self):
        await self.configure()
        await self.light_on()
        lamp = next(e for e in ("light.stehlampe", "light.kueche") if self.lamp(e) == "on")
        told = lambda: self.ha.calls.count((lamp, False))
        self.ha.ignore[lamp] = 1000
        with mock.patch.object(app_module, "COOLDOWN", 4, create=True):
            await self.ha.set("input_boolean.home_ghosts", "off")
            await until(lambda: told() == 3)                     # as often as any other command
            await asyncio.sleep(3)
            self.assertEqual(told(), 3)
            await until(lambda: told() == 4)                     # still ours, so it is tried again later
            await until(lambda: told() == 6)
            await self.ha.set("input_boolean.home_ghosts", "on")
            await until(lambda: self.app.enabled)
            await self.ha.set("input_boolean.home_ghosts", "off")
            await until(lambda: told() > 6, 3)                   # somebody asks for it: at once
        self.ha.ignore.clear()
        await until(lambda: self.lamp(lamp) == "off" and not self.app.lamps.owned)

    async def test_lamp_that_says_off_although_it_shines(self):
        """Some report off for a moment too long right after they were switched on. The simulation still switches them off."""
        await self.configure()
        self.ha.bouncing = {"light.stehlampe", "light.kueche"}
        await self.light_on()
        lamp = next(iter(self.ha.shining))
        await until(lambda: self.lamp(lamp) == "off" and self.app.ha.on(lamp) is False)
        await asyncio.sleep(0.3)
        self.assertIn(lamp, self.app.lamps.owned)
        self.assertIn(lamp, self.app.live()["on"])
        self.assertTrue(self.app.engine.is_on(lamp))
        await self.ha.set("input_boolean.home_ghosts", "off")
        await until(lambda: not self.ha.shining and not self.app.lamps.owned)
        await asyncio.sleep(0.5)
        self.assertEqual(self.app.live()["on"], [])

    async def test_lamp_that_goes_away_when_it_is_switched_off(self):
        """It said off before, so nobody can see whether the command has arrived. It is told again when it is back, but not forever."""
        await self.configure()
        self.ha.bouncing = {"light.stehlampe", "light.kueche"}
        for deaf, left in ((2, 0), (9, 1)):
            self.ha.deaf = deaf
            await self.light_on()
            lamp = next(iter(self.ha.shining))
            await until(lambda: self.app.ha.on(lamp) is False)
            self.ha.calls.clear()
            await self.ha.set("input_boolean.home_ghosts", "off")
            for _ in range(min(deaf, 5)):
                await until(lambda: self.app.ha.on(lamp) is None)
                await asyncio.sleep(0.2)
                await self.ha.set(lamp, "off")
                await until(lambda: self.app.ha.on(lamp) is False)
            await until(lambda: not self.app.lamps.owned and not self.app.lamps.wanted)
            await asyncio.sleep(1)
            self.assertEqual((len(self.ha.shining), self.ha.calls.count((lamp, False))), (left, min(deaf + 1, 5)))
            self.assertEqual(self.app.live()["on"], [])
            self.ha.deaf = 0
            self.ha.shining.clear()
            self.app.lamps.ended.clear()

    async def test_lamp_that_says_off_is_switched_off_after_a_restart(self):
        await self.configure()
        self.ha.bouncing = {"light.stehlampe", "light.kueche"}
        await self.light_on()
        lamp = next(iter(self.ha.shining))
        await until(lambda: self.app.ha.on(lamp) is False)
        await self.stop()
        await self.ha.set("input_boolean.home_ghosts", "off")
        self.assertTrue(self.ha.shining)
        await self.launch()
        await until(lambda: not self.ha.shining and not self.app.lamps.owned)

    async def test_lamp_that_somebody_switches_off_at_once_is_off(self):
        """Whoever else switches it off is believed, no matter how soon."""
        await self.configure()
        await self.light_on()
        lamp = next(e for e in ("light.stehlampe", "light.kueche") if self.lamp(e) == "on")
        await self.ha.set(lamp, "off", "x", "anna")
        await until(lambda: lamp not in self.app.lamps.owned)
        self.assertNotIn(lamp, self.app.live()["on"])
        self.ha.calls.clear()
        await self.ha.set("input_boolean.home_ghosts", "off")
        await until(lambda: not self.app.enabled and not self.app.lamps.owned)
        self.assertNotIn((lamp, False), self.ha.calls)

    async def test_lamp_that_says_later_that_it_is_on(self):
        """Then nobody has switched it on by hand."""
        await self.respecting_hands()
        self.ha.bouncing = {"light.kueche"}
        self.app.lamps.set("light.kueche", True)
        await until(lambda: self.app.ha.on("light.kueche"))
        await until(lambda: self.app.ha.on("light.kueche") is False)
        with mock.patch("presence.OURS", 0):
            await self.ha.set("light.kueche", "on")
            await until(lambda: self.app.ha.on("light.kueche"))
        self.assertEqual((self.app.presence.hands, self.app.lamps.doubted), (set(), set()))
        self.assertIn("light.kueche", self.app.lamps.owned)

    async def test_lamp_check_of_a_lamp_that_says_off(self):
        """It is told again, and goes off afterwards."""
        await self.configure()
        self.ha.bouncing = {"light.stehlampe"}
        with mock.patch("lampcheck.AGAIN", 1), mock.patch("lampcheck.TIMEOUT", 6), mock.patch("lampcheck.MEASURE", (0.5, 1)), mock.patch("livetest.REPEAT", 0.5):
            self.assertEqual((await self.http.post("/api/check", json={})).status, 200)
            await until(lambda: self.app.check.result and not self.app.livetest.busy, 15)
        self.assertEqual(set(self.app.check.result["lamps"].values()), {"not_measurable"})
        self.assertEqual((self.ha.shining, self.lamp("light.kueche")), (set(), "off"))

    async def test_lamp_that_is_away_for_long_after_the_lamp_check(self):
        """It is switched off as soon as it is back, even if the app was started again in the meantime."""
        await self.configure()
        lamp, self.ha.bouncing = "light.kueche", {"light.kueche"}
        for again in (False, True):
            self.app.check.result = None
            with mock.patch("lampcheck.AGAIN", 1), mock.patch("lampcheck.TIMEOUT", 6), mock.patch("lampcheck.MEASURE", (0.5, 1)), mock.patch("livetest.REPEAT", 0.5), mock.patch("livetest.GIVE_UP", 1):
                self.assertEqual((await self.http.post("/api/check", json={})).status, 200)
                await until(lambda: self.app.ha.on(lamp))
                await until(lambda: self.app.ha.on(lamp) is False)
                await self.ha.set(lamp, "unavailable")
                await until(lambda: self.app.check.result and not self.app.livetest.busy, 15)
            self.assertEqual(self.app.check.result["lamps"], {"light.stehlampe": "not_measurable", lamp: "unavailable"})
            self.assertIn(lamp, self.app.check.problems())
            if again:
                await self.stop()
                await self.launch()
                await until(lambda: self.app.helper)
            await asyncio.sleep(1)
            self.assertEqual(self.ha.shining, {lamp})
            await self.ha.set(lamp, "off")
            await until(lambda: not self.ha.shining and not self.app.lamps.owned)

    async def test_live_test_with_a_lamp_that_says_off(self):
        await self.configure()
        self.ha.bouncing = {"light.kueche"}
        with mock.patch("livetest.PAUSE", 0.1), mock.patch("livetest.REPEAT", 0.5):
            with mock.patch("livetest.LiveTest._lamps", lambda *a: None):
                await self.live()
                await until(lambda: self.app.livetest.on)
                self.app.livetest.switch_on("light.kueche", time.time())
                await until(lambda: self.app.ha.on("light.kueche"))
                await until(lambda: self.app.ha.on("light.kueche") is False)
                self.assertTrue(self.ha.shining)
                await self.http.post("/api/preview", json={"action": "stop"})
            await until(lambda: not self.app.livetest.busy)
        self.assertEqual(self.ha.shining, set())

    async def test_browser_that_takes_nothing_does_not_stop_the_simulation(self):
        await self.configure()
        rounds, drive = [], self.app._drive
        big = {**self.app.live(), "filler": "x" * 3000000}
        with mock.patch.object(app_module, "PATIENCE", 2, create=True), mock.patch.object(self.app, "live", lambda: big), \
                mock.patch.object(self.app, "_drive", lambda now: (rounds.append(now), drive(now))), socket.socket() as stuck:
            stuck.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
            stuck.setblocking(False)
            loop = asyncio.get_running_loop()
            await loop.sock_connect(stuck, ("127.0.0.1", self.http.server.port))
            await loop.sock_sendall(stuck, b"GET /api/live HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: AAAAAAAAAAAAAAAAAAAAAA==\r\nSec-WebSocket-Version: 13\r\n\r\n")
            await until(lambda: len(self.app.clients) == 1)
            async with self.http.ws_connect("/api/live", max_msg_size=0) as other:
                for _ in range(5):                                   # the other page goes on
                    self.assertEqual((await other.receive_json(timeout=2))["filler"], big["filler"])
                await until(lambda: len(self.app.clients) == 1)
                with self.assertRaises(ConnectionError):             # is told, so it can connect again
                    while await asyncio.wait_for(loop.sock_recv(stuck, 1000000), 3):
                        pass
                    raise ConnectionResetError
            self.assertLess(max(b - a for a, b in zip(rounds, rounds[1:])), 1.6)
            await until(lambda: not self.app.clients and not self.app.sending)

    async def test_connection_is_closed_while_logging_in(self):
        """Home Assistant is shutting down, or something unforeseen happens: try again, never give up."""
        await self.configure()
        real, tried = FakeHA.websocket, []

        async def closing(ha, request):
            tried.append(1)
            if len(tried) > 2:
                return await real(ha, request)
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            if len(tried) == 2:
                await ws.send_json({"type": "auth_required"})
                await ws.receive_json()
            await ws.close()
            return ws
        await self.stop()
        await self.runner.cleanup()
        wait = asyncio.sleep
        with mock.patch.object(FakeHA, "websocket", closing), mock.patch("ha.asyncio.sleep", lambda s: wait(min(s, 0.1))):
            self.runner = await self.ha.start(PORT)
            await self.launch()
            await until(lambda: self.app.ha.connected)
            with mock.patch.object(self.app.ha, "_event", side_effect=RuntimeError("unforeseen")), self.assertLogs("ha", "ERROR"):
                await self.ha.set("sensor.x", "1")
                await until(lambda: len(tried) == 4)
            await until(lambda: self.app.ha.connected)
        self.assertFalse(self.tasks[0].done())

    async def test_change_right_after_the_connection(self):
        """What happens between the snapshot of all states and its arrival counts, not the snapshot."""
        await until(lambda: self.app.helper)
        await self.stop()
        real = FakeHA.handle

        async def handle(ha, ws, m):
            result = await real(ha, ws, m)
            if m["type"] == "get_states":
                result = json.loads(json.dumps(result))
                await ha.set("light.flur", "on")
                await ha.set("light.bad", None)
            return result
        with mock.patch.object(FakeHA, "handle", handle):
            await self.launch()
            await until(lambda: self.app.ha.connected)
        self.assertEqual((self.app.ha.on("light.flur"), "light.bad" in self.app.ha.states, self.app.ha.on("light.kueche")), (True, False, False))

    async def test_lamps_that_appear_after_the_connection(self):
        """Home Assistant has just started and loads the bridges of the lamps later."""
        await self.configure()
        await self.ha.set("input_boolean.home_ghosts", "on")
        await until(lambda: self.app.enabled)
        await self.stop()
        await self.ha.set("light.stehlampe", None)
        await self.ha.set("light.kueche", "unavailable")
        with mock.patch("random.Random.uniform", lambda s, a, b: a), mock.patch("engine.Engine._dwell", lambda *a: 9e5):
            await self.launch()
            await until(lambda: self.app.enabled and self.app.engine)
            await asyncio.sleep(3)
            for lamp in self.LAMPS:
                self.ha.states[lamp] = {"entity_id": lamp, "attributes": {}}
                await self.ha.set(lamp, "off")
            await until(lambda: "on" in [self.lamp(l) for l in self.LAMPS], 12)

    async def test_new_installation_takes_over_the_helper(self):
        await self.configure()
        await self.light_on()
        config = self.app.config
        await self.stop()
        with tempfile.TemporaryDirectory() as empty:         # e.g. moved from a local copy to the repository
            with mock.patch.object(self.dir, "name", empty):
                await self.launch()
                await until(lambda: self.app.helper and self.app.main.on)
                self.assertEqual(len(self.ha.helpers), 1)
                self.assertEqual(self.app.helper, "input_boolean.home_ghosts")
                self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
                self.assertEqual(self.app.config, config)
                await self.stop()
        await self.launch()

    async def test_helpers_with_special_letters_are_found_again(self):
        config = {**ROOMS, "zones": [{"id": "z1", "name": "Küche"}, {"id": "z2", "name": "Straße 1/Süd"}, {"id": "z3", "name": "Kuche"}]}
        ids = ["home_ghosts", "home_ghosts_kuche", "home_ghosts_strasse_1_sud", "home_ghosts_kuche_2"]
        for again in (False, True):
            if again:                                                          # the app is installed anew, the helpers are still there
                await self.stop()
                for file in os.listdir(self.dir.name):
                    os.remove(os.path.join(self.dir.name, file))
                await self.launch()
            await until(lambda: self.app.helper)
            self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
            await until(lambda: all(s.helper for s in self.app.zones.switches.values()))
            self.assertEqual([h["id"] for h in self.ha.helpers], ids)
            self.assertEqual([s.helper for s in self.app.zones.switches.values()], [f"input_boolean.{i}" for i in ids[1:]])
        made = [(await (await self.http.post("/api/lamp_switch", json={"lamp": "light.kueche"})).json())["entity"] for _ in range(3)]
        self.assertEqual((set(made), len(self.ha.helpers)), ({"input_boolean.home_ghosts_kuchenlicht"}, 5))

    async def test_lamp_that_does_not_react(self):
        await self.configure()
        self.ha.states["sensor.watt"] = {"entity_id": "sensor.watt", "state": "0.0", "attributes": {"device_class": "power", "unit_of_measurement": "W"}}
        await self.ha.set("sensor.watt", "0.0")
        await until(lambda: "sensor.watt" in self.app.ha.states)
        config = json.loads(json.dumps(self.app.config))
        for r in config["rooms"]:
            r["lamps"][0]["power"] = "sensor.watt"
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        with mock.patch("power.UNSURE", 0.5), mock.patch("power.DOUBT", 1):
            await self.light_on()
            lamp = next(e for e in ("light.stehlampe", "light.kueche") if self.ha.states[e]["state"] == "on")
            await until(lambda: lamp in self.app.power.failed)
            self.assertGreaterEqual(len([c for c in self.ha.calls if c[0] == lamp and c[1]]), 2)      # was told twice
            self.assertEqual(self.app.live()["no_reaction"][lamp], True)
            self.assertIn("no_reaction", [e["code"] for e in self.app.engine.log])
        await until(lambda: self.ha.states.get("binary_sensor.home_ghosts_no_reaction", {}).get("state") == "on")
        config = json.loads(json.dumps(self.app.config))
        config["settings"]["check_power"] = False
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        await until(lambda: not self.app.power.failed)
        await until(lambda: "binary_sensor.home_ghosts_no_reaction" not in self.ha.states)

    async def test_language(self):
        await self.configure()
        boot = await (await self.http.get("/api/bootstrap")).json()
        self.assertEqual((boot["language"], boot["config"]["settings"]["language"]), ("de", "auto"))
        self.assertIn("fr", boot["languages"])
        self.assertEqual(self.app.texts["music"], "Musik")
        boot["config"]["settings"]["language"] = "fr"
        self.assertEqual((await self.http.put("/api/config", json={"rev": boot["rev"], "config": boot["config"]})).status, 200)
        self.assertEqual(self.app.texts["music"], "Musique")
        for language in boot["languages"]:
            self.assertEqual((await self.http.get(f"/static/lang/{language}.json")).status, 200)

    async def test_restart_keeps_state_and_helper(self):
        await self.configure()
        await self.light_on()
        await self.stop()
        await self.ha.set("input_boolean.home_ghosts", "off")  # switched off while the app was down
        await self.launch()
        await until(lambda: self.app.helper and not self.app.lamps.owned)
        self.assertEqual({self.lamp("light.stehlampe"), self.lamp("light.kueche")}, {"off"})
        self.assertEqual(len(self.ha.helpers), 1)
        self.assertEqual(len(self.app.config["rooms"]), 2)

    async def test_home_assistant_still_starting(self):
        await self.stop()
        self.ha.helper_ready = False
        with mock.patch.object(app_module, "HELPER_RETRY", 0.3):
            await self.launch()
            await until(lambda: self.app.ha.connected)
            await asyncio.sleep(1)
            self.assertIsNone(self.app.helper)
            self.ha.helper_ready = True
            await until(lambda: self.app.helper)
        self.assertEqual(len(self.ha.helpers), 1)

    async def test_removed_lamp_is_switched_off(self):
        await self.configure()
        await self.light_on()
        await self.http.put("/api/config", json={"rev": self.app.rev, "config": {**ROOMS, "rooms": []}})
        await until(lambda: {self.lamp("light.stehlampe"), self.lamp("light.kueche")} == {"off"})

    async def test_preview_never_switches(self):
        await self.configure()
        self.ha.calls.clear()
        await self.http.post("/api/preview", json={"action": "start", "start": 18, "speed": 600})
        await until(lambda: self.app.preview and self.app.preview.log_count > 5)
        self.assertEqual(self.ha.calls, [])

    async def test_preview_of_a_weekday_with_special_days(self):
        """The preview of a Sunday shows a day that counts as one."""
        await self.configure()
        today = datetime.now(self.app.tz).date()
        tomorrow = today + timedelta(days=1)
        other = (tomorrow.weekday() + 3) % 7
        config = {**self.app.config, "day_as": {tomorrow.isoformat(): other}}
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        self.assertEqual(self.app._load("config.json")["day_as"], {tomorrow.isoformat(): other})
        for day, after in ((other, 1), (tomorrow.weekday(), 8), ((tomorrow.weekday() + 1) % 7, 2)):
            self.assertEqual((await self.http.post("/api/preview", json={"action": "start", "day": day, "start": 23})).status, 200)
            begin = datetime.fromtimestamp(self.app.preview.now, self.app.tz).date()
            self.assertEqual(((begin - today).days, self.app.preview.weekday(begin)), (after, day))

    async def test_bad_requests(self):
        await self.configure()
        for method, path, body, status in (
                ("PUT", "/api/config", {"rev": 0, "config": ROOMS}, 409), ("PUT", "/api/config", {"rev": self.app.rev, "config": []}, 400),
                ("PUT", "/api/config", [], 400), ("POST", "/api/switch", {"on": "yes"}, 400),
                ("POST", "/api/preview", {"action": "start", "speed": 7}, 400), ("POST", "/api/preview", {"action": "start", "start": True}, 400),
                ("POST", "/api/preview", {"action": "start", "day": 7}, 400), ("POST", "/api/preview", {"action": "start", "day": 5, "start": 18}, 200)):
            self.assertEqual((await self.http.request(method, path, json=body)).status, status, (path, body))

    async def learned(self, **more):
        now = datetime.now()
        body = {"from": (now - timedelta(days=11)).date().isoformat(), "to": now.date().isoformat(), "people": {}, **more}
        return await self.http.post("/api/learn", json=body)

    async def test_learns_from_history(self):
        await self.configure()
        cfg, midnight = normalize(ROOMS), datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        begin = midnight - timedelta(days=9)
        cfg["persons"][0].update(wake=["07:00"] * 7, sleep=["22:00"] * 7)
        for p in self.patches:            # the real daily routine
            p.stop()
        self.ha.history, _, _ = live(cfg, 9, (begin.year, begin.month, begin.day))
        self.ha.states["light.stehlampe"]["attributes"]["supported_color_modes"] = ["brightness"]
        await self.ha.set("light.stehlampe", "off")
        used = lambda *percent: {"times": 1, **{str(p): 1800 for p in percent}}
        days = {(begin + timedelta(days=n)).date().isoformat(): {"light.stehlampe": used(40)} for n in range(5)}
        days[(begin - timedelta(days=30)).date().isoformat()] = {"light.stehlampe": {"times": 9, "90": 90000}}         # not in the period
        self.app.brightness.stored = {"since": min(days), "days": days}
        for p in self.patches:
            p.start()
        await self.ha.set("person.somebody", "home")
        info = await (await self.http.get("/api/learn")).json()
        self.assertEqual((info["state"], info["backup"], len(info["trackers"])), ("idle", False, 1))
        self.assertLessEqual(abs((datetime.fromisoformat(info["oldest"]) - begin).days), 1)
        before = self.app.config
        self.assertEqual((await self.learned()).status, 200)
        self.assertEqual((await self.learned()).status, 409)
        await until(lambda: self.app.learn.state in ("done", "error"), 90)
        info = await (await self.http.get("/api/learn")).json()
        self.assertEqual((info["state"], info["error"]), ("done", None))
        self.assertIn("living", info["result"]["proposal"]["types"] | {self.app.config["rooms"][0]["type"]: 1})
        self.assertEqual(info["result"]["proposal"]["dim"], {"light.stehlampe": {"from": 40, "to": 40}})
        self.assertEqual((info["result"]["dim_unknown"], info["result"]["dim_since"]), ([], min(days)))
        self.assertEqual(self.app.config, before)                              # nothing changes before it is applied
        for body, status in (({"rev": 0, "parts": ["usage"]}, 409), ({"rev": self.app.rev, "parts": ["x"]}, 400), ({"rev": self.app.rev, "parts": []}, 400),
                             ({"rev": self.app.rev, "parts": ["usage", "stay", "times", "dim"]}, 200)):
            self.assertEqual((await self.http.post("/api/learn/apply", json=body)).status, status)
        self.assertEqual([l["dim"] for r in self.app.config["rooms"] for l in r["lamps"]], [{"from": 40, "to": 40}, None])
        self.assertNotEqual(self.app.config, before)
        self.assertEqual((await self.http.post("/api/learn/restore", json={"rev": self.app.rev})).status, 200)
        self.assertEqual(self.app.config, before)
        self.assertEqual((await self.http.post("/api/learn/restore", json={"rev": self.app.rev})).status, 409)

    async def live(self, **body):
        r = await self.http.post("/api/preview", json={"action": "start", "start": 18, "speed": 120, "live": True, **body})
        self.assertEqual(r.status, 200)

    LAMPS = ("light.stehlampe", "light.kueche")

    async def test_live_test_and_everything_as_before(self):
        await self.configure()
        await self.ha.set("light.kueche", "on")
        await self.ha.set("light.vitrine", "on")                      # not part of the setup
        same = lambda: self.app.preview and all((self.lamp(l) == "on") == self.app.preview.lamps.get(l) for l in self.LAMPS)
        with mock.patch("livetest.PAUSE", 0.1), mock.patch("livetest.REPEAT", 0.5):
            await self.live()
            await until(lambda: self.app.livetest.before.keys() == set(self.LAMPS), 60)
            for on in (True, False):                                   # both happens, and the real lamps follow
                await until(lambda: any(self.app.preview.lamps.get(l) is on for l in self.LAMPS) and same(), 30)
            self.assertTrue(self.app.live()["live"])
            self.assertIsNone(self.app.engine)
            await self.http.post("/api/preview", json={"action": "stop"})
            await until(lambda: not self.app.livetest.busy)
            await asyncio.sleep(0.5)
        self.assertEqual([self.lamp(l) for l in (*self.LAMPS, "light.vitrine")], ["off", "on", "on"])
        self.assertNotIn("live_before", self.app.state)
        self.assertEqual(self.app.lamps.owned, set())
        self.assertEqual(len(self.app.state["tests"]), 1)
        self.assertGreater(self.app.state["tests"][0][1], self.app.state["tests"][0][0])

    async def test_live_test_during_the_simulation_and_after_a_crash(self):
        await self.configure()
        await self.light_on()
        with mock.patch("livetest.PAUSE", 0.1), mock.patch("livetest.REPEAT", 0.5):
            await self.live(live=False)
            await asyncio.sleep(0.5)
            self.assertFalse(self.app.livetest.busy)
            self.assertIsNotNone(self.app.engine)
            before = {l: self.lamp(l) for l in self.LAMPS}
            await self.http.post("/api/preview", json={"action": "speed", "speed": 600, "live": True})     # joins in later
            await until(lambda: self.app.livetest.before and {l: self.lamp(l) for l in self.LAMPS} != before, 60)
            self.assertIsNone(self.app.engine)
            touched = set(self.app.livetest.before)
            await self.stop()
            with mock.patch.object(app_module.App, "_drive", lambda self, now: None):
                await self.launch()
                await until(lambda: self.app.ha.connected and not self.app.livetest.busy)
                self.assertEqual({l: self.lamp(l) for l in touched}, {l: before[l] for l in touched})

    async def test_lamps_are_still_ours_after_a_live_test(self):
        """Live test during the simulation: it is still the simulation that has switched them on, so it switches them off."""
        await self.configure()
        await self.light_on()
        lamp = next(l for l in self.LAMPS if self.lamp(l) == "on")
        with mock.patch("livetest.PAUSE", 0.1), mock.patch("livetest.REPEAT", 0.5), mock.patch("livetest.LiveTest._lamps", lambda *a: None):
            for _ in range(2):                                         # the second one begins while the first is putting things back
                await self.live()
                await until(lambda: self.app.livetest.on)
                self.app.livetest.switch_on(lamp, time.time())         # it was on
                await self.app.lamps.call(lamp, False)
                await until(lambda: lamp not in self.app.lamps.owned)
                await self.http.post("/api/preview", json={"action": "stop"})
            await until(lambda: self.lamp(lamp) == "on" and not self.app.livetest.busy)
            await self.ha.set("input_boolean.home_ghosts", "off")
            await until(lambda: self.lamp(lamp) == "off")
        self.assertFalse(self.app.state.get("was_owned"))

    async def test_lamp_that_is_away_when_the_live_test_ends(self):
        await self.configure()
        with mock.patch("livetest.PAUSE", 0.1), mock.patch("livetest.REPEAT", 0.5):
            with mock.patch("livetest.LiveTest._lamps", lambda *a: None):
                await self.live()
                await until(lambda: self.app.livetest.on)
                self.app.livetest.switch_on("light.kueche", time.time())
                await until(lambda: self.app.ha.on("light.kueche"))
                await self.ha.set("light.kueche", "unavailable")
                self.ha.calls.clear()
                await self.http.post("/api/preview", json={"action": "stop"})
            await asyncio.sleep(2)
            self.assertTrue(self.app.livetest.busy)
            self.assertEqual(self.ha.calls, [])                        # nobody would hear it
            await self.ha.set("light.kueche", "on")
            await until(lambda: self.lamp("light.kueche") == "off" and not self.app.livetest.busy)

    async def test_live_test_includes_the_modules_that_are_on(self):
        with mock.patch("shutters.elevation", lambda *a: 0), mock.patch("main.elevation", lambda *a: 0):
            await self.with_shutters(module_lamps=False)
            await until(lambda: self.app.shutters.helper)
            with mock.patch("livetest.REPEAT", 0.5):
                await self.live()
                await until(lambda: self.app.preview and self.app.preview.shutters.covers.get("cover.living") == 100, 30)
                await asyncio.sleep(0.5)
                self.assertEqual(self.moved(), [])                     # the module is off
                await self.http.post("/api/preview", json={"action": "stop"})
                await self.http.post("/api/switch", json={"on": True, "part": "shutters"})
                await self.live()
                await until(lambda: {self.lamp("cover.living"), self.lamp("cover.kitchen")} == {"closed"}, 30)
                await self.http.post("/api/preview", json={"action": "stop"})
                await until(lambda: {self.lamp("cover.living"), self.lamp("cover.kitchen")} == {"open"})
        self.assertEqual(self.lamp("cover.garage"), "open")
        self.assertEqual({c for c in self.ha.calls if c[0].startswith("light.")}, set())

    async def test_live_music(self):
        with mock.patch("random.Random.uniform", lambda s, a, b: a), mock.patch("livetest.LISTEN", 0.2), mock.patch("speakers.AGAIN", 0.2):
            await self.with_music(module_lamps=False)
            await until(lambda: self.app.music.helper)
            await self.http.post("/api/switch", json={"on": True, "part": "music"})
            with mock.patch("livetest.quiet", lambda *a: True):
                await self.live(speed=30)
                await until(lambda: self.app.preview and self.app.preview.music.speakers.wanted, 30)
                await asyncio.sleep(0.5)
                self.assertEqual(self.ha.played, [])                   # it is night outside of the preview
            await until(lambda: any(p[1] in ("play_media", "select_source") for p in self.ha.played), 40)
            await self.http.post("/api/preview", json={"action": "stop"})
            await until(lambda: not self.app.speakers.owned, 20)
        self.assertEqual([self.ha.states[f"media_player.{n}"]["state"] for n in ("wohnzimmer", "kueche")], ["idle", "off"])

    async def test_main_switch_follows_other_entities(self):
        await self.ha.set("person.one", "home")
        await self.ha.set("input_boolean.holiday", "on")
        await self.configure()
        found = {e["entity_id"]: e for e in await (await self.http.get("/api/entities")).json()}
        self.assertEqual((found["person.one"]["options"], found["person.one"]["state"]), (["home", "not_home"], "home"))
        self.assertNotIn("input_boolean.home_ghosts", found)
        rule = {"type": "and", "items": [{"entity": "person.one", "op": "not", "value": "home"}, {"type": "or", "items": [{"entity": "input_boolean.holiday", "op": "is", "value": "on"}]}]}
        with mock.patch("follow.SETTLE", 0.2):
            await self.http.put("/api/config", json={"rev": self.app.rev, "config": {**self.app.config, "follow": {"on": True, "rule": rule}}})
            await until(lambda: self.app.state.get("followed") is False)
            self.assertEqual(self.app.live()["follow"], {"result": False, "parts": {"0": False, "1.0": True, "1": True, "": False}})
            await self.ha.set("person.one", "not_home")
            await until(lambda: self.lamp("input_boolean.home_ghosts") == "on" and self.app.enabled)
            await self.ha.set("input_boolean.holiday", "off")
            await until(lambda: self.lamp("input_boolean.home_ghosts") == "off" and not self.app.enabled)

    async def test_modules_that_ran_alone_go_on(self):
        await self.with_shutters()
        await until(lambda: self.app.shutters.helper)
        await self.ha.set("input_boolean.home_ghosts_shutters", "on")
        await until(lambda: self.app.shutters.on)
        await self.stop()
        state = app_module.json.loads((self.app.data / "state.json").read_text())
        del state["main_switch"]                                      # as version 0.15 left it
        (self.app.data / "state.json").write_text(app_module.json.dumps(state))
        await self.launch()
        await until(lambda: self.lamp("input_boolean.home_ghosts") == "on" and self.app.helper)
        self.assertTrue(self.app.moving)
        self.assertFalse(self.app.enabled)

    async def test_learning_can_fail_and_be_cancelled(self):
        await self.configure()
        await self.learned()
        await until(lambda: self.app.learn.state == "error", 30)
        self.assertEqual(self.app.learn.error, "no_data")
        for bad in ({"from": "x"}, {"from": "2020-01-01"}, {"people": {"p": "light.x"}}, {"people": {"zz": "person.x"}}):
            self.assertEqual((await self.learned(**bad)).status, 400, bad)
        await self.learned()
        self.assertEqual((await (await self.http.delete("/api/learn")).json())["state"], "idle")
        self.assertTrue(self.app.learn.task.done())

    async def with_shutters(self, **settings):
        rooms = [{**ROOMS["rooms"][0], "covers": ["cover.living"]}, {**ROOMS["rooms"][1], "covers": ["cover.kitchen", "cover.garage"]}]
        for cover, kind in (("living", "shutter"), ("kitchen", None), ("garage", "garage"), ("car", "window")):
            await self.ha.set(f"cover.{cover}", "open")
            self.ha.states[f"cover.{cover}"]["attributes"] = {"device_class": kind} if kind else {}
            await self.ha.set(f"cover.{cover}", "open")
        await until(lambda: self.app.helper)
        body = {**ROOMS, "rooms": rooms, "settings": {"shutter_delay": 0, "shutter_sun": 20 if settings.pop("evening", True) else -18, **settings}}
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": body})).status, 200)
        self.ha.calls.clear()

    def moved(self):
        return [c for c in self.ha.calls if c[0].startswith("cover.")]

    async def test_shutters_have_their_own_switch(self):
        with mock.patch("shutters.elevation", lambda *a: 0):
            await self.with_shutters(module_lamps=False)
            await until(lambda: self.app.shutters.helper)
            self.assertEqual({h["name"] for h in self.ha.helpers}, {"Anwesenheitssimulation", "Anwesenheitssimulation Rollläden"})
            await asyncio.sleep(1)
            self.assertEqual(self.ha.calls, [])
            await self.ha.set("input_boolean.home_ghosts_shutters", "on")
            await asyncio.sleep(1)
            self.assertEqual(self.ha.calls, [])                       # a module alone does nothing
            await self.ha.set("input_boolean.home_ghosts", "on")
            await until(lambda: len(self.moved()) >= 2, 100)
            await asyncio.sleep(1)
        self.assertEqual(set(self.moved()), {("cover.living", False), ("cover.kitchen", False)})      # never the garage
        self.assertFalse(self.app.enabled)
        self.assertEqual([c for c in self.ha.calls if c[0].startswith("light.")], [])                 # no light without the other switch
        boot = await (await self.http.get("/api/bootstrap")).json()
        offered = {c["entity_id"] for c in boot["covers"]}
        self.assertTrue({"cover.living", "cover.kitchen"} <= offered and not offered & {"cover.garage", "cover.car"})
        self.assertEqual(boot["live"]["closed"], {"cover.living": 100, "cover.kitchen": 100, "cover.garage": None})
        r = await self.http.post("/api/switch", json={"on": False, "part": "shutters"})
        self.assertEqual(r.status, 200)
        await until(lambda: self.app.engine is None)
        self.assertEqual(self.ha.states["cover.living"]["state"], "closed")                           # stays as it is

    async def test_shutters_can_be_closed_partly(self):
        with mock.patch("shutters.elevation", lambda *a: 0):
            await self.with_shutters(module_lamps=False, shutter_full_percent=0, shutter_partial_from=70, shutter_partial_to=80)
            self.ha.states["cover.living"]["attributes"]["supported_features"] = 15           # the kitchen cannot stop on the way
            await self.ha.set("cover.living", "open")
            self.assertIsNone(self.app.shutters.helper)                    # switched on before there is a helper
            await self.http.post("/api/switch", json={"on": True, "part": "shutters"})
            await self.http.post("/api/switch", json={"on": True})
            await until(lambda: self.app.shutters.helper)
            await until(lambda: self.ha.states[self.app.shutters.helper]["state"] == "on")
            await until(lambda: len(self.moved()) >= 2, 100)
            await asyncio.sleep(1.5)
        moved = dict(self.moved())
        self.assertEqual(len(self.moved()), 2)
        self.assertTrue(20 <= moved["cover.living"] <= 30, moved)          # Home Assistant: percent open
        self.assertIs(moved["cover.kitchen"], False)
        self.assertEqual(self.app.live()["closed"]["cover.living"], 100 - moved["cover.living"])
        self.assertEqual(self.app.covers.wanted, {})                       # arrived, no second command

    async def test_no_light_behind_closed_shutters(self):
        await self.with_shutters(shutter_drive=False)
        await self.light_on()
        room = next(l for l in ("light.stehlampe", "light.kueche") if self.lamp(l) == "on")
        cover = {"light.stehlampe": "cover.living", "light.kueche": "cover.kitchen"}[room]
        if cover == "cover.kitchen":
            cfg = {**self.app.config, "rooms": [{**r, "covers": [c for c in r["covers"] if c != "cover.garage"]} for r in self.app.config["rooms"]]}
            await self.http.put("/api/config", json={"rev": self.app.rev, "config": cfg})
        await self.ha.set(cover, "closed")
        await asyncio.sleep(1.5)
        self.assertEqual(self.lamp(room), "on")               # the module is off
        await self.http.post("/api/switch", json={"on": True, "part": "shutters"})
        await until(lambda: self.lamp(room) == "off")
        self.assertEqual(self.moved(), [])

    async def test_automation_that_interferes_is_paused(self):
        for a in ("off", "button", "always", "storm"):
            await self.ha.set(f"automation.{a}", "on")
        await self.configure()
        state = lambda a: self.ha.states[f"automation.{a}"]["state"]
        cfg = {**self.app.config, "settings": {"pause_automations": True}, "automations": {"automation.always": "always"}}
        await self.http.put("/api/config", json={"rev": self.app.rev, "config": cfg})
        await asyncio.sleep(1.2)
        self.assertEqual(state("always"), "on")               # only while the simulation is running
        await self.light_on()
        lamp = next(l for l in ("light.stehlampe", "light.kueche") if self.lamp(l) == "on")
        await until(lambda: state("always") == "off")
        await asyncio.sleep(0.5)
        await self.ha.trigger("automation.button", "event 'homematic.keypress'", "c1")
        await self.ha.set(lamp, "off", "c1")
        await asyncio.sleep(0.5)
        self.assertEqual(state("button"), "on")               # somebody is really there
        await self.ha.set(lamp, "on")
        self.app.lamps.owned.add(lamp)
        await self.ha.trigger("automation.off", "time", "c2")
        await self.ha.set(lamp, "off", "c2")
        await until(lambda: state("off") == "off")
        self.assertEqual(state("storm"), "on")
        found = {a["entity_id"]: a for a in (await (await self.http.get("/api/automations")).json())["automations"]}
        self.assertEqual((found["automation.off"]["paused"], found["automation.button"]["seen"]), (True, "hand"))
        self.assertEqual(self.app._load("state.json")["paused"], ["automation.always", "automation.off"])
        await self.ha.set("automation.off", "on")             # switched on again by hand: left alone
        await until(lambda: "automation.off" not in self.app.guard.paused)
        with mock.patch("guard.SETTLE", 0.1):
            await self.http.post("/api/switch", json={"on": False})
            await until(lambda: state("always") == "on" and not self.app.guard.paused)

    async def test_chosen_automations_are_off_during_the_simulation(self):
        off = {"action": "light.turn_off", "target": {"entity_id": ["light.stehlampe", "light.kueche"]}}
        self.ha.configs = {
            "automation.timer": {"triggers": [{"trigger": "time", "at": "22:00"}], "actions": [{"action": "script.dark"}]}, "script.dark": {"sequence": [off]},
            "automation.wall": {"triggers": [{"trigger": "event", "event_type": "zha_event"}], "actions": [off]},
            "automation.vacation": {"triggers": [{"trigger": "time", "at": "18:00"}], "actions": [off, {"action": "input_boolean.turn_on", "target": {"entity_id": "input_boolean.home_ghosts"}}]},
            "automation.mail": {"triggers": [{"trigger": "time", "at": "18:00"}], "actions": [{"action": "notify.phone"}]}}
        for a in self.ha.configs:
            await self.ha.set(a, "on")
        await self.configure()
        found = await (await self.http.get("/api/automations")).json()
        items = {a["entity_id"]: a for a in found["automations"]}
        self.assertEqual(len(items), 4)
        self.assertGreaterEqual(items["automation.timer"]["score"], found["recommended"])
        self.assertEqual(items["automation.timer"]["entities"], ["light.kueche", "light.stehlampe"])
        self.assertLess(items["automation.wall"]["score"], 30)
        self.assertEqual((items["automation.mail"]["score"], items["automation.vacation"]["locked"]), (0, True))
        state = lambda a: self.ha.states[f"automation.{a}"]["state"]
        chosen = {f"automation.{a}": "always" for a in ("timer", "vacation", "mail")}
        await self.http.put("/api/config", json={"rev": self.app.rev, "config": {**self.app.config, "automations": chosen}})      # without catching others
        await self.light_on()
        await until(lambda: state("timer") == "off" and state("mail") == "off")
        lamp = next(l for l in ("light.stehlampe", "light.kueche") if self.lamp(l) == "on")
        await self.ha.trigger("automation.wall", "time", "c9")
        await self.ha.set(lamp, "off", "c9")
        await asyncio.sleep(1.2)
        self.assertEqual((state("wall"), state("vacation")), ("on", "on"))       # not chosen; and the one that ends the simulation
        with mock.patch("guard.SETTLE", 0.1):
            del chosen["automation.mail"]
            await self.http.put("/api/config", json={"rev": self.app.rev, "config": {**self.app.config, "automations": chosen}})
            await until(lambda: state("mail") == "on")                             # at once, not only at the end
            self.assertEqual(state("timer"), "off")
            await self.http.post("/api/switch", json={"on": False})
            await until(lambda: state("timer") == "on" and not self.app.guard.paused)

    async def test_strange_automation_does_not_prevent_the_pause(self):
        await self.configure()
        for name in ("x", "strange"):
            await self.ha.set(f"automation.{name}", "on")
        self.ha.configs["automation.strange"] = {"triggers": [], "actions": [{"action": "scene.apply", "data": "{{ {'entities': {}} }}"}]}
        config = {**json.loads(json.dumps(self.app.config)), "automations": {"automation.x": "always"}}
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        self.assertEqual((await self.http.get("/api/automations")).status, 200)
        await self.ha.set("input_boolean.home_ghosts", "on")
        await until(lambda: self.lamp("automation.x") == "off")

    async def test_paused_automation_is_switched_on_by_hand_after_a_restart(self):
        await self.configure()
        await self.ha.set("automation.x", "on")
        config = {**json.loads(json.dumps(self.app.config)), "automations": {"automation.x": "always"}}
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)
        await self.ha.set("input_boolean.home_ghosts", "on")
        await until(lambda: self.lamp("automation.x") == "off")
        await self.stop()
        await self.launch()
        await until(lambda: self.app.guard.running and self.app.guard.ready)
        await self.ha.set("automation.x", "on", user="anna")
        await asyncio.sleep(1.5)
        self.assertEqual((self.lamp("automation.x"), self.app.guard.exempt, self.app.guard.paused), ("on", {"automation.x"}, set()))

    async def test_lamp_that_does_not_say_who_switched_it(self):
        await self.ha.set("automation.zone", "on")
        await self.ha.set("automation.other", "on")
        self.ha.related = {"light.stehlampe": ["automation.zone"], "light.kueche": ["automation.zone"]}
        await self.configure()
        await self.http.put("/api/config", json={"rev": self.app.rev, "config": {**self.app.config, "settings": {"pause_automations": True}}})
        await self.light_on()
        await until(lambda: self.app.guard.related)
        lamp = next(l for l in ("light.stehlampe", "light.kueche") if self.lamp(l) == "on")
        await asyncio.sleep(0.5)
        await self.ha.trigger("automation.zone", "time", "c1")
        await self.ha.trigger("automation.other", "time", "c2")
        await self.ha.set(lamp, "off", "c3")
        await until(lambda: self.ha.states["automation.zone"]["state"] == "off")
        self.assertEqual(self.ha.states["automation.other"]["state"], "on")
        await until(lambda: self.lamp(lamp) == "on" or self.app.engine.log_count > 3, 60)       # and there is light again

    async def test_automations_resume_after_a_crash_or_stop(self):
        await self.ha.set("automation.x", "off")
        await self.stop()
        self.app.guard.paused.add("automation.x")
        self.app.guard._save()
        await self.launch()                                   # the simulation is off now
        await until(lambda: self.ha.states["automation.x"]["state"] == "on")
        await self.ha.set("automation.x", "off")
        self.app.guard.paused.add("automation.x")
        await self.app.guard.stop()
        self.assertEqual(self.ha.states["automation.x"]["state"], "on")

    async def test_automation_that_cannot_be_resumed_is_not_forgotten(self):
        """The app is stopped while Home Assistant is shutting down as well: only some commands get through."""
        everything = {f"automation.{x}" for x in "abc"}
        for failing in sorted(everything):
            with self.subTest(failing=failing):
                for automation in everything:
                    await self.ha.set(automation, "off")
                await until(lambda: all(self.app.ha.on(a) is False for a in everything))
                guard, handle = self.app.guard, self.ha.handle
                guard.paused |= everything
                guard.look()

                async def refuse(ws, m):
                    if m["type"] == "call_service" and m["target"]["entity_id"] == failing:
                        await asyncio.sleep(0.3)
                        raise KeyError(failing)
                    return await handle(ws, m)
                with mock.patch.object(guard, "check", lambda now: None), mock.patch.object(self.ha, "handle", refuse):
                    await guard.stop()
                    self.assertEqual({a for a in everything if self.ha.states[a]["state"] == "on"}, everything - {failing})
                    self.assertEqual(self.app.state["paused"], [failing])
                await self.stop()
                await self.launch()                           # the next start makes up for it
                await until(lambda: self.ha.states[failing]["state"] == "on" and not self.app.guard.paused)

    JAZZ = {"name": "Jazz", "type": "music", "id": "pl/2"}

    async def with_music(self, **settings):
        """Somebody stays in each room; music starts at once."""
        await until(lambda: self.app.helper)
        rooms = [{**ROOMS["rooms"][0], "speaker": "media_player.wohnzimmer", "music": [self.JAZZ], "volume": 30}, {**ROOMS["rooms"][1], "speaker": "media_player.kueche", "music": [{"name": "Tuner", "type": "source", "id": "Tuner"}]}]
        body = {**ROOMS, "rooms": rooms, "settings": {"music_percent": 100, "music_min_stay": 0, "music_quiet_from": "00:00", "music_quiet_to": "00:00", **settings}}
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": body})).status, 200)

    async def play(self):
        """The engine is left out: what matters here is how the speaker is treated."""
        speakers = self.app.speakers
        self.assertTrue(speakers.play("media_player.wohnzimmer", self.JAZZ, 30, True))
        await until(lambda: self.ha.states["media_player.wohnzimmer"]["state"] == "playing")
        await asyncio.sleep(0.2)
        return speakers

    async def test_music_has_its_own_switch_and_leaves_no_trace(self):
        with mock.patch("random.Random.uniform", lambda s, a, b: a):
            await self.with_music(module_lamps=False)
            await until(lambda: self.app.music.helper)
            await asyncio.sleep(0.5)
            self.assertEqual(self.ha.played, [])
            await self.ha.set("input_boolean.home_ghosts_music", "on")
            await self.ha.set("input_boolean.home_ghosts", "on")
            await until(lambda: any(p[1] in ("play_media", "select_source") for p in self.ha.played), 40)
        await asyncio.sleep(0.3)
        self.assertEqual([c for c in self.ha.calls if c[0].startswith("light.")], [])
        live = self.app.live()["music"]
        self.assertTrue(live["on"] and set(live["playing"].values()) <= {"Jazz", "Tuner"} and live["playing"])
        self.assertEqual((await self.http.post("/api/switch", json={"on": False, "part": "music"})).status, 200)
        with mock.patch("speakers.AGAIN", 0.2):
            await until(lambda: not self.app.speakers.owned, 30)
        for name, state in (("wohnzimmer", "idle"), ("kueche", "off")):
            now = self.ha.states[f"media_player.{name}"]
            self.assertEqual((now["state"], now["attributes"]["volume_level"], now["attributes"].get("shuffle")), (state, 0.5, False if name == "wohnzimmer" else None), name)

    async def test_music_ends_with_the_simulation(self):
        """Lamps and music together: also if the switch went off while Home Assistant was away."""
        speaker = "media_player.wohnzimmer"
        with mock.patch("speakers.AGAIN", 0.2):
            await self.with_music()
            await until(lambda: self.app.music.helper)
            for away in (False, True):
                await self.ha.set("input_boolean.home_ghosts", "on")
                await until(lambda: self.app.engine and not self.app.speakers.owned)
                await self.play()
                if away:
                    self.ha.states["input_boolean.home_ghosts"]["state"] = "off"
                    for ws in {ws for ws, _ in self.ha.clients}:
                        await ws.close()
                else:
                    await self.ha.set("input_boolean.home_ghosts", "off")
                await until(lambda: self.ha.states[speaker]["state"] == "idle" and self.ha.states[speaker]["attributes"]["volume_level"] == 0.5 and not self.app.speakers.owned)

    async def test_nothing_is_stored_while_nothing_happens(self):
        await self.configure()
        await self.light_on()
        await asyncio.sleep(1)
        with mock.patch.object(self.app, "_store") as store, mock.patch("engine.Engine.step", lambda *a: None):
            for i in range(20):
                await self.ha.set("sensor.other", str(i))
                await asyncio.sleep(0.05)
            await asyncio.sleep(1)
        self.assertEqual(store.call_count, 0)

    async def test_speaker_is_given_back(self):
        await self.with_music()
        with mock.patch("speakers.AGAIN", 0.2):
            speakers = await self.play()
            self.assertEqual(self.ha.played, [("wohnzimmer", "volume_set", 0.3), ("wohnzimmer", "shuffle_set", True), ("wohnzimmer", "play_media", "pl/2", "music")])
            self.assertEqual(self.app._load("state.json")["speakers"], {"media_player.wohnzimmer": {"volume": 0.5, "shuffle": False, "off": False}})
            self.assertEqual(speakers.status("media_player.wohnzimmer"), "on")
            await self.ha.set("media_player.wohnzimmer", "paused")            # e.g. for an announcement
            await asyncio.sleep(0.2)
            self.assertEqual(speakers.status("media_player.wohnzimmer"), "on")
            await self.ha.set("media_player.wohnzimmer", "playing")
            speakers.stop("media_player.wohnzimmer")
            await until(lambda: not speakers.owned)
            self.assertEqual(self.ha.played[3:], [("wohnzimmer", "media_stop"), ("wohnzimmer", "volume_set", 0.5), ("wohnzimmer", "shuffle_set", False)])

    async def test_music_of_others_is_left_alone(self):
        await self.with_music()
        speaker = "media_player.wohnzimmer"
        for state in ("playing", "paused", "unavailable"):
            await self.ha.set(speaker, state)
            self.ha.states[speaker]["last_changed"] = datetime.now(timezone.utc).isoformat()
            await self.ha.set(speaker, state)
            await asyncio.sleep(0.2)
            self.assertFalse(self.app.speakers.play(speaker, self.JAZZ, 30, True), state)
        await self.ha.set(speaker, "idle")
        await asyncio.sleep(0.2)
        speakers = await self.play()
        done = len(self.ha.played)
        await self.ha.set(speaker, "playing", user="someone")                    # somebody puts on something else
        await until(lambda: speakers.status(speaker) == "lost")
        speakers.stop(speaker)
        await asyncio.sleep(1.5)
        self.assertEqual((self.ha.played[done:], speakers.owned, self.ha.states[speaker]["state"]), ([], {}, "playing"))

    async def test_speaker_the_app_has_paused_itself_is_free(self):
        """Some report paused after they were stopped. That is no reason to wait, unless it was somebody else."""
        await self.with_music()
        speaker, self.ha.stopped = "media_player.wohnzimmer", "paused"
        with mock.patch("speakers.AGAIN", 0.2):
            for _ in range(2):
                speakers = await self.play()
                speakers.stop(speaker)
                await until(lambda: not speakers.owned)
                self.assertEqual(self.app.ha.states[speaker]["state"], "paused")
            await self.ha.set(speaker, "playing", user="someone")
            await self.ha.set(speaker, "paused", user="someone")
            await until(lambda: self.app.ha.states[speaker]["context"]["user_id"] == "someone" and self.app.ha.states[speaker]["state"] == "paused")
            self.assertFalse(speakers.play(speaker, self.JAZZ, 30, True))
            await self.ha.set(speaker, "idle")
            await until(lambda: self.app.ha.states[speaker]["state"] == "idle")
            await self.play()
            await self.ha.set(speaker, "paused")                               # at the speaker itself, during our music
            await until(lambda: self.app.ha.states[speaker]["state"] == "paused")
            speakers.stop(speaker)
            await until(lambda: not speakers.owned)
            self.assertFalse(speakers.play(speaker, self.JAZZ, 30, True))

    async def test_teasing_the_ghosts(self):
        """Lamps, shutters and music by hand while the simulation is running."""
        await until(lambda: self.app.helper)
        config = json.loads(json.dumps(ROOMS))
        config["rooms"][0].update(covers=["cover.wohnzimmer"], speaker="media_player.wohnzimmer", music=[self.JAZZ, {"name": "Radio", "type": "music", "id": "radio/1"}], presence=["binary_sensor.w"])
        config["rooms"][1]["lamps"].append({"entity_id": "light.vitrine", "chance": 0})
        config["cover_options"] = {"cover.wohnzimmer": {"blockers": [{"entity": "binary_sensor.door"}]}}
        config["settings"] = {"music_percent": 0, "music_quiet_from": "00:00", "music_quiet_to": "00:00", "forget_minutes": 600}
        await self.ha.set("binary_sensor.w", "off")
        await self.ha.set("binary_sensor.door", "off")
        self.assertEqual((await self.http.put("/api/config", json={"rev": self.app.rev, "config": config})).status, 200)

        async def tease(result=200, **body):
            r = await self.http.post("/api/meddle", json=body)
            answer = await r.json() if r.status != 400 else {}
            self.assertEqual((r.status, answer.get("error")), (result, None) if isinstance(result, int) else (409, result), body)
            return answer
        lamp, speaker, cover = "light.vitrine", "media_player.wohnzimmer", "cover.wohnzimmer"
        self.assertIsNone(self.app.live()["meddle"])
        await tease("off", entity=lamp, on=True)
        await self.ha.set("input_boolean.home_ghosts", "on")
        await until(lambda: self.app.engine)
        await tease("part", entity=cover, closed=100)                                      # the module is off
        await tease("part", entity=speaker, source=self.JAZZ)
        for bad in ({}, {"entity": 5}, {"entity": "light.bad", "on": True}, {"entity": "sensor.lux", "on": True}, {"entity": lamp}, {"entity": lamp, "on": 1}):
            await tease(400, **bad)
        # A lamp: on, remembered as ours, and off again.
        await tease(entity=lamp, on=True)
        await until(lambda: self.lamp(lamp) == "on" and lamp in self.app.lamps.owned and lamp not in self.app.lamps.wanted)
        await tease(entity=lamp, on=False)
        await until(lambda: self.lamp(lamp) == "off" and lamp not in self.app.lamps.owned)
        await tease(entity=lamp, on=True)
        await until(lambda: self.lamp(lamp) == "on")
        # A shutter: anywhere, but not in front of an open door.
        await until(lambda: self.app.shutters.helper and self.app.music.helper)
        for part in ("shutters", "music"):
            await self.http.post("/api/switch", json={"on": True, "part": part})
        await until(lambda: (self.app.live()["meddle"] or {}).get("shutters") and self.app.live()["meddle"]["music"])
        for bad in ({"closed": 101}, {"closed": True}, {}):
            await tease(400, entity=cover, **bad)
        await tease(entity=cover, closed=40)
        await until(lambda: self.ha.states[cover]["attributes"]["current_position"] == 60)
        await self.ha.set("binary_sensor.door", "on")
        await until(lambda: self.app.covers.limit(cover)[0] == 0)
        self.assertEqual((await tease("blocked", entity=cover, closed=80))["what"], "binary_sensor.door")
        await tease(entity=cover, closed=0)
        await until(lambda: self.ha.states[cover]["attributes"]["current_position"] == 100)
        # Music: on, something else, louder, off, and on again at once.
        playing, loud = lambda: self.app.live()["music"]["playing"], lambda: self.ha.states[speaker]["attributes"]["volume_level"]
        await tease(400, entity=speaker, source={"name": "x", "type": "music", "id": "x"})
        await tease(entity=speaker, source=self.JAZZ)
        await until(lambda: self.ha.states[speaker]["state"] == "playing" and playing() == {"a": "Jazz"})
        await tease(entity=speaker, source=config["rooms"][0]["music"][1])
        await until(lambda: self.ha.played[-1] == ("wohnzimmer", "play_media", "radio/1", "music") and playing() == {"a": "Radio"})
        await tease(400, entity=speaker, volume=0)
        await tease(entity=speaker, volume=70)
        await until(lambda: loud() == 0.7)
        self.assertEqual(self.app.live()["meddle"]["volume"], {"a": 70})
        await tease(entity=speaker, source=None)
        await until(lambda: self.ha.states[speaker]["state"] == "idle" and loud() == 0.5)
        await until(lambda: self.app.speakers.stopping[speaker][0])
        await tease(entity=speaker, source=self.JAZZ)
        await until(lambda: self.ha.states[speaker]["state"] == "playing")
        await asyncio.sleep(1.5)
        self.assertEqual((self.ha.states[speaker]["state"], self.app.speakers.stopping), ("playing", {}))
        # Not where real people are, nor in quiet hours.
        self.app.config["settings"].update(presence_hold=0)
        await self.ha.set("binary_sensor.w", "on")
        await until(lambda: "a" in self.app.presence.rooms and self.app.engine.occupied)
        await tease("occupied", entity="light.stehlampe", on=True)
        self.assertNotIn("a", self.app.live()["meddle"]["rooms"])
        await self.ha.set("binary_sensor.w", "off")
        await until(lambda: "a" in (self.app.live()["meddle"] or {}).get("rooms", ()))
        with mock.patch("music.quiet", lambda *a: True):
            await tease("quiet", entity=speaker, source=self.JAZZ)
        # Everything is given back at the end.
        await self.ha.set("input_boolean.home_ghosts", "off")
        with mock.patch("speakers.AGAIN", 0.2):
            await until(lambda: not self.app.lamps.owned and not self.app.speakers.owned, 30)
        self.assertEqual((self.lamp(lamp), self.ha.states[speaker]["state"], loud()), ("off", "idle", 0.5))

    async def test_teasing_the_ghosts_of_the_preview(self):
        """Nothing real is switched, even if the simulation is running as well."""
        await self.configure()
        await self.light_on()
        self.assertEqual((await self.http.post("/api/preview", json={"action": "start", "start": 12, "speed": 1})).status, 200)
        self.ha.calls.clear()
        before = "light.kueche" in self.app.live()["on"]
        self.assertEqual((await self.http.post("/api/meddle", json={"entity": "light.kueche", "on": not before})).status, 200)
        self.assertEqual("light.kueche" in self.app.live()["on"], not before)
        await asyncio.sleep(0.5)
        self.assertEqual([c for c in self.ha.calls if c[0] == "light.kueche"], [])

    async def test_end_of_music(self):
        await self.with_music()
        speaker = "media_player.wohnzimmer"
        speakers = await self.play()
        real = time.time
        self.ha.states[speaker]["attributes"].update(media_duration=200, media_position=195)
        await self.ha.set(speaker, "playing")
        await self.ha.set(speaker, "idle")
        await until(lambda: speakers.active[speaker]["gone"])
        with mock.patch("speakers.time.time", lambda: real() + 5):
            self.assertEqual(speakers.status(speaker), "ended")
            self.assertTrue(speakers.play(speaker, self.JAZZ, 30, True))
        await until(lambda: self.ha.states[speaker]["state"] == "playing")
        self.ha.states[speaker]["attributes"].update(media_position=20)
        await self.ha.set(speaker, "playing")
        await self.ha.set(speaker, "idle")                                    # in the middle: somebody does not want it
        await until(lambda: speakers.active[speaker]["gone"])
        with mock.patch("speakers.time.time", lambda: real() + 5):
            self.assertEqual(speakers.status(speaker), "lost")

    async def test_something_else_changes_during_the_music(self):
        """A new volume, for example. The position of the piece is still the one from its start."""
        await self.with_music()
        speaker, real = "media_player.wohnzimmer", time.time
        speakers = await self.play()
        for passed, result in ((190, "ended"), (100, "lost")):                # over, or stopped in the middle
            start = datetime.fromtimestamp(real() - passed, timezone.utc).isoformat()
            self.ha.states[speaker]["attributes"].update(media_duration=200, media_position=0, media_position_updated_at=start)
            await self.ha.set(speaker, "playing")
            self.ha.states[speaker]["attributes"]["volume_level"] = 0.35
            await self.ha.set(speaker, "playing")
            await self.ha.set(speaker, "idle")
            await until(lambda: speakers.active[speaker]["gone"])
            with mock.patch("speakers.time.time", lambda: real() + 5):
                self.assertEqual(speakers.status(speaker), result)
                if result == "ended":
                    self.assertTrue(speakers.play(speaker, self.JAZZ, 30, True))
            if result == "ended":
                await until(lambda: self.ha.states[speaker]["state"] == "playing" and not speakers.active[speaker]["gone"])

    async def test_slow_speaker_does_not_go_on_forever(self):
        await self.with_music()
        self.ha.slow, speaker = 1.5, "media_player.wohnzimmer"
        stops = lambda: self.ha.played.count(("wohnzimmer", "media_stop"))
        with mock.patch("speakers.AGAIN", 0.3), mock.patch("speakers.STARTING", 5):
            self.app.speakers.play(speaker, self.JAZZ, 30, True)
            await until(lambda: ("wohnzimmer", "play_media", "pl/2", "music") in self.ha.played)
            self.app.speakers.stop(speaker)                                   # before it is heard
            await until(lambda: stops() == 1)
            await until(lambda: stops() == 2 and self.ha.states[speaker]["state"] == "idle" and not self.app.speakers.owned)

    async def test_music_stops_after_a_crash_and_with_the_app(self):
        await self.with_music()
        await self.play()
        await self.stop()                                                     # crash: nothing is tidied up
        await self.launch()
        await until(lambda: self.ha.states["media_player.wohnzimmer"]["state"] == "idle")
        with mock.patch("speakers.AGAIN", 0.1):
            await until(lambda: not self.app.speakers.owned, 20)
        await self.play()
        await self.app.speakers.shut_down()
        self.assertEqual((self.ha.states["media_player.wohnzimmer"]["state"], self.ha.states["media_player.wohnzimmer"]["attributes"]["volume_level"]), ("idle", 0.5))

    async def test_choosing_and_trying_music(self):
        await self.with_music()
        browse = lambda **q: self.http.get("/api/music/browse", params=q)
        top = await (await browse(entity="media_player.wohnzimmer")).json()
        self.assertEqual([i["name"] for i in top["items"]], ["Playlists", "Radio"])       # no speech, cameras ...
        inside = await (await browse(entity="media_player.wohnzimmer", type="lib", id="playlists")).json()
        self.assertEqual([(i["name"], i["play"]) for i in inside["items"]], [("Abendessen", True), ("Jazz", True)])
        self.assertEqual([(i["kind"], i["image"]) for i in inside["items"]], [("playlist", "https://example.org/dinner.png"), ("playlist", "/api/brands/integration/jazz/logo.png?authSig=x")])
        tracks = await (await browse(entity="media_player.wohnzimmer", type="music", id="pl/2")).json()
        self.assertEqual([i["image"] for i in tracks["items"]], ["/api/media_player_proxy/x?token=1", None])
        self.assertIsNone((await (await browse(entity="media_player.wohnzimmer", type="lib", id="radio")).json())["items"][0]["image"])       # no other kinds of addresses
        search = lambda **q: self.http.get("/api/music/search", params=q)
        self.assertEqual([i["name"] for i in (await (await search(entity="media_player.wohnzimmer", query="jaz")).json())["items"]], ["Jazz"])
        for bad in ({"entity": "media_player.wohnzimmer", "query": " "}, {"entity": "media_player.kueche", "query": "x"}, {"entity": "light.kueche", "query": "x"}):
            self.assertEqual((await search(**bad)).status, 400, bad)
        self.assertEqual((top["search"], (await (await browse(entity="media_player.kueche")).json())["search"]), (True, False))
        receiver = await (await browse(entity="media_player.kueche")).json()
        self.assertEqual(([i["type"] for i in receiver["items"]], receiver["manual"]), (["source", "source"], True))
        self.assertEqual((await browse(entity="light.kueche")).status, 400)
        test = lambda **b: self.http.post("/api/music/test", json=b)
        with mock.patch("speakers.TEST", 0.5), mock.patch("speakers.AGAIN", 0.1):
            self.assertEqual((await test(entity="media_player.wohnzimmer", source=self.JAZZ)).status, 200)
            await until(lambda: self.ha.states["media_player.wohnzimmer"]["state"] == "playing")
            await until(lambda: self.ha.states["media_player.wohnzimmer"]["state"] == "idle" and not self.app.speakers.owned)
        await self.ha.set("media_player.wohnzimmer", "playing", user="someone")
        await asyncio.sleep(0.2)
        self.assertEqual((await test(entity="media_player.wohnzimmer", source=self.JAZZ)).status, 409)
        for bad in ({"entity": "media_player.other", "source": self.JAZZ}, {"entity": "media_player.wohnzimmer", "source": {"id": "x"}}, {}):
            self.assertEqual((await test(**bad)).status, 400, bad)

    async def test_entities_appear_by_themselves(self):
        value = lambda e: self.ha.states.get(e, {}).get("state")
        await self.configure()
        await until(lambda: value("sensor.home_ghosts_status") == "Aus" and value("binary_sensor.home_ghosts_running") == "off")
        self.assertEqual(value("sensor.home_ghosts_person_1"), "Aus")
        await self.light_on()
        await until(lambda: value("binary_sensor.home_ghosts_running") == "on" and (value("sensor.home_ghosts_lamps") or "0") != "0", 15)
        self.assertEqual(value("sensor.home_ghosts_person_1"), "Room")
        self.assertIn("activity", self.ha.states["sensor.home_ghosts_person_1"]["attributes"])
        cfg = {**self.app.config, "persons": [{**self.app.config["persons"][0], "name": "Jörg"}, {"id": "q", "name": "Status"}]}
        await self.http.put("/api/config", json={"rev": self.app.rev, "config": cfg})
        await until(lambda: value("sensor.home_ghosts_joerg") and value("sensor.home_ghosts_status_2") and value("sensor.home_ghosts_person_1") is None, 15)
        self.assertIn("sensor.home_ghosts_joerg", [e["entity_id"] for e in self.app.live()["entities"]])
        await self.app.entities.shut_down()
        self.assertEqual(value("sensor.home_ghosts_joerg"), "unavailable")
        await self.http.put("/api/config", json={"rev": self.app.rev, "config": {**self.app.config, "settings": {"publish_entities": False}}})
        await until(lambda: not [e for e in self.ha.states if e.startswith(("sensor.", "binary_sensor."))], 15)
        self.assertEqual([e["entity_id"] for e in self.app.live()["entities"]], ["input_boolean.home_ghosts"])

    async def test_only_ingress_may_connect(self):
        self.app.dev = False
        self.assertEqual((await self.http.get("/")).status, 403)
        self.assertEqual((await self.http.get("/health")).status, 200)


if __name__ == "__main__":
    unittest.main()
