"""Small Home Assistant WebSocket client that keeps the states of lamps up to date."""
from __future__ import annotations

import asyncio
import logging

import aiohttp

LOG = logging.getLogger("ha")
EVENTS = ("entity_registry_updated", "home_ghosts_check_lamps")         # further events the app wants to know about


class CommandError(Exception):
    def __init__(self, error):
        super().__init__(error.get("message", "unknown error"))
        self.code = error.get("code")


class HomeAssistant:
    CommandError = CommandError

    def __init__(self, url, token, on_ready, on_state, on_automation, on_event=lambda kind, data: None):
        self.url, self.token = url, token
        self.on_ready, self.on_state, self.on_automation, self.on_event = on_ready, on_state, on_automation, on_event
        self.states = {}
        self.connected = False
        self.user = None          # our own user id
        self._ws = None
        self._id = 0
        self._waiting = {}
        self._newer = set()       # entities that have changed while the connection was being set up

    async def run(self):
        delay = 2
        while True:
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.ws_connect(self.url, heartbeat=30, max_msg_size=0) as ws:
                        await self._authenticate(ws)
                        delay = 2
                        await self._serve(ws)
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ConnectionError) as err:
                LOG.warning("Home Assistant connection failed: %s", err or type(err).__name__)
            except Exception:  # whatever it is: without this loop nothing works any more
                LOG.exception("Unexpected error, connecting again")
            finally:
                self._drop()
            LOG.info("Reconnecting in %s s", delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    async def _authenticate(self, ws):
        try:
            await ws.receive_json(timeout=15)
            await ws.send_json({"type": "auth", "access_token": self.token})
            reply = await ws.receive_json(timeout=15)
        except TypeError:         # what aiohttp raises when anything but text arrives
            raise ConnectionError("closed while logging in") from None
        if reply.get("type") != "auth_ok":
            raise ConnectionError(f"authentication rejected: {reply.get('message')}")

    async def _serve(self, ws):
        self._ws = ws
        setup = asyncio.create_task(self._setup())
        try:
            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    continue
                data = msg.json()
                if data["type"] == "result":
                    future = self._waiting.pop(data["id"], None)
                    if future and not future.done():
                        if data["success"]:
                            future.set_result(data.get("result"))
                        else:
                            future.set_exception(CommandError(data.get("error") or {}))
                elif data["type"] == "event":
                    self._event(data["event"])
                if setup.done() and setup.exception():
                    raise ConnectionError(f"setup failed: {setup.exception()}")
        finally:
            setup.cancel()
            await asyncio.gather(setup, return_exceptions=True)

    async def _setup(self):
        # Subscribe first, so no change between the two calls is lost. What such a change says is newer than the snapshot.
        self._newer.clear()
        await self.call("subscribe_events", event_type="state_changed")
        await self.call("subscribe_events", event_type="automation_triggered")
        for kind in EVENTS:
            await self.call("subscribe_events", event_type=kind)
        for state in await self.call("get_states"):
            if state["entity_id"] not in self._newer:
                self.states[state["entity_id"]] = state
        try:
            self.user = (await self.call("auth/current_user")).get("id")
        except (CommandError, AttributeError):
            self.user = None
        self.connected = True
        LOG.info("Connected to Home Assistant")
        await self.on_ready()

    def _event(self, event):
        data = event.get("data", {})
        if event.get("event_type") == "automation_triggered":
            self.on_automation(data, event.get("context") or {})
            return
        if event.get("event_type") in EVENTS:
            self.on_event(event["event_type"], data)
            return
        entity, new = data.get("entity_id"), data.get("new_state")
        if not entity:
            return
        if not self.connected:
            self._newer.add(entity)
        if new is None:
            self.states.pop(entity, None)
        else:
            self.states[entity] = new
        self.on_state(entity, new)

    def _drop(self):
        self.connected, self._ws = False, None
        self.states.clear()
        for future in self._waiting.values():
            if not future.done():
                future.set_exception(ConnectionError("connection lost"))
        self._waiting.clear()

    async def call(self, type_, timeout=30, **data):
        if self._ws is None:
            raise ConnectionError("not connected")
        self._id += 1
        number = self._id
        future = self._waiting[number] = asyncio.get_running_loop().create_future()
        try:
            await self._ws.send_json({"id": number, "type": type_, **data})
            return await asyncio.wait_for(future, timeout)
        finally:
            self._waiting.pop(number, None)

    def on(self, entity):
        """True/False, or None if the entity is missing or unavailable."""
        return {"on": True, "off": False}.get(self.states.get(entity, {}).get("state"))
