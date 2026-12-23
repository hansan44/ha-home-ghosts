"""Home Ghosts: web server, switch entity and the loop that drives the simulation."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import aiohttp
from aiohttp import web

from engine import Engine
from ha import CommandError, HomeAssistant
from learnjob import LearnJob
from model import COLORS, PROFILE_SCALE, PROFILES, ROOM_TYPES, ConfigError, default_config, normalize, suggested_days

LOG = logging.getLogger("main")
STATIC = Path(__file__).parent / "static"
INGRESS_PROXY = "172.30.32.2"
HELPER_NAMES = {"de": "Anwesenheitssimulation"}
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
        self.wanted[entity] = [on, 0, time.time() + RETRY_DELAYS[0]]
        if on:
            self.owned.add(entity)
            self.app.save_state()  # before switching: survives a crash
        self._send(entity, on)

    def _send(self, entity, on):
        self.app.spawn(self._call(entity, on))

    async def _call(self, entity, on):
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
        self.enabled = bool(self.state.get("enabled"))
        self.ha = HomeAssistant(url, token, self.ha_ready, self.ha_state)
        self.lamps = RealLamps(self)
        self.engine = self.preview = None
        self.learn = LearnJob(self)
        self.preview_speed = 120
        self.preview_idle = 0
        self.helper = None        # entity_id of the switch
        self.tz, self.lat, self.lon, self.language = ZoneInfo("UTC"), 50.0, 10.0, "en"
        self.clients = set()
        self.tasks = set()
        self.wake = asyncio.Event()
        self.helper_lock = asyncio.Lock()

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

    def save_state(self):
        self.state.update(enabled=self.enabled, owned=sorted(self.lamps.owned))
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
        self.engine = self.helper = None
        try:
            await self._ensure_helper()
        except CommandError as err:
            # e.g. Home Assistant is still starting; the loop tries again
            LOG.warning("Switch entity not available yet: %s", err)

    async def _ensure_helper(self):
        async with self.helper_lock:  # never create two of them
            if not self.helper:
                await self._find_helper()

    async def _find_helper(self):
        """Find or create the input_boolean that switches the simulation."""
        items = await self.ha.call("input_boolean/list")
        item = self.state.get("helper")
        if item not in {i["id"] for i in items}:
            # The first name decides the entity_id, the second one is only the label.
            created = await self.ha.call("input_boolean/create", name="Home Ghosts", icon="mdi:ghost")
            item = self.state["helper"] = created["id"]
            self.save_state()
            if self.language in HELPER_NAMES:
                await self.ha.call("input_boolean/update", input_boolean_id=item,
                                   name=HELPER_NAMES[self.language], icon="mdi:ghost")
        registry = await self.ha.call("config/entity_registry/list")
        self.helper = next((e["entity_id"] for e in registry
                            if e["platform"] == "input_boolean" and e["unique_id"] == item), f"input_boolean.{item}")
        LOG.info("Switch entity: %s", self.helper)
        current = self.ha.on(self.helper)
        if current is not None:
            self._set_enabled(current)

    def ha_state(self, entity, state):
        if entity == self.helper:
            if state is None:
                self.helper = None  # renamed or deleted: look it up again
            elif self.ha.on(entity) is not None:
                self._set_enabled(self.ha.on(entity))
        elif entity in self.lamps.wanted or entity in self.lamps.owned:
            self.lamps.changed(entity)
        self.wake.set()

    def _set_enabled(self, on):
        if on != self.enabled:
            LOG.info("Simulation %s", "on" if on else "off")
            self.enabled = on
            self.save_state()
            self.wake.set()

    async def switch(self, on):
        if self.helper and self.ha.connected:
            await self.ha.call("call_service", domain="input_boolean",
                               service="turn_on" if on else "turn_off", target={"entity_id": self.helper})
        self._set_enabled(on)

    async def lamp_choices(self):
        entities = {e["entity_id"]: e for e in await self.ha.call("config/entity_registry/list")}
        devices = {d["id"]: d for d in await self.ha.call("config/device_registry/list")}
        areas = await self.ha.call("config/area_registry/list")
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
                "area_id": entry.get("area_id") or devices.get(entry.get("device_id"), {}).get("area_id"),
                "group": bool(attrs.get("entity_id") or attrs.get("is_hue_group")),
            })
        result.sort(key=lambda e: e["name"].casefold())
        return result, [{"id": a["area_id"], "name": a["name"]} for a in areas]

    # ----------------------------------------------------------------- loop
    async def loop(self):
        last, retry_helper = time.time(), 0
        while True:
            try:
                await asyncio.wait_for(self.wake.wait(), 0.2 if self.preview else 1)
            except asyncio.TimeoutError:
                pass
            self.wake.clear()
            now = time.time()
            try:
                self._drive(now)
                if self.preview:
                    self._drive_preview(min(now - last, 1))
                if self.ha.connected and not self.helper and now > retry_helper:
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
        if self.enabled:
            if self.engine is None:
                self.engine = Engine(self.config, self.lamps, self.tz, self.lat, self.lon, now)
            self.engine.step(now)
        elif self.engine or self.lamps.owned - set(self.lamps.wanted):
            self.engine = None
            self.lamps.release()

    def _drive_preview(self, elapsed):
        self.preview_idle = 0 if self.clients else self.preview_idle + elapsed
        if self.preview_idle > 60:
            self.preview = None
            return
        end = self.preview.now + elapsed * self.preview_speed
        while self.preview.now < end:
            self.preview.step(min(end, self.preview.now + 1))

    def start_preview(self, start, speed, day=None):
        now = datetime.now(self.tz)
        if start is not None:
            begin = now.replace(hour=start, minute=0, second=0, microsecond=0)
            now = begin if begin >= now else begin + timedelta(days=1)
        if day is not None:
            now += timedelta(days=(day - now.weekday()) % 7)
        self.preview_speed, self.preview_idle = speed, 0
        self.preview = Engine(self.config, PreviewLamps(), self.tz, self.lat, self.lon,
                              now.timestamp(), random.Random())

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

    # ------------------------------------------------------------------ web
    def live(self):
        engine = self.preview or self.engine
        lamps = [l["entity_id"] for r in self.config["rooms"] for l in r["lamps"]]
        on = self.preview.lamps.get if self.preview else self.ha.on
        return {
            "enabled": self.enabled, "connected": self.ha.connected, "helper": self.helper,
            "preview": self.preview_speed if self.preview else None, "rev": self.rev, "learn": self.learn.status(),
            "on": [e for e in lamps if on(e)],
            "missing": [e for e in lamps if self.ha.connected and self.ha.on(e) is None],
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
        entities, areas, error = [], [], None
        try:
            entities, areas = await self.lamp_choices()
        except (CommandError, ConnectionError, asyncio.TimeoutError) as err:
            error = str(err) or type(err).__name__
        return web.json_response({
            "config": self.config, "rev": self.rev, "types": {t: suggested_days(t) for t in ROOM_TYPES}, "colors": COLORS,
            "profiles": {t: [v / PROFILE_SCALE for v in p] for t, p in PROFILES.items()},
            "entities": entities, "areas": areas, "error": error, "language": self.language,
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
        on = (await self._json(request)).get("on")
        if not isinstance(on, bool):
            raise web.HTTPBadRequest(text="on must be true or false")
        try:
            await self.switch(on)
        except (CommandError, ConnectionError, asyncio.TimeoutError) as err:
            return web.json_response({"error": str(err) or type(err).__name__}, status=502)
        return web.json_response({"enabled": self.enabled})

    async def post_preview(self, request):
        body = await self._json(request)
        speed, start = body.get("speed", self.preview_speed), body.get("start")
        day = body.get("day")
        if speed not in PREVIEW_SPEEDS or not (start is None or (type(start) is int and 0 <= start <= 23)) \
                or not (day is None or (type(day) is int and 0 <= day <= 6)):
            raise web.HTTPBadRequest(text="invalid speed, start or day")
        if body.get("action") == "start":
            self.start_preview(start, speed, day)
        elif body.get("action") == "speed":
            self.preview_speed = speed
        else:
            self.preview = None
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
            *self.learn.routes(), web.static("/static", STATIC)])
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
    await asyncio.gather(app.ha.run(), app.loop())


if __name__ == "__main__":
    asyncio.run(main())
