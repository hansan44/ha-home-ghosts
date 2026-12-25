"""Entities the app adds to Home Assistant by itself, so nobody has to create anything by hand.

The switches are helpers (see Switch in main.py). The sensors here are plain states: they need no integration and
no MQTT, but Home Assistant forgets them when it restarts, so they are sent again after every connection.
"""
from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from datetime import datetime, timezone

import aiohttp

LOG = logging.getLogger("entities")
FAILURES = (aiohttp.ClientError, ConnectionError, asyncio.TimeoutError, OSError)
PREFIX = "home_ghosts_"
RETRY = 30


def slug(name):
    name = name.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    return re.sub(r"[^a-z0-9]+", "_", unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()).strip("_")


LETTERS = str.maketrans({"ß": "ss", "æ": "ae", "œ": "oe", "ø": "o", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "ı": "i"})


def helper_id(name):
    """The id Home Assistant gives a new helper of this name. Unlike in the names of our sensors, ü becomes u there, not ue."""
    return re.sub(r"[^a-z0-9]+", "_", unicodedata.normalize("NFKD", name.lower().translate(LETTERS)).encode("ascii", "ignore").decode()).strip("_")


def describe(app):
    """{entity_id: (state, attributes)} as they should be now."""
    t = app.texts
    engine, config, result = app.engine, app.config, {}
    rooms = {r["id"]: r["name"] for r in config["rooms"]}

    def add(domain, key, name, state, icon, **more):
        result[f"{domain}.{PREFIX}{key}"] = (str(state)[:250], {"friendly_name": f"Home Ghosts {name}", "icon": icon, **more})

    add("binary_sensor", "running", t["running"], "on" if engine else "off", "mdi:ghost" if engine else "mdi:ghost-off", device_class="running")
    code = ("home" if app.main.on and app.presence.homes else "off") if not engine else "window" if not any(hours for _, hours in engine.light.values()) else "dark" if engine.dark else "day"
    add("sensor", "status", t["status"], t[code], "mdi:ghost" if engine else "mdi:ghost-off", code=code, lamps=app.enabled, shutters=app.moving, music=app.sounding,
        **({"zones": {z["name"]: "off" if not app.main.on or z["id"] not in app.zones.on else "running" if app.active and z["id"] in app.zones.running else "home" for z in config["zones"]}} if config["zones"] else {}))
    lamps = [(l["entity_id"], r["name"]) for r in config["rooms"] for l in r["lamps"] if engine and app.enabled and app.lamps.on(l["entity_id"])]
    add("sensor", "lamps", t["lamps"], len(lamps), "mdi:lightbulb-group", state_class="measurement", lamps=[e for e, _ in lamps], rooms=sorted({r for _, r in lamps}))
    paused = sorted(app.guard.paused)
    add("sensor", "paused_automations", t["paused"], len(paused), "mdi:robot-off", automations=paused)
    if app.config["settings"]["check_power"] and any(app.power.sensors(e) for e in app.power.lamps):
        silent = sorted(app.power.failed)
        add("binary_sensor", "no_reaction", t["no_reaction"], "on" if silent else "off", "mdi:lightbulb-alert" if silent else "mdi:lightbulb-on", device_class="problem", lamps=silent, names=[app.name_of(e) for e in silent])
    if app.check.result:
        bad, found = app.check.problems(), app.check.result
        add("binary_sensor", "lamp_check", t["lamp_check"], "on" if bad else "off", "mdi:lightbulb-alert" if bad else "mdi:lightbulb-on", device_class="problem",
            checked=found["time"], names=[app.name_of(e) for e in bad], results=found["lamps"])
    if app.music.needed():
        playing = {rooms[r]: s["name"] for r, s in engine.music.playing.items()} if engine else {}
        add("sensor", "music", t["music"], ", ".join(f"{r}: {s}" for r, s in playing.items()) or t["none"], "mdi:music" if playing else "mdi:music-off", playing=playing)
    people = engine.people if engine else {}
    for c in config["persons"]:
        key = base = slug(c["name"]) or c["id"].lower()
        number = 2
        while f"sensor.{PREFIX}{key}" in result:
            key, number = f"{base}_{number}", number + 1
        p = people.get(c["id"])
        activity = "off" if not p else {"sleep": "asleep", "out": "out"}.get(p.mode, "awake")
        state = t["off"] if not p else t["away"] if p.mode == "out" else rooms.get(p.room, "?")
        icon = {"off": "mdi:ghost-off-outline", "asleep": "mdi:sleep", "out": "mdi:walk"}.get(activity, "mdi:ghost-outline")
        until = datetime.fromtimestamp(p.until // 60 * 60, timezone.utc).isoformat() if p else None
        add("sensor", key, c["name"], state, icon, activity=activity, until=until)
    return result


class Entities:
    def __init__(self, app, url, token):
        self.app = app
        self.base = re.sub(r"^ws", "http", url).removesuffix("/websocket").removesuffix("/api") + "/api/states/"
        self.token = token
        self.sent = {}            # what Home Assistant has got since the last connection
        self.pause = 0.0
        self.task = None

    @property
    def known(self):
        """Everything ever added and not yet removed; survives a restart of the app."""
        return set(self.app.state.get("entities", []))

    def reset(self):
        self.sent, self.pause = {}, 0.0

    def check(self, now):
        if not self.app.ha.connected or now < self.pause or self.task and not self.task.done():
            return
        wanted = describe(self.app) if self.app.config["settings"]["publish_entities"] else {}
        changed = {e: v for e, v in wanted.items() if self.sent.get(e) != v}
        gone = self.known - set(wanted)
        if changed or gone:
            self.pause = now + 2          # not every little step on its own
            self.task = asyncio.create_task(self._send(changed, gone, now))

    async def _request(self, session, method, entity, body=None):
        async with session.request(method, self.base + entity, json=body, headers={"Authorization": f"Bearer {self.token}"}) as reply:
            if reply.status >= 400 and not (method == "DELETE" and reply.status == 404):
                raise ConnectionError(f"{entity}: HTTP {reply.status}")

    async def _send(self, changed, gone, now):
        if new := set(changed) - self.known:
            self.app.state["entities"] = sorted(self.known | new)
            self.app.save_state()
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                for entity, (state, attributes) in changed.items():
                    await self._request(session, "POST", entity, {"state": state, "attributes": attributes})
                    self.sent[entity] = (state, attributes)
                for entity in gone:
                    await self._request(session, "DELETE", entity)
                    self.sent.pop(entity, None)
                    self.app.state["entities"] = sorted(self.known - {entity})
                    self.app.save_state()
        except FAILURES as err:
            LOG.warning("Updating the sensors failed: %s", err or type(err).__name__)
            self.pause = now + RETRY

    async def shut_down(self):
        """The app is stopped: what the sensors say is no longer true."""
        if self.task:
            self.task.cancel()
        if not self.app.ha.connected or not self.sent:
            return
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=4)) as session:
                await asyncio.gather(*(self._request(session, "POST", e, {"state": "unavailable", "attributes": {k: a[k] for k in ("friendly_name", "icon")}}) for e, (_, a) in self.sent.items()))
        except FAILURES as err:
            LOG.warning("Updating the sensors failed: %s", err or type(err).__name__)

    def listing(self):
        """For the settings: everything that was added."""
        switches = [{"entity_id": s.helper, "name": self.app.ha.states.get(s.helper, {}).get("attributes", {}).get("friendly_name") or s.name} for s in self.app.switches if s.helper]
        switches += [{"entity_id": e, "name": self.app.name_of(e)} for e in self.app.ready.made]
        return switches + [{"entity_id": e, "name": a["friendly_name"]} for e, (_, a) in self.sent.items()]
