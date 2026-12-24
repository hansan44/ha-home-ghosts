"""Setups kept under a name. They can be loaded again, downloaded as a file and added from one.

An added file only joins the list; nothing changes until it is loaded. Before that the present setup is kept, too,
unless it is in the list already."""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from urllib.parse import quote

from aiohttp import web

from model import ConfigError, normalize

FILE = "saves.json"
MOST = 50
AUTO = "auto"                 # id of what was there before the last one was loaded


class Saves:
    def __init__(self, app):
        self.app = app
        stored = app._load(FILE)
        self.items = [s for s in stored if isinstance(s, dict) and {"id", "name", "time", "config"} <= set(s)] if isinstance(stored, list) else []

    def _store(self, items):
        self.app._store(FILE, items)          # first: if it fails, nothing has changed
        self.items = items

    def used(self):
        """Entities some lamp of a kept setup depends on."""
        return {l.get("enabled") for s in self.items for r in s["config"].get("rooms", ()) for l in r.get("lamps", ())} - {None}

    def _add(self, name, config, id_=None):
        item = {"id": id_ or uuid.uuid4().hex[:12], "name": name, "time": datetime.now(self.app.tz).isoformat(timespec="seconds"), "config": config}
        self._store([item, *(s for s in self.items if s["id"] != item["id"] and (id_ or s["id"] == AUTO or s["name"].casefold() != name.casefold()))])
        return item

    def _find(self, request):
        item = next((s for s in self.items if s["id"] == request.match_info["id"]), None)
        if not item:
            raise web.HTTPNotFound(text="unknown setup")
        return item

    @staticmethod
    def _clean(config):
        try:
            return normalize(config)
        except ConfigError:
            return None

    # ------------------------------------------------------------- web
    def listing(self):
        zones = {z["id"] for z in self.app.config["zones"]}
        return [{"id": s["id"], "name": s["name"], "time": s["time"], "auto": s["id"] == AUTO, "new_zones": [z["name"] for z in s["config"].get("zones", ()) if z["id"] not in zones], "rooms": len(s["config"].get("rooms", ())), "persons": len(s["config"].get("persons", ())),
                 "lamps": sum(len(r.get("lamps", ())) for r in s["config"].get("rooms", ())), "current": self._clean(s["config"]) == self.app.config} for s in self.items]

    async def get(self, _request):
        return web.json_response(self.listing())

    async def post(self, request):
        """Keeps the present setup, or one from a file. The same name replaces the old one."""
        body = await self.app._json(request)
        name = " ".join(str(body.get("name") or "").split())[:80]
        if not name:
            raise web.HTTPBadRequest(text="a name is needed")
        config = self.app.config
        if "config" in body:
            given = body["config"]
            config = self._clean(given) if isinstance(given, dict) and isinstance(given.get("rooms"), list) else None
            if not config:
                return web.json_response({"error": "invalid"}, status=400)
        elif body.get("rev") != self.app.rev:
            return web.json_response({"error": "conflict"}, status=409)
        if len(self.items) >= MOST and not any(s["name"].casefold() == name.casefold() for s in self.items):
            return web.json_response({"error": "full"}, status=400)
        self._add(name, config)
        return web.json_response(self.listing())

    async def load(self, request):
        item, body, app = self._find(request), await self.app._json(request), self.app
        config = self._clean(item["config"])
        if not config:
            return web.json_response({"error": "invalid"}, status=400)
        if body.get("rev") != app.rev:
            return web.json_response({"error": "conflict"}, status=409)
        if not any(self._clean(s["config"]) == app.config for s in self.items):
            self._add(app.texts["save_auto"], app.config, AUTO)
        app.set_config(config)
        app.wake.set()
        return web.json_response({"rev": app.rev})

    async def delete(self, request):
        item = self._find(request)
        self._store([s for s in self.items if s is not item])
        self.app.ready.tidy()
        return web.json_response(self.listing())

    async def file(self, request):
        item = self._find(request)
        content = {"app": "home_ghosts", "format": 1, "name": item["name"], "saved": item["time"], "config": item["config"]}
        name = re.sub(r"[^\w\- ]+", "", item["name"]).strip().replace(" ", "-") or "home-ghosts"
        return web.Response(text=json.dumps(content, ensure_ascii=False, indent=1), content_type="application/json", headers={
            "Content-Disposition": f"attachment; filename=\"home-ghosts.json\"; filename*=UTF-8''{quote('home-ghosts-' + name)}.json"})

    def routes(self):
        return [web.get("/api/saves", self.get), web.post("/api/saves", self.post), web.post("/api/saves/{id}/load", self.load),
                web.delete("/api/saves/{id}", self.delete), web.get("/api/saves/{id}/file", self.file)]
