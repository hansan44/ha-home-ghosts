"""Home Ghosts: web server, switch entity and the loop that drives the simulation."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import signal
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import aiohttp
from aiohttp import web

from areas import finder, lamp_likeness
from engine import Engine
from entities import Entities, slug
from follow import Follow
from guard import Guard
from ha import CommandError, HomeAssistant
from learnjob import LearnJob
from livetest import LiveSpeakers, LiveTest
from model import COLORS, PROFILE_SCALE, PROFILES, ROOM_TYPES, ConfigError, default_config, normalize, suggested_days
from power import PowerCheck, is_power, sensor_of
from shutters import RealShutters, VirtualShutters, usable
from speakers import RealSpeakers, playable
from sun import elevation
from texts import LANGUAGES, texts

LOG = logging.getLogger("main")
STATIC = Path(__file__).parent / "static"
INGRESS_PROXY = "172.30.32.2"
RETRY_DELAYS = (10, 30, 90)
HELPER_RETRY = 15
PREVIEW_SPEEDS = (1, 30, 120, 600)


class RealLamps:
    """Switches lamps in Home Assistant, repeats lost commands, remembers what it switched on."""

    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.owned = set(app.state.get("owned", []))
        self.wanted = {}          # entity -> [on, attempt, time of next check]

    def get(self, entity):
        current = self.ha.on(entity)
        if current is not None and entity in self.wanted:
            return self.wanted[entity][0]
        return current

    def set(self, entity, on):
        self.app.power.expect(entity, on, time.time())
        self.wanted[entity] = [on, 0, time.time() + RETRY_DELAYS[0]]
        if on:
            self.owned.add(entity)
            self.app.save_state()  # before switching: survives a crash
        self._send(entity, on)

    def _send(self, entity, on):
        self.app.spawn(self.call(entity, on))

    async def call(self, entity, on):
        try:
            await self.ha.call("call_service", domain="homeassistant",
                               service="turn_on" if on else "turn_off", target={"entity_id": entity})
        except (CommandError, ConnectionError, asyncio.TimeoutError) as err:
            LOG.warning("Switching %s %s failed: %s", entity, "on" if on else "off", err or type(err).__name__)

    def changed(self, entity):
        current = self.ha.on(entity)
        if current is None:
            return
        if entity in self.wanted and self.wanted[entity][0] == current:
            del self.wanted[entity]
        if not current and entity in self.owned and entity not in self.wanted:
            self.owned.discard(entity)
            self.app.save_state()

    def check(self, now):
        for entity, entry in list(self.wanted.items()):
            on, attempt, due = entry
            if self.ha.on(entity) == on:
                self.changed(entity)
            elif due <= now:
                if attempt + 1 >= len(RETRY_DELAYS):
                    LOG.warning("%s does not react, giving up", entity)
                    del self.wanted[entity]
                    self.changed(entity)
                else:
                    entry[1], entry[2] = attempt + 1, now + RETRY_DELAYS[attempt + 1]
                    self._send(entity, on)

    def release(self, entities=None):
        """Switch off lamps that the simulation had switched on."""
        for entity in sorted(self.owned if entities is None else self.owned & entities):
            if self.ha.on(entity) is not False or self.wanted.get(entity, [False])[0]:
                self.set(entity, False)
            else:
                self.owned.discard(entity)
        self.app.save_state()


class Switch:
    """An input_boolean in Home Assistant that switches a part of the app."""

    def __init__(self, app, prefix, name):
        self.app, self.name, self.label = app, name, "switch_" + (prefix.strip("_") or "main")
        self.key_on, self.key_helper = f"{prefix}enabled", f"{prefix}helper"
        self.on = bool(app.state.get(self.key_on))
        self.helper = None        # entity_id
        self.wish = None          # switched while there was no helper to pass it on to
        self.needed = lambda: True

    async def find(self):
        """Find or create the helper."""
        ha, state = self.app.ha, self.app.state
        items = await ha.call("input_boolean/list")
        item = state.get(self.key_helper)
        known = {i["id"] for i in items}
        if item not in known and slug(self.name) in known:      # from an earlier installation of the app
            item = state[self.key_helper] = slug(self.name)
            self.app.save_state()
        if item not in known:
            # The first name decides the entity_id, the second one is only the label.
            created = await ha.call("input_boolean/create", name=self.name, icon="mdi:ghost")
            item = state[self.key_helper] = created["id"]
            self.app.save_state()
            label = self.app.texts[self.label]
            if label != self.name:
                await ha.call("input_boolean/update", input_boolean_id=item, name=label, icon="mdi:ghost")
        registry = await ha.call("config/entity_registry/list")
        self.helper = next((e["entity_id"] for e in registry
                            if e["platform"] == "input_boolean" and e["unique_id"] == item), f"input_boolean.{item}")
        LOG.info("Switch entity: %s", self.helper)
        if self.wish is not None:
            await self.switch(self.wish)
        else:
            self.follow()

    def follow(self):
        current = self.app.ha.on(self.helper)
        if current is not None:
            self.set(current)

    def set(self, on):
        if on != self.on:
            LOG.info("%s %s", self.name, "on" if on else "off")
            self.on = on
            self.app.save_state()
            self.app.wake.set()

    async def switch(self, on):
        if self.helper and self.app.ha.connected:
            await self.app.ha.call("call_service", domain="input_boolean",
                                   service="turn_on" if on else "turn_off", target={"entity_id": self.helper})
            self.wish = None
        else:
            self.wish = on
        self.set(on)


class PreviewLamps(dict):
    def set(self, entity, on):
        self[entity] = on

    def get(self, entity):
        return dict.get(self, entity, False)


class App:
    def __init__(self, data_dir, url, token, dev=False):
        self.data, self.dev = Path(data_dir), dev
        self.config, self.rev = self._load_config(), 1
        self.state = self._load("state.json") or {}
        self.main = Switch(self, "", "Home Ghosts")      # everything; below: modules
        self.shutters = Switch(self, "shutters_", "Home Ghosts Shutters")
        self.shutters.needed = lambda: any(r["covers"] for r in self.config["rooms"])
        self.music = Switch(self, "music_", "Home Ghosts Music")
        self.music.needed = lambda: any(r["speaker"] and r["music"] for r in self.config["rooms"])
        self.switches = (self.main, self.shutters, self.music)
        if not self.state.get("main_switch"):          # before 0.16 every module ran by itself
            self.state["main_switch"] = True
            if not self.main.on and any(s.on and s.needed() for s in self.switches):
                self.config["settings"]["module_lamps"] = False
                self._store("config.json", self.config)
                self.main.on = self.main.wish = True
        self.guard = None
        self.ha = HomeAssistant(url, token, self.ha_ready, self.ha_state, lambda *event: self.guard.triggered(*event))
        self.lamps, self.covers, self.speakers = RealLamps(self), RealShutters(self), RealSpeakers(self)
        self.guard = Guard(self)
        self.power = PowerCheck(self)
        self.entities = Entities(self, url, token)
        self.lit = False          # the simulation has been in charge of the lamps
        self.engine = self.preview = None
        self.learn = LearnJob(self)
        self.livetest = LiveTest(self)
        self.follow = Follow(self)
        self.preview_speed = 120
        self.preview_idle = 0
        self.tz, self.lat, self.lon, self.language = ZoneInfo("UTC"), 50.0, 10.0, "en"
        self.clients = set()
        self.tasks = set()
        self.wake = asyncio.Event()
        self.helper_lock = asyncio.Lock()

    @property
    def texts(self):
        chosen = self.config["settings"]["language"]
        return texts(self.language if chosen == "auto" else chosen)

    # -------------------------------------------------------------- storage
    def _load(self, name):
        try:
            return json.loads((self.data / name).read_text("utf-8"))
        except FileNotFoundError:
            return None
        except ValueError:
            LOG.error("%s is damaged, keeping it as %s.broken", name, name)
            (self.data / name).replace(self.data / f"{name}.broken")
            return None

    def _load_config(self):
        raw = self._load("config.json")
        if raw is None:
            return default_config()
        try:
            return normalize(raw)
        except ConfigError as err:
            LOG.error("Stored configuration is invalid (%s), starting with an empty one", err)
            (self.data / "config.json").replace(self.data / "config.json.broken")
            return default_config()

    def _store(self, name, content):
        tmp = self.data / f"{name}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(content, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.data / name)

    @property
    def enabled(self):
        """Whether the simulation is in charge of the lamps."""
        return self.main.on and self.config["settings"]["module_lamps"]

    @property
    def helper(self):
        return self.main.helper

    @property
    def moving(self):
        """Whether the shutter module is at work."""
        return self.main.on and self.shutters.on and self.shutters.needed()

    @property
    def running(self):
        return self.enabled or self.moving or self.sounding

    @property
    def sounding(self):
        """Whether the music module is at work."""
        return self.main.on and self.music.on and self.music.needed()

    def save_state(self):
        self.state.update({s.key_on: s.on for s in self.switches}, owned=sorted(self.lamps.owned), watts=self.power.usual, power_delays=self.power.delays, no_reaction=self.power.failed)
        self._store("state.json", self.state)

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    # ------------------------------------------------------- Home Assistant
    async def ha_ready(self):
        config = await self.ha.call("get_config")
        try:
            self.tz = ZoneInfo(config["time_zone"])
        except (KeyError, ValueError, OSError):
            LOG.warning("Unknown time zone %s, using UTC", config.get("time_zone"))
        self.lat, self.lon = config.get("latitude") or 0.0, config.get("longitude") or 0.0
        self.language = (config.get("language") or "en")[:2]
        self.engine = self.main.helper = self.shutters.helper = self.music.helper = None
        self.speakers.user = self.ha.user
        self.entities.reset()
        self.power.open.clear()
        self.power.until = 0.0
        try:
            self.power.entries = {e["entity_id"]: e for e in await self.ha.call("config/entity_registry/list")}
            await self._ensure_helper()
        except CommandError as err:
            # e.g. Home Assistant is still starting; the loop tries again
            LOG.warning("Switch entity not available yet: %s", err)

    def _missing(self):
        return [s for s in self.switches if s.needed() and not s.helper]

    async def _ensure_helper(self):
        async with self.helper_lock:  # never create two of them
            for switch in self._missing():
                await switch.find()

    def ha_state(self, entity, state):
        switch = next((s for s in self.switches if s.helper == entity), None)
        if switch:
            if state is None:
                switch.helper = None  # renamed or deleted: look it up again
            else:
                switch.follow()
        elif entity.startswith("automation."):
            self.guard.changed(entity)
        elif entity.startswith("media_player."):
            self.speakers.changed(entity, state)
        elif entity.startswith("cover."):
            if state and self.moving and state["state"] in ("opening", "closing", "open", "closed") and any(entity in r["covers"] for r in self.config["rooms"]):
                self.guard.cover_moved(entity, state)
        elif entity in self.lamps.wanted or entity in self.lamps.owned:
            if self.enabled and self.engine and state and state["state"] == "off" and self.lamps.wanted.get(entity, [True])[0] \
                    and self.guard.lamp_off(entity, state):
                self.engine.repair(entity)
            self.lamps.changed(entity)
        self.wake.set()

    async def lamp_choices(self):
        entities = self.power.entries = {e["entity_id"]: e for e in await self.ha.call("config/entity_registry/list")}
        devices = {d["id"]: d for d in await self.ha.call("config/device_registry/list")}
        areas = await self.ha.call("config/area_registry/list")
        area_of = finder(self.ha.states, entities, devices, areas)
        try:
            levels = {f["floor_id"]: f.get("level") for f in await self.ha.call("config/floor_registry/list")}
        except CommandError:                  # Home Assistant before 2024.4 has no floors
            levels = {}
        result = []
        for eid, state in self.ha.states.items():
            if not eid.startswith(("light.", "switch.")):
                continue
            entry = entities.get(eid, {})
            if entry.get("hidden_by") or entry.get("entity_category"):
                continue
            attrs = state.get("attributes", {})
            result.append({
                "entity_id": eid, "name": attrs.get("friendly_name") or eid,
                "area_id": area_of(eid),
                "group": bool(attrs.get("entity_id") or attrs.get("is_hue_group")), "lamp": lamp_likeness(eid, state, entry, devices.get(entry.get("device_id"))),
            })
        if any(is_power(s) for s in self.ha.states.values()):
            for e in result:
                e["power"] = sensor_of(e["entity_id"], self.ha.states, entities)
        result.sort(key=lambda e: e["name"].casefold())
        covers = sorted(({
            "entity_id": eid, "name": state.get("attributes", {}).get("friendly_name") or eid, "kind": state.get("attributes", {}).get("device_class"),
            "area_id": area_of(eid),
            "group": bool(state.get("attributes", {}).get("entity_id")), "adjustable": self.covers.adjustable(eid)}
            for eid, state in self.ha.states.items() if eid.startswith("cover.") and usable(state) and not entities.get(eid, {}).get("hidden_by")),
            key=lambda e: e["name"].casefold())
        speakers = sorted(({
            "entity_id": eid, "name": state.get("attributes", {}).get("friendly_name") or eid, "kind": state.get("attributes", {}).get("device_class"),
            "area_id": area_of(eid),
            "platform": entities.get(eid, {}).get("platform"), "volume": (state.get("attributes", {}).get("volume_level"))}
            for eid, state in self.ha.states.items() if eid.startswith("media_player.") and state["state"] != "unavailable" and playable(state) and not entities.get(eid, {}).get("hidden_by")),
            key=lambda e: e["name"].casefold())
        return result, covers, speakers, [{"id": a["area_id"], "name": a["name"], "floor": levels.get(a.get("floor_id"))} for a in areas]

    # ----------------------------------------------------------------- loop
    async def loop(self):
        last, retry_helper = time.time(), 0
        while True:
            try:
                await asyncio.wait_for(self.wake.wait(), 0.2 if self.preview or self.livetest.busy else 1)
            except asyncio.TimeoutError:
                pass
            self.wake.clear()
            now = time.time()
            try:
                self.follow.check(now)
                self._drive(now)
                self.entities.check(now)
                if self.preview:
                    self._drive_preview(min(now - last, 1))
                self.livetest.check(now)
                if self.ha.connected and self._missing() and now > retry_helper:
                    retry_helper = now + HELPER_RETRY
                    self.spawn(self._retry_helper())
                await self._broadcast({"type": "live", **self.live()})
            except Exception:  # keep running, whatever happens in one round
                LOG.exception("Error in main loop")
                await asyncio.sleep(1)
            last = now

    async def _retry_helper(self):
        try:
            await self._ensure_helper()
        except (CommandError, ConnectionError, asyncio.TimeoutError) as err:
            LOG.warning("Switch entity not available: %s", err or type(err).__name__)

    def _drive(self, now):
        if not self.ha.connected:
            return
        self.lamps.check(now)
        self.power.check(now)
        self.covers.check(now)
        self.speakers.check(now)
        self.guard.check(now)
        if self.livetest.busy:
            return
        if not self.enabled and (self.lit or self.lamps.owned - set(self.lamps.wanted)):
            self.lit, self.engine = False, None
            self.lamps.release()
        if not self.running:
            if self.engine:
                self.speakers.release()
            self.engine = None
            return
        if self.engine is None or self.enabled and not self.lit:
            # Shutters without light: the people are needed all the same, their lamps are not real.
            self.lit = self.enabled
            self.speakers.release()
            self.engine = Engine(self.config, self.lamps if self.enabled else PreviewLamps(), self.tz, self.lat, self.lon, now, covers=self.covers, speakers=self.speakers)
        self.engine.shutters.active, self.engine.music.active = self.moving, self.sounding
        self.engine.step(now)

    def _drive_preview(self, elapsed):
        self.preview_idle = 0 if self.clients else self.preview_idle + elapsed
        if self.preview_idle > 60:
            self.stop_preview()
            return
        end = self.preview.now + elapsed * self.preview_speed
        while self.preview.now < end:
            self.preview.step(min(end, self.preview.now + 1))

    def no_reaction(self, entity):
        room = next((r["id"] for r in self.config["rooms"] if any(l["entity_id"] == entity for l in r["lamps"])), None)
        if self.engine and room in self.engine.rooms:
            self.engine._note(time.time(), "no_reaction", None, room, what=self.name_of(entity))

    def name_of(self, entity):
        return self.ha.states.get(entity, {}).get("attributes", {}).get("friendly_name") or entity

    def pause_simulation(self):
        """A live test takes over the real devices."""
        self.engine, self.lit = None, False
        self.lamps.wanted.clear()
        self.power.open.clear()
        self.speakers.release()

    def stop_preview(self):
        self.preview = None
        self.livetest.end()

    def set_live(self, on):
        if on:
            self.livetest.start()
        else:
            self.livetest.end()

    def start_preview(self, start, speed, day=None, live=False):
        now = datetime.now(self.tz)
        if start is not None:
            begin = now.replace(hour=start, minute=0, second=0, microsecond=0)
            now = begin if begin >= now else begin + timedelta(days=1)
        if day is not None:
            now += timedelta(days=(day - now.weekday()) % 7)
        self.preview_speed, self.preview_idle = speed, 0
        self.preview = Engine(self.config, PreviewLamps(), self.tz, self.lat, self.lon,
                              now.timestamp(), random.Random(), VirtualShutters(
                                  now.hour < 12 and elevation(now.timestamp(), self.lat, self.lon) < self.config["settings"]["shutter_sun"],
                                  self.covers.adjustable), LiveSpeakers())
        if live and self.shutters.on:           # start with the shutters as they really are
            self.preview.shutters.covers.update({c: at for r in self.config["rooms"] for c in r["covers"] if (at := self.covers.get(c)) is not None})
        self.set_live(live)
        self.preview.shutters.active = self.preview.music.active = True       # shows them before they are switched on

    def set_config(self, config):
        before = {l["entity_id"] for r in self.config["rooms"] for l in r["lamps"]}
        after = {l["entity_id"] for r in config["rooms"] for l in r["lamps"]}
        self._store("config.json", config)
        self.config, self.rev = config, self.rev + 1
        if self.engine:
            self.engine.update_config(config, time.time())
        if self.preview:
            self.preview.update_config(config, self.preview.now)
        self.lamps.release(before - after)
        if self.ha.connected and self._missing():
            self.spawn(self._retry_helper())

    # ------------------------------------------------------------------ web
    def live(self):
        engine = self.preview or self.engine
        lamps = [l["entity_id"] for r in self.config["rooms"] for l in r["lamps"]]
        on = self.preview.lamps.get if self.preview else self.ha.on
        closed = self.preview.shutters.covers.get if self.preview else self.covers.get       # percent
        return {
            "enabled": self.main.on, "connected": self.ha.connected, "helper": self.helper,
            "preview": self.preview_speed if self.preview else None, "live": self.livetest.on, "restoring": self.livetest.ending is not None, "rev": self.rev, "learn": self.learn.status(),
            "on": [e for e in lamps if on(e)],
            "no_reaction": self.power.failed,
            "shutters": {"on": self.shutters.on, "helper": self.shutters.helper},
            "closed": {c: closed(c) for r in self.config["rooms"] for c in r["covers"]},
            "moving": {} if self.preview else self.covers.moving(),
            "music": {"on": self.music.on, "helper": self.music.helper, "playing": {r: s["name"] for r, s in engine.music.playing.items()} if engine else {}},
            "paused": sorted(self.guard.paused), "follow": self.follow.live(),
            "missing": [e for e in lamps if self.ha.connected and self.ha.on(e) is None],
            "entities": self.entities.listing(),
            "sim": engine.snapshot() if engine else None,
        }

    async def _broadcast(self, message):
        async def send(ws):
            try:
                await asyncio.wait_for(ws.send_json(message), 5)
            except (ConnectionError, RuntimeError, asyncio.TimeoutError):
                self.clients.discard(ws)
        if self.clients:
            await asyncio.gather(*(send(ws) for ws in list(self.clients)))

    async def get_bootstrap(self, _request):
        entities, covers, speakers, areas, error = [], [], [], [], None
        try:
            entities, covers, speakers, areas = await self.lamp_choices()
        except (CommandError, ConnectionError, asyncio.TimeoutError) as err:
            error = str(err) or type(err).__name__
        return web.json_response({
            "config": self.config, "rev": self.rev, "types": {t: suggested_days(t) for t in ROOM_TYPES}, "colors": COLORS,
            "profiles": {t: [v / PROFILE_SCALE for v in p] for t, p in PROFILES.items()},
            "entities": entities, "covers": covers, "speakers": speakers, "areas": areas, "power": sorted(({"entity_id": e, "name": self.name_of(e)} for e, s in self.ha.states.items() if is_power(s)), key=lambda s: s["name"].casefold()), "error": error, "language": self.language, "languages": LANGUAGES,
            "time_zone": str(self.tz), "speeds": PREVIEW_SPEEDS, "live": self.live()})

    async def put_config(self, request):
        body = await self._json(request)
        if body.get("rev") != self.rev:
            return web.json_response({"error": "conflict"}, status=409)
        try:
            config = normalize(body.get("config"))
        except ConfigError as err:
            return web.json_response({"error": str(err)}, status=400)
        self.set_config(config)
        self.wake.set()
        return web.json_response({"rev": self.rev})

    async def post_switch(self, request):
        body = await self._json(request)
        on, part = body.get("on"), body.get("part", "main")
        if part not in ("main", "shutters", "music"):
            raise web.HTTPBadRequest(text="unknown part")
        if not isinstance(on, bool):
            raise web.HTTPBadRequest(text="on must be true or false")
        try:
            await getattr(self, part).switch(on)
        except (CommandError, ConnectionError, asyncio.TimeoutError) as err:
            return web.json_response({"error": str(err) or type(err).__name__}, status=502)
        return web.json_response({"on": on})

    async def post_preview(self, request):
        body = await self._json(request)
        speed, start = body.get("speed", self.preview_speed), body.get("start")
        day, live = body.get("day"), body.get("live", self.livetest.on)
        if speed not in PREVIEW_SPEEDS or not (start is None or (type(start) is int and 0 <= start <= 23)) \
                or not (day is None or (type(day) is int and 0 <= day <= 6)):
            raise web.HTTPBadRequest(text="invalid speed, start or day")
        if live is True and body.get("action") in ("start", "speed") and not self.ha.connected:
            return web.json_response({"error": "not connected"}, status=409)
        if body.get("action") == "start":
            self.start_preview(start, speed, day, live is True)
        elif body.get("action") == "speed":
            self.preview_speed = speed
            if self.preview:
                self.set_live(live is True)
        else:
            self.stop_preview()
        self.wake.set()
        return web.json_response({})

    @staticmethod
    async def _json(request):
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(text="JSON object expected")
        return body

    async def get_live(self, request):
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        self.clients.add(ws)
        self.wake.set()
        try:
            async for _ in ws:
                pass
        finally:
            self.clients.discard(ws)
        return ws

    def web_app(self):
        @web.middleware
        async def guard(request, handler):
            if not self.dev and request.path != "/health" and request.remote != INGRESS_PROXY:
                raise web.HTTPForbidden()
            response = await handler(request)
            if not response.prepared:
                response.headers["Cache-Control"] = "no-cache"
            return response

        async def index(_request):
            return web.FileResponse(STATIC / "index.html")

        async def health(_request):
            return web.Response(text="ok")

        app = web.Application(middlewares=[guard], client_max_size=2 * 1024 * 1024)
        app.add_routes([
            web.get("/", index), web.get("/health", health), web.get("/api/bootstrap", self.get_bootstrap),
            web.put("/api/config", self.put_config), web.post("/api/switch", self.post_switch),
            web.post("/api/preview", self.post_preview), web.get("/api/live", self.get_live),
            web.get("/api/automations", self.guard.get), web.get("/api/entities", self.follow.get_entities), *self.learn.routes(), *self.speakers.routes(), web.static("/static", STATIC)])
        return app


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    app = App(os.environ.get("DATA_DIR", "/data"),
              os.environ.get("HA_WS_URL", "ws://supervisor/core/websocket"),
              os.environ.get("SUPERVISOR_TOKEN", ""), dev=os.environ.get("DEV") == "1")
    runner = web.AppRunner(app.web_app())
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1" if app.dev else "0.0.0.0", int(os.environ.get("PORT", 8099))).start()
    end = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, end.set)
    work = [asyncio.create_task(t) for t in (app.ha.run(), app.loop(), end.wait())]
    await asyncio.wait(work, return_when=asyncio.FIRST_COMPLETED)
    work[1].cancel()
    try:
        await asyncio.wait_for(asyncio.gather(app.livetest.shut_down(), app.guard.stop(), app.speakers.shut_down(), app.entities.shut_down()), 5)
    except asyncio.TimeoutError:
        LOG.warning("Paused automations and speakers will be put back at the next start")


if __name__ == "__main__":
    asyncio.run(main())
