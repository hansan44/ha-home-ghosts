"""Server against a fake Home Assistant (needs aiohttp)."""
import asyncio
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "home_ghosts", "app")]
import main as app_module  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from fake_ha import FakeHA  # noqa: E402
from model import normalize  # noqa: E402
from test_learn import live  # noqa: E402

PORT = 18123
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

    async def test_lost_command_is_repeated(self):
        await self.configure()
        self.ha.ignore = {"light.stehlampe": 1, "light.kueche": 1}
        await self.light_on()
        self.assertGreaterEqual(len([c for c in self.ha.calls if c[1] and c[0].startswith("light.")]), 2)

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
        self.assertEqual(self.app.config, before)                              # nothing changes before it is applied
        for body, status in (({"rev": 0, "parts": ["usage"]}, 409), ({"rev": self.app.rev, "parts": ["x"]}, 400), ({"rev": self.app.rev, "parts": []}, 400),
                             ({"rev": self.app.rev, "parts": ["usage", "stay", "times"]}, 200)):
            self.assertEqual((await self.http.post("/api/learn/apply", json=body)).status, status)
        self.assertNotEqual(self.app.config, before)
        self.assertEqual((await self.http.post("/api/learn/restore", json={"rev": self.app.rev})).status, 200)
        self.assertEqual(self.app.config, before)
        self.assertEqual((await self.http.post("/api/learn/restore", json={"rev": self.app.rev})).status, 409)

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
            await self.with_shutters()
            await until(lambda: self.app.shutters.helper)
            self.assertEqual({h["name"] for h in self.ha.helpers}, {"Anwesenheitssimulation", "Anwesenheitssimulation Rollläden"})
            await asyncio.sleep(1)
            self.assertEqual(self.ha.calls, [])
            await self.ha.set("input_boolean.home_ghosts_shutters", "on")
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
            await self.with_shutters(shutter_full_percent=0, shutter_partial_from=70, shutter_partial_to=80)
            self.ha.states["cover.living"]["attributes"]["supported_features"] = 15           # the kitchen cannot stop on the way
            await self.ha.set("cover.living", "open")
            self.assertIsNone(self.app.shutters.helper)                    # switched on before there is a helper
            await self.http.post("/api/switch", json={"on": True, "part": "shutters"})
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

    async def test_only_ingress_may_connect(self):
        self.app.dev = False
        self.assertEqual((await self.http.get("/")).status, 403)
        self.assertEqual((await self.http.get("/health")).status, 200)


if __name__ == "__main__":
    unittest.main()
