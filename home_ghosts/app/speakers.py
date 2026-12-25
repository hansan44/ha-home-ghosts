"""Real speakers for the music module.

A speaker that somebody is using is never touched. Afterwards it is given back the way it was, also after a crash.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime

from aiohttp import web

from ha import CommandError

LOG = logging.getLogger("music")
FAILURES = (CommandError, ConnectionError, asyncio.TimeoutError)
# feature flags of Home Assistant
PAUSE, VOLUME, TURN_ON, TURN_OFF, PLAY_MEDIA, SOURCE, STOP, SHUFFLE, BROWSE, SEARCH = 1, 4, 128, 256, 512, 2048, 4096, 32768, 131072, 4194304
BUSY = ("playing", "buffering", "on")
STARTING = 60                 # seconds a speaker may take until it is heard; longer than that hardly matters
ABANDONED = 1800              # after that, something paused may be replaced
AGAIN = 15                    # seconds until a command to stop is repeated
TEST = 15
NO_MUSIC = ("media-source://tts", "media-source://camera", "media-source://image", "media-source://ai_task")


def features(state):
    return (state or {}).get("attributes", {}).get("supported_features") or 0


def playable(state):
    """Whether a media player can be told what to play."""
    return bool(features(state) & (PLAY_MEDIA | SOURCE))


class RealSpeakers:
    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.owned = dict(app.state.get("speakers") or {})     # entity -> how it was before; survives a crash
        self.active = {}          # entity -> what is known about our music
        self.stopping = {}        # entity -> [attempts, when to repeat it if there is still music, when it is done]
        self.quieted = set()      # those that were last stopped by us; some report paused then
        self.locks = {}
        self.user = None          # our own user id
        self.testing = {}

    def _state(self, entity):
        return self.ha.states.get(entity) or {}

    def _save(self):
        self.app.state["speakers"] = self.owned
        self.app.save_state()

    def free(self, entity):
        """Nobody is using it."""
        state = self._state(entity)
        if not state or state["state"] in ("unavailable", "unknown", *BUSY):
            return False
        if state["state"] == "paused" and entity not in self.quieted:
            try:
                return time.time() - datetime.fromisoformat(state["last_changed"]).timestamp() > ABANDONED
            except (KeyError, TypeError, ValueError):
                return False
        return True

    def play(self, entity, source, volume, shuffle, insist=False):
        """insist: the user wants it now, also instead of our own music or right after it."""
        again = entity in self.active and self.status(entity) == "ended"
        if insist and (entity in self.active or entity in self.owned and entity in self.quieted and self.stopping.get(entity, [0])[0]):
            self.stopping.pop(entity, None)
        elif not again and (entity in self.active or entity in self.stopping or not self.free(entity)):
            return False
        state, before = self._state(entity), self.owned.get(entity)
        self.active[entity] = {"heard": False, "near_end": False, "gone": None}
        if before is None:
            attributes = state.get("attributes", {})
            self.owned[entity] = {"volume": attributes.get("volume_level"), "shuffle": attributes.get("shuffle"), "off": state["state"] == "off"}
            self._save()                  # before anything is switched
        self.app.spawn(self._start(entity, source, volume, shuffle, self.active[entity]))
        return True

    async def _call(self, entity, service, **data):
        await self.ha.call("call_service", domain="media_player", service=service, service_data=data, target={"entity_id": entity})

    async def _start(self, entity, source, volume, shuffle, entry):
        async with self.locks.setdefault(entity, asyncio.Lock()):
            can = features(self._state(entity))
            try:
                if self.owned.get(entity, {}).get("off") and can & TURN_ON:
                    await self._call(entity, "turn_on")
                    await asyncio.sleep(3)
                if self.active.get(entity) is not entry:
                    return                # already over
                for wanted, service, data in ((can & VOLUME, "volume_set", {"volume_level": volume / 100}),
                                              (can & SHUFFLE and self._state(entity).get("attributes", {}).get("shuffle") is not shuffle, "shuffle_set", {"shuffle": shuffle})):
                    if wanted:
                        try:
                            await self._call(entity, service, **data)
                        except CommandError as err:        # some refuse it while they are idle
                            LOG.info("%s: %s failed: %s", entity, service, err)
                if self.active.get(entity) is not entry:
                    return
                if source["type"] == "source":
                    await self._call(entity, "select_source", source=source["id"])
                else:
                    await self._call(entity, "play_media", media_content_id=source["id"], media_content_type=source["type"])
            except FAILURES as err:
                LOG.warning("Playing %s on %s failed: %s", source["name"], entity, err or type(err).__name__)
                entry["error"] = str(err) or type(err).__name__
                if self.active.get(entity) is entry:
                    entry["gone"] = 0

    def volume(self, entity, volume):
        if entity in self.active:
            self.app.spawn(self._louder(entity, volume, self.active[entity]))

    async def _louder(self, entity, volume, entry):
        async with self.locks.setdefault(entity, asyncio.Lock()):
            if self.active.get(entity) is entry and features(self._state(entity)) & VOLUME:
                try:
                    await self._call(entity, "volume_set", volume_level=volume / 100)
                except FAILURES as err:
                    LOG.warning("%s: volume_set failed: %s", entity, err or type(err).__name__)

    def status(self, entity):
        """on, ended (time for something else) or lost (taken over by somebody, or it does not work)"""
        entry = self.active.get(entity)
        if not entry:
            return "lost"
        if entry["gone"] is not None and time.time() - entry["gone"] > 4:
            if entry["near_end"]:
                return "ended"
        else:
            return "on"                   # also if it was never heard: some speakers hardly report what they do
        self.stop(entity)
        return "lost"

    def changed(self, entity, state):
        entry = self.active.get(entity)
        by = ((state or {}).get("context") or {}).get("user_id")
        if state and state["state"] in BUSY and (entity not in self.stopping or by and by != self.user):
            self.quieted.discard(entity)
        if not entry or not state:
            return
        playing, attributes = state["state"] in BUSY, state.get("attributes", {})
        if entry["heard"] and by and self.user and by != self.user:
            LOG.info("Somebody else is using %s now", entity)
            del self.active[entity]       # their music goes on
            self.owned.pop(entity, None)
            self._save()
        elif playing:
            entry.update(heard=True, gone=None, near_end=False)
            duration, position = attributes.get("media_duration"), attributes.get("media_position")
            entry["ends"] = None
            if isinstance(duration, (int, float)) and isinstance(position, (int, float)) and duration > 0:
                try:                      # the position may be from the start of the piece, even if something else has just changed
                    since = datetime.fromisoformat(attributes["media_position_updated_at"]).timestamp()
                except (KeyError, TypeError, ValueError):
                    since = time.time()
                entry["ends"] = since + duration - position
        elif state["state"] != "paused" and entry["heard"] and entry["gone"] is None:
            entry["gone"] = time.time()
            entry["near_end"] = entry.get("ends") is not None and abs(entry["ends"] - time.time()) < 20

    def stop(self, entity):
        entry = self.active.pop(entity, None)
        if entity in self.owned and entity not in self.stopping:
            self.stopping[entity] = [0, 0, 0]
            # Not heard yet: it may start at any moment, only after it was told to stop.
            late = bool(entry and not entry["heard"] and "error" not in entry)
            self.app.spawn(self._stop(entity, not entry or late or entry["gone"] is None, late))

    async def _stop(self, entity, sounding=True, late=False):
        async with self.locks.setdefault(entity, asyncio.Lock()):
            state, before = self._state(entity), self.owned.get(entity) or {}
            can = features(state)
            try:
                if state.get("state") in BUSY or sounding:
                    service = "media_stop" if can & STOP else "media_pause" if can & PAUSE else "turn_off" if can & TURN_OFF else None
                    if service:
                        if state.get("state") != "paused":       # else somebody has done that at the speaker
                            self.quieted.add(entity)
                        await self._call(entity, service)
                if before.get("volume") is not None and can & VOLUME:
                    await self._call(entity, "volume_set", volume_level=before["volume"])
                if before.get("shuffle") is not None and can & SHUFFLE and self._state(entity).get("attributes", {}).get("shuffle") is not before["shuffle"]:
                    await self._call(entity, "shuffle_set", shuffle=before["shuffle"])
                if before.get("off") and can & TURN_OFF:
                    await self._call(entity, "turn_off")
            except FAILURES as err:
                LOG.warning("Stopping %s failed: %s", entity, err or type(err).__name__)
            now = time.time()
            self.stopping[entity] = [self.stopping.get(entity, [0])[0] + 1, now + (1 if late else AGAIN), now + (STARTING if late else AGAIN)]

    def check(self, now):
        """Whether they are really silent."""
        for entity in [e for e in self.owned if e not in self.active and e not in self.stopping]:
            if self._state(entity).get("state") not in (None, "unavailable", "unknown"):
                self.stop(entity)         # left over from a crash
        for entity, (attempts, repeat, end) in list(self.stopping.items()):
            if not attempts:
                continue                  # not told yet
            if self._state(entity).get("state") in BUSY and attempts < 3:
                if repeat <= now:
                    self.stopping[entity] = [attempts, now + 2 * AGAIN, now + 2 * AGAIN]
                    self.app.spawn(self._stop(entity))
            elif end <= now:
                del self.stopping[entity]
                self.owned.pop(entity, None)
                self._save()

    def release(self):
        for entity in list(self.owned):
            self.stop(entity)

    async def shut_down(self):
        """The app is stopped: silence, and everything as it was."""
        if self.ha.connected and self.owned:
            self.active.clear()
            await asyncio.gather(*(self._stop(e) for e in list(self.owned)))

    # ------------------------------------------------------------- web
    async def get_browse(self, request):
        """What a speaker can play, for choosing."""
        entity, kind, ident = (request.query.get(k, "") for k in ("entity", "type", "id"))
        state = self._state(entity)
        if not entity.startswith("media_player.") or not state:
            raise web.HTTPBadRequest(text="unknown speaker")
        try:
            return web.json_response(await self.browse(entity, kind, ident))
        except FAILURES as err:
            return web.json_response({"error": str(err) or type(err).__name__}, status=502)

    async def browse(self, entity, kind="", ident=""):
        state, items = self._state(entity), []
        if not ident and not kind:
            items = [{"name": s, "type": "source", "id": s, "play": True, "open": False, "kind": "source"} for s in state.get("attributes", {}).get("source_list") or () if isinstance(s, str)]
        if not features(state) & BROWSE:
            return {"items": items, "manual": True, "search": False}
        found = await self.ha.call("media_player/browse_media", entity_id=entity, **({"media_content_type": kind, "media_content_id": ident} if kind or ident else {}))
        return {"items": items + await self._listing(found.get("children")), "manual": False, "search": bool(features(state) & SEARCH)}

    async def _listing(self, children):
        items = [{"name": c.get("title") or "?", "type": c.get("media_content_type") or "music", "id": c.get("media_content_id") or "", "play": bool(c.get("can_play")), "open": bool(c.get("can_expand")),
                  "kind": c.get("media_class"), "inside": c.get("children_media_class"), "image": c.get("thumbnail")}
                 for c in children or () if not str(c.get("media_content_id")).startswith(NO_MUSIC)][:2000]
        await asyncio.gather(*(self._sign(i) for i in items if i["image"]))
        return items

    async def _sign(self, item):
        """Pictures of Home Assistant itself are not public: a browser needs a signed address for them."""
        image = str(item["image"])
        if image.startswith(("https://", "http://")) or image.startswith("/api/") and ("token=" in image or "authSig=" in image):
            return
        item["image"] = None
        if image.startswith("/api/"):
            try:
                item["image"] = (await self.ha.call("auth/sign_path", path=image, expires=3600))["path"]
            except FAILURES:
                pass                      # an icon will do

    async def get_search(self, request):
        """What a speaker finds, for choosing."""
        entity, query = request.query.get("entity", ""), request.query.get("query", "").strip()
        if not entity.startswith("media_player.") or not features(self._state(entity)) & SEARCH or not 0 < len(query) <= 200:
            raise web.HTTPBadRequest(text="unknown speaker or nothing to search")
        try:
            found = await self.ha.call("media_player/search_media", entity_id=entity, search_query=query)
        except FAILURES as err:
            return web.json_response({"error": str(err) or type(err).__name__}, status=502)
        return web.json_response({"items": await self._listing(found.get("result") if isinstance(found, dict) else found), "manual": False, "search": True})

    async def post_test(self, request):
        """A few seconds of a source, or silence again."""
        body = await self.app._json(request)
        entity, source = body.get("entity"), body.get("source")
        room = next((r for r in self.app.config["rooms"] if r["speaker"] == entity), None)
        if not room or not self.ha.connected:
            raise web.HTTPBadRequest(text="unknown speaker")
        if entity in self.testing:
            self.testing.pop(entity).cancel()
            self.stop(entity)
            return web.json_response({"playing": False})
        if source not in room["music"]:
            raise web.HTTPBadRequest(text="unknown source")
        settings = self.app.config["settings"]
        if not self.play(entity, source, room["volume"] or settings["music_volume"], settings["music_shuffle"]):
            return web.json_response({"error": "busy"}, status=409)
        self.testing[entity] = asyncio.create_task(self._end_test(entity, self.active[entity]))
        return web.json_response({"playing": True, "seconds": TEST})

    async def _end_test(self, entity, entry):
        begin = time.time()
        while not entry["heard"] and "error" not in entry and time.time() - begin < STARTING / 2:
            await asyncio.sleep(0.2)
        await asyncio.sleep(TEST if entry["heard"] else 0)
        self.testing.pop(entity, None)
        if self.active.get(entity) is entry:
            self.stop(entity)

    def routes(self):
        return [web.get("/api/music/browse", self.get_browse), web.get("/api/music/search", self.get_search), web.post("/api/music/test", self.post_test)]
