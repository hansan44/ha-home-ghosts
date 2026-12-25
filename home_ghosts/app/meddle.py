"""Teasing the ghosts: the user switches lamps, moves shutters and puts on music while the simulation or a preview is running.

The simulation takes it as if the ghost in the room had done it. In a room without one it counts as forgotten, and
somebody comes later to put it right. What ghosts must not do is not possible here either: nothing happens in rooms with
real people, no shutter is closed in front of an open door, and there is no music in quiet hours.
"""
from __future__ import annotations

import time

from aiohttp import web

from shutters import CLOSED, OPEN


class Refused(Exception):
    """The text says why; the page has a sentence for it."""


class Meddle:
    def __init__(self, app):
        self.app = app

    @property
    def engine(self):
        """The preview comes first: it is what the page shows."""
        app = self.app
        return app.preview or (None if app.livetest.busy else app.engine)

    def _modules(self, engine):
        app = self.app
        return {"lamps": bool(app.preview) or app.enabled, "shutters": engine.shutters.driving, "music": engine.music.active}

    def live(self):
        """What is possible at the moment, None: nothing."""
        engine = self.engine
        if not engine:
            return None
        return {**self._modules(engine), "rooms": [r for r in engine.rooms if r not in engine.occupied], "quiet": engine.music._quiet(engine.now),
                "culprits": {r: p.cfg["name"] for r in engine.rooms if (p := engine.culprit(r))},
                "volume": {r: engine.music.volume(r) for r in engine.music.playing}}

    async def post(self, request):
        body = await self.app._json(request)
        entity = body.get("entity")
        kind = {"light": "lamps", "switch": "lamps", "cover": "shutters", "media_player": "music"}.get(entity.split(".")[0]) if isinstance(entity, str) else None
        mine = {"lamps": lambda r: [l["entity_id"] for l in r["lamps"]], "shutters": lambda r: r["covers"], "music": lambda r: [r["speaker"]]}.get(kind)
        room = next((r for r in self.app.config["rooms"] if mine and entity in mine(r)), None)
        if not room:
            raise web.HTTPBadRequest(text="unknown entity")
        try:
            engine = self.engine
            if not engine:
                raise Refused("off")
            if not self._modules(engine)[kind] or room["id"] not in engine.rooms or entity not in mine(engine.rooms[room["id"]]):
                raise Refused("part")             # e.g. in a zone that is off, or a lamp that is not set up
            if room["id"] in engine.occupied:
                raise Refused("occupied")
            now = engine.now if self.app.preview else time.time()
            getattr(self, "_" + kind)(engine, room["id"], entity, body, now)
        except Refused as why:
            return web.json_response({"error": why.args[0], "what": why.args[1] if len(why.args) > 1 else None}, status=409)
        self.app.wake.set()
        return web.json_response({})

    def _lamps(self, engine, room, entity, body, now):
        on = body.get("on")
        if not isinstance(on, bool):
            raise web.HTTPBadRequest(text="on must be true or false")
        if engine.lamps.get(entity) is None:
            raise Refused("missing")
        engine.meddle(room, entity, on, now, self.app.name_of(entity))

    def _shutters(self, engine, room, entity, body, now):
        position, covers = body.get("closed"), engine.shutters.covers
        if type(position) is not int or not OPEN <= position <= CLOSED:
            raise web.HTTPBadRequest(text="closed must be a number from 0 to 100")
        if covers.get(entity) is None:
            raise Refused("missing")
        if not covers.adjustable(entity):
            position = CLOSED if position > 50 else OPEN
        limit, who = covers.limit(entity)
        if position > limit:
            raise Refused("blocked", self.app.name_of(who))
        engine.shutters.meddle(room, entity, position, now, self.app.name_of(entity))

    def _music(self, engine, room, entity, body, now):
        music = engine.music
        if "volume" in body:
            volume = body["volume"]
            if type(volume) is not int or not 1 <= volume <= 100:
                raise web.HTTPBadRequest(text="volume must be a number from 1 to 100")
            if room in music.playing:
                music.louder(room, volume)
            return
        source = body.get("source")
        if source is not None:
            source = next((s for s in engine.rooms[room]["music"] if s == source), None)
            if not source:
                raise web.HTTPBadRequest(text="unknown source")
            if music._quiet(now):
                raise Refused("quiet")
        if not music.meddle(room, source, now):
            raise Refused("busy")
