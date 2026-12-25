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
from brightness import Brightness
from darkness import Darkness
from engine import Engine
from entities import Entities
from flicker import Flicker, dimmable
from follow import Follow, used
from guard import Guard
from ha import CommandError, HomeAssistant
from lampcheck import LampCheck
from learnjob import LearnJob
from livetest import LiveSpeakers, LiveTest
from meddle import Meddle
from model import COLORS, PROFILE_SCALE, PROFILES, ROOM_TYPES, ConfigError, default_config, normalize, suggested_days, treated_as
from power import PowerCheck, is_power, sensor_of
from presence import Presence
from problems import Problems
from ready import Ready
from saves import Saves
from scope import scoped
from shutters import RealShutters, VirtualShutters, usable
from speakers import RealSpeakers, playable
from sun import elevation
from switches import Switch, Zones, sweep
from texts import LANGUAGES, texts

LOG = logging.getLogger("main")
STATIC = Path(__file__).parent / "static"
INGRESS_PROXY = "172.30.32.2"
RETRY_DELAYS = (10, 30, 90)
COOLDOWN = 300                # seconds until a lamp that did not go off is tried again
BOUNCE = 6                    # seconds after our command to switch on in which a lamp may wrongly report off
UNHEARD, TELL = 30, 5         # seconds in which such a lamp may go away because it has not heard the command to go off, and how often it is told at most
HELPER_RETRY = 15
LATE, FORGET = 300, 86400     # seconds a lamp may be unavailable until it is no longer switched on, or off
PREVIEW_SPEEDS = (1, 30, 120, 600)
PATIENCE = 5                  # seconds a browser may take for a message


class RealLamps:
    """Switches lamps in Home Assistant, repeats lost commands, remembers what it switched on."""

    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.owned = set(app.state.get("owned", []))
        self.told = {}            # entity -> (on, time) of our last command
        self.wanted = {}          # entity -> [on, attempt, time of next check, since when it is unavailable]
        self.resting = {}         # entity -> until when a lamp that did not go off is left alone
        self.shone = set()        # lamps that have reported on
        self.doubted = set(app.state.get("doubted", []))       # lamps that report off, but are taken to be on
        self.ended = {}           # entity -> (when it was told to go off after that, how often)

    def on(self, entity):
        """Whether a lamp is on. Some report off a moment after they were switched on, although they shine."""
        current = self.ha.on(entity)
        return True if current is False and entity in self.doubted else current

    def noticed(self, entity, state):
        """An off that follows from our own command to switch on is not believed until the lamp is told to go off, or reports on again."""
        current = self.ha.on(entity)
        if current is None and entity in self.ended and not self.wanted.get(entity, [False])[0]:
            at, times = self.ended[entity]
            if time.time() - at < UNHEARD and times < TELL:        # once more when it is back
                self.doubted.add(entity)
                self.owned.add(entity)
                self.wanted[entity] = [False, 0, time.time() + RETRY_DELAYS[0], time.time()]
                self.app.save_state()
        elif current:
            self.shone.add(entity)
            if entity in self.doubted:
                self.doubted.discard(entity)
                self.app.save_state()
        elif current is False and entity in self.shone:
            self.shone.discard(entity)
            told, at = self.told.get(entity, (False, 0))
            if told and time.time() - at < BOUNCE and self.ha.user and (state.get("context") or {}).get("user_id") == self.ha.user:
                self.doubted.add(entity)
                self.app.save_state()          # survives a crash

    def loose(self, now):
        """Lamps still on that nobody is about to switch off, apart from those that did not react a moment ago."""
        return {e for e in self.owned if e not in self.wanted and self.resting.get(e, 0) <= now}

    def get(self, entity):
        current = self.on(entity)
        if current is not None and entity in self.wanted:
            return self.wanted[entity][0]
        return current

    def set(self, entity, on):
        self.resting.pop(entity, None)
        self.app.power.expect(entity, on, time.time())
        there = self.ha.on(entity) is not None
        self.wanted[entity] = [on, 0, time.time() + RETRY_DELAYS[0], None if there else time.time()]
        if on:
            self.owned.add(entity)
            self.app.save_state()  # before switching: survives a crash
        if there:
            self._send(entity, on)

    def _send(self, entity, on):
        self.app.spawn(self.call(entity, on, self.app.flicker.dimmed(entity, time.time()) if on else None))

    async def call(self, entity, on, look=None):
        """look: brightness and colour to switch it on with."""
        self.told[entity] = on, time.time()
        if on:
            self.ended.pop(entity, None)
        try:
            await self.ha.call("call_service", domain="light" if look else "homeassistant",
                               service="turn_on" if on else "turn_off", target={"entity_id": entity}, **({"service_data": look} if look else {}))
            if not on and not self.told[entity][0] and entity in self.doubted:       # unless it is to be on again by now
                self.doubted.discard(entity)
                at, times = self.ended.get(entity, (0, 0))
                self.ended[entity] = time.time(), times + 1 if time.time() - at < 600 else 1
                self.app.save_state()
        except (CommandError, ConnectionError, asyncio.TimeoutError) as err:
            LOG.warning("Switching %s %s failed: %s", entity, "on" if on else "off", err or type(err).__name__)

    def changed(self, entity):
        current = self.on(entity)
        if current is None:
            return
        if entity in self.wanted and self.wanted[entity][0] == current:
            del self.wanted[entity]
        if not current and entity in self.owned and entity not in self.wanted:
            self.owned.discard(entity)
            self.app.save_state()

    def check(self, now):
        for entity, entry in list(self.wanted.items()):
            on, attempt, due, gone = entry
            current = self.on(entity)
            if current == on:
                self.changed(entity)
            elif current is None:          # no use in sending anything until it is back
                entry[3] = gone or now
                if now - entry[3] > (LATE if on else FORGET):
                    del self.wanted[entity]
                    if not on:
                        self.owned.discard(entity)
            elif gone:                     # one more try
                entry[1:] = [len(RETRY_DELAYS) - 1, now + RETRY_DELAYS[-1], None]
                self._send(entity, on)
            elif due <= now:
                if attempt + 1 >= len(RETRY_DELAYS):
                    LOG.warning("%s does not react, giving up", entity)
                    del self.wanted[entity]
                    if not on:
                        self.resting[entity] = now + COOLDOWN
                    self.changed(entity)
                else:
                    entry[1], entry[2] = attempt + 1, now + RETRY_DELAYS[attempt + 1]
                    self._send(entity, on)

    def release(self, entities=None):
        """Switch off lamps that the simulation had switched on."""
        if entities is not None and not self.owned & entities:
            return                # called every second: nothing to do, nothing to store
        for entity in sorted(self.owned if entities is None else self.owned & entities):
            if self.app.presence.with_people(entity):      # real people take over the light they are using
                self.owned.discard(entity)
                self.wanted.pop(entity, None)
            elif self.on(entity) is not False or self.wanted.get(entity, [False])[0]:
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
        self.saves = Saves(self)
        self.main = Switch(self, "", "Home Ghosts")      # everything; below: modules
        self.shutters = Switch(self, "shutters_", "Home Ghosts Shutters")
        self.shutters.needed = lambda: any(r["covers"] for r in self.config["rooms"])
        self.music = Switch(self, "music_", "Home Ghosts Music")
        self.music.needed = lambda: any(r["speaker"] and r["music"] for r in self.config["rooms"])
        self.tasks = set()
        self.wake = asyncio.Event()
        self.zones = None
        if not self.state.get("main_switch"):          # before 0.16 every module ran by itself
            self.state["main_switch"] = True
            if not self.main.on and any(s.on and s.needed() for s in self.switches):
                self.config["settings"]["module_lamps"] = False
                self._store("config.json", self.config)
                self.main.on = self.main.wish = True
        self.zones = Zones(self)
        self.ready = None
        self.lost = set()                  # lamps that are unavailable
        self.scope = (None, None)          # what takes part at the moment, see current()
        self.guard = None
        self.ha = HomeAssistant(url, token, self.ha_ready, self.ha_state, lambda *event: self.guard.triggered(*event), self.ha_event)
        self.lamps, self.covers, self.speakers = RealLamps(self), RealShutters(self), RealSpeakers(self)
        self.guard, self.flicker, self.problems = Guard(self), Flicker(self), Problems(self)
        self.brightness = Brightness(self)
        self.power = PowerCheck(self)
        self.ready, self.presence, self.darkness = Ready(self), Presence(self), Darkness(self)
        self.entities = Entities(self, url, token)
        self.labels = []
        self.registry_old = None           # since when what is known of the entity registry is out of date
        self.lit = False          # the simulation has been in charge of the lamps
        self.engine = self.preview = self.simulated = None
        self.learn = LearnJob(self)
        self.livetest, self.check = LiveTest(self), LampCheck(self)
        self.begun = None                  # zones that were on in the last round
        self.existed = frozenset()         # and those that were there at all
        self.to_check = frozenset()        # those switched on whose lamps are still to be checked
        self.follow, self.meddle = Follow(self), Meddle(self)
        self.preview_speed = 120
        self.preview_idle = 0
        self.tz, self.lat, self.lon, self.language = ZoneInfo("UTC"), 50.0, 10.0, "en"
        self.clients = {}                  # open pages -> their connection
        self.sending = set()               # those that have not taken the last message yet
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
    def switches(self):
        return (self.main, self.shutters, self.music, *(self.zones.switches.values() if self.zones else ()))

    def current(self):
        """The setup without the zones that are off and the lamps that are not in use."""
        out = frozenset(self.ready.out())
        key = self.rev, self.zones.running, out
        if self.scope[0] != key:
            self.scope = key, scoped(self.config, self.zones.running, out)
        return self.scope[1]

    def plan(self, zones=None):
        """What would take part if just these zones were on (None: all)."""
        return scoped(self.config, zones, frozenset(self.ready.out()))

    @property
    def active(self):
        """Whether anything is to be simulated: the main switch is on, and with zones at least one of them.
        While people who are to pause it are at home, nothing is."""
        return self.main.on and "" not in self.presence.homes and (self.zones.running is None or bool(self.zones.running))

    @property
    def enabled(self):
        """Whether the simulation is in charge of the lamps."""
        return self.active and self.config["settings"]["module_lamps"]

    @property
    def helper(self):
        return self.main.helper

    @property
    def moving(self):
        """Whether the shutter module is at work."""
        return self.active and self.shutters.on and self.shutters.needed()

    @property
    def running(self):
        return self.enabled or self.moving or self.sounding

    @property
    def sounding(self):
        """Whether the music module is at work."""
        return self.active and self.music.on and self.music.needed()

    def save_state(self):
        self.state.update({s.key_on: s.on for s in self.switches}, owned=sorted(self.lamps.owned), doubted=sorted(self.lamps.doubted), watts=self.power.usual, power_delays=self.power.delays, no_reaction=self.power.failed)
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
        if self.engine:                    # otherwise nobody stops its music if the simulation is off by now
            self.speakers.release()
        self.engine = None
        self.lost = {e for e in self.power.lamps if self.ha.on(e) is None}       # after a start of Home Assistant many lamps appear later
        self.presence.look()
        self.guard.look()
        for switch in self.switches:
            switch.helper = None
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
            await sweep(self)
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
            if state and self.moving and state["state"] in ("opening", "closing", "open", "closed") and not self.covers.delegated(entity) and any(entity in r["covers"] for r in self.current()["rooms"]):
                self.guard.cover_moved(entity, state)
        self.lamp_lost(entity)
        self.lamps.noticed(entity, state or {})
        if entity in self.power.lamps:
            self.presence.lamp(entity, state or {})
        if entity in self.lamps.wanted or entity in self.lamps.owned:
            if self.enabled and self.engine and self.lamps.on(entity) is False and self.lamps.wanted.get(entity, [True])[0] and not self.presence.with_people(entity) \
                    and self.guard.lamp_off(entity, state):
                self.engine.repair(entity)
            self.lamps.changed(entity)
        self.wake.set()

    def ha_event(self, kind, data):
        if kind == "entity_registry_updated":          # e.g. a label
            self.registry_old = self.registry_old or time.time()
        elif kind == "home_ghosts_check_lamps":        # the way for automations and dashboards
            wanted = str(data.get("zone") or "").casefold()
            zones = {z["id"] for z in self.config["zones"] if wanted in (z["id"].casefold(), z["name"].casefold())}
            if wanted and not zones:
                LOG.warning("Lamp check: unknown zone %s", data.get("zone"))
            elif not self.check.start(zones or None):
                LOG.warning("The lamp check cannot start now")

    async def _read_registry(self):
        try:
            self.power.entries = {e["entity_id"]: e for e in await self.ha.call("config/entity_registry/list")}
            self.wake.set()
        except (CommandError, ConnectionError, asyncio.TimeoutError) as err:
            LOG.warning("Reading the entity registry failed: %s", err or type(err).__name__)

    def lamp_lost(self, entity):
        """Who is in the room of a lamp that is available again may want to use it."""
        if entity.startswith(("light.", "switch.")):
            if self.ha.on(entity) is None:
                self.lost.add(entity)
            elif entity in self.lost:
                self.lost.discard(entity)
                if self.enabled and self.engine:
                    self.engine.repair(entity)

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
                "group": bool(attrs.get("entity_id") or attrs.get("is_hue_group")), "lamp": lamp_likeness(eid, state, entry, devices.get(entry.get("device_id"))), "dim": dimmable(eid, state),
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
        try:
            self.labels = [{"id": l["label_id"], "name": l["name"]} for l in await self.ha.call("config/label_registry/list")]
        except CommandError:                  # before 2024.4
            self.labels = []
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
                self.zones.check(now)
                self._drive(now)
                self.entities.check(now)
                self.problems.check(now)
                if self.preview:
                    self._drive_preview(min(now - last, 1))
                self.livetest.check(now)
                if self.ha.connected and self.registry_old and now - self.registry_old > 3:       # changes come in bunches
                    self.registry_old = None
                    self.spawn(self._read_registry())
                if self.ha.connected and (self._missing() or self.state.get("unused_helpers")) and now > retry_helper:
                    retry_helper = now + HELPER_RETRY
                    self.spawn(self._retry_helper())
                self._broadcast({"type": "live", **self.live()})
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
        self.presence.check(now)
        self.darkness.now = now
        self.guard.check(now)
        self.flicker.check(now)
        self.brightness.check(now)
        self._begin()
        if self.livetest.busy:
            return
        loose = self.lamps.loose(now)
        if not self.enabled and (self.lit or loose):
            if self.engine:
                self.speakers.release()
            self.lamps.release(None if self.lit else loose)
            self.lit, self.engine = False, None
        config = self.current()
        if self.enabled:                   # lamps of zones that have been switched off
            self.lamps.release(loose - {l["entity_id"] for r in config["rooms"] for l in r["lamps"]})
        if not self.running:
            if self.engine:
                self.speakers.release()
            self.engine = None
            return
        if self.engine is None or self.enabled and not self.lit:
            # Shutters without light: the people are needed all the same, their lamps are not real.
            self.lit = self.enabled
            self.speakers.release()
            self.simulated = config
            self.engine = Engine(config, self.lamps if self.enabled else PreviewLamps(), self.tz, self.lat, self.lon, now, covers=self.covers, speakers=self.speakers, sense=self.darkness, occupied=self.presence.rooms)
        if self.simulated is not config:   # a zone has been switched on or off
            self.simulated = config
            self.engine.update_config(config, now)
        self.engine.hands = self.presence.hands
        self.engine.occupy(self.presence.rooms)
        self.engine.shutters.active, self.engine.music.active = self.moving, self.sounding
        self.engine.step(now)

    def _begin(self):
        """On request the lamps are checked whenever the simulation, or a zone, is switched on; not when the app starts, nor for a zone that has just been
        created. While people at home pause it, the check waits for them to leave."""
        exist = frozenset(self.zones.switches) or frozenset([""])
        now = (exist if self.zones.on is None else self.zones.on) if self.main.on else frozenset()
        before, known = (now, exist) if self.begun is None else (self.begun, self.existed)
        self.begun, self.existed = now, exist
        wanted = self.config["settings"]["check_at_start"] and self.config["settings"]["module_lamps"]
        self.to_check = (self.to_check | now - before if wanted else frozenset()) & known & now
        due = self.to_check & (exist if self.zones.running is None else self.zones.running) if self.active else frozenset()
        if due:
            self.to_check -= due
            self.check.start(None if self.zones.on is None else due)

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
        # Those the test switches off are switched on again afterwards. They are still ours then. A test may start while the last one is putting things back.
        self.state["was_owned"] = sorted(self.lamps.owned | set(self.state.get("was_owned", ())))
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
        if day is not None:                # the next one that counts as this weekday
            now += timedelta(days=next((d for d in range(366) if treated_as(self.config["day_as"], now + timedelta(days=d)) == day), 0))
        self.preview_speed, self.preview_idle = speed, 0
        self.preview = Engine(self.plan(), PreviewLamps(), self.tz, self.lat, self.lon,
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
        self.zones.sync()
        self.ready.tidy()
        if self.engine:
            self.simulated = self.current()
            self.engine.update_config(self.simulated, time.time())
        if self.preview:
            self.preview.update_config(self.plan(), self.preview.now)
        self.lamps.release(before - after)
        if self.ha.connected:
            self.presence.look()
        if self.ha.connected and self._missing():
            self.spawn(self._retry_helper())

    # ------------------------------------------------------------------ web
    def live(self):
        engine = self.preview or self.engine
        lamps = [l["entity_id"] for r in self.config["rooms"] for l in r["lamps"]]
        on = self.preview.lamps.get if self.preview else self.lamps.on
        closed = self.preview.shutters.covers.get if self.preview else self.covers.get       # percent
        return {
            "enabled": self.main.on, "zones": self.zones.live(), "connected": self.ha.connected, "helper": self.helper,
            "preview": self.preview_speed if self.preview else None, "live": self.livetest.on, "restoring": self.livetest.ending is not None, "rev": self.rev, "learn": self.learn.status(),
            "on": [e for e in lamps if on(e)],
            "no_reaction": self.power.failed, "out": self.ready.out(), "check": self.check.live(),
            "occupied": sorted(self.presence.rooms), "hands": sorted(self.presence.hands), "home": "" in self.presence.homes, "darkness": self.darkness.live(),
            "shutters": {"on": self.shutters.on, "helper": self.shutters.helper},
            "closed": {c: closed(c) for r in self.config["rooms"] for c in r["covers"]},
            "moving": {} if self.preview else self.covers.moving(),
            "music": {"on": self.music.on, "helper": self.music.helper, "playing": {r: s["name"] for r, s in engine.music.playing.items()} if engine else {}},
            "paused": sorted(self.guard.paused), "follow": self.follow.live(),
            "states": self._states(), "meddle": self.meddle.live(),
            "missing": [e for e in lamps if self.ha.connected and self.ha.on(e) is None],
            "entities": self.entities.listing(),
            "sim": engine.snapshot() if engine else None,
        }

    def _states(self):
        """What the entities say that conditions of the setup depend on."""
        everywhere = [self.config, *self.config["zones"]]
        wanted = {e for part in everywhere for e in used(part["follow"]["rule"])} | {part["rules"]["darkness"]["entity"] for part in everywhere if part["rules"].get("darkness")}
        return {e: self.ha.states[e]["state"][:100] if e in self.ha.states else None for e in sorted(wanted)}

    def _broadcast(self, message):
        """To all open pages, without waiting for any of them. Who is slow gets the next message."""
        for ws in self.clients.keys() - self.sending:
            self.sending.add(ws)
            self.spawn(self._send(ws, message))

    async def _send(self, ws, message):
        try:
            await asyncio.wait_for(ws.send_json(message), PATIENCE)
        except (ConnectionError, RuntimeError, asyncio.TimeoutError):
            connection = self.clients.pop(ws, None)
            if connection:
                connection.abort()         # the page notices and connects again
        finally:
            self.sending.discard(ws)

    async def get_bootstrap(self, _request):
        entities, covers, speakers, areas, error = [], [], [], [], None
        try:
            entities, covers, speakers, areas = await self.lamp_choices()
        except (CommandError, ConnectionError, asyncio.TimeoutError) as err:
            error = str(err) or type(err).__name__
        targets = await self.problems.targets() if not error else []
        return web.json_response({
            "config": self.config, "rev": self.rev, "types": {t: suggested_days(t) for t in ROOM_TYPES}, "colors": COLORS,
            "profiles": {t: [v / PROFILE_SCALE for v in p] for t, p in PROFILES.items()},
            "entities": entities, "covers": covers, "speakers": speakers, "areas": areas, "labels": self.labels, "power": sorted(({"entity_id": e, "name": self.name_of(e)} for e, s in self.ha.states.items() if is_power(s)), key=lambda s: s["name"].casefold()), "error": error, "language": self.language, "languages": LANGUAGES,
            "time_zone": str(self.tz), "speeds": PREVIEW_SPEEDS, "notify": targets, "live": self.live()})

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
        switch = getattr(self, part) if part in ("main", "shutters", "music") else self.zones.switches.get(part.removeprefix("zone:")) if isinstance(part, str) else None
        if not switch:
            raise web.HTTPBadRequest(text="unknown part")
        if not isinstance(on, bool):
            raise web.HTTPBadRequest(text="on must be true or false")
        try:
            await switch.switch(on)
        except (CommandError, ConnectionError, asyncio.TimeoutError) as err:
            return web.json_response({"error": str(err) or type(err).__name__}, status=502)
        return web.json_response({"on": on})

    async def post_lamp_switch(self, request):
        """Creates a switch that tells whether a lamp is set up."""
        lamp = (await self._json(request)).get("lamp")
        if not isinstance(lamp, str) or not any(l["entity_id"] == lamp for r in self.config["rooms"] for l in r["lamps"]):
            raise web.HTTPBadRequest(text="unknown lamp")
        try:
            return web.json_response({"entity": await self.ready.create(lamp)})
        except (CommandError, ConnectionError, asyncio.TimeoutError) as err:
            return web.json_response({"error": str(err) or type(err).__name__}, status=502)

    async def post_check(self, request):
        zone = (await self._json(request)).get("zone")
        if zone is not None and zone not in [z["id"] for z in self.config["zones"]]:
            raise web.HTTPBadRequest(text="unknown zone")
        if not self.check.start(None if zone is None else {zone}):
            return web.json_response({"error": "busy"}, status=409)
        return web.json_response({})

    async def post_preview(self, request):
        body = await self._json(request)
        speed, start = body.get("speed", self.preview_speed), body.get("start")
        day, live = body.get("day"), body.get("live", self.livetest.on)
        if speed not in PREVIEW_SPEEDS or not (start is None or (type(start) is int and 0 <= start <= 23)) \
                or not (day is None or (type(day) is int and 0 <= day <= 6)):
            raise web.HTTPBadRequest(text="invalid speed, start or day")
        if live is True and self.check.running:
            return web.json_response({"error": "busy"}, status=409)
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
        self.clients[ws] = request.transport
        self.wake.set()
        try:
            async for _ in ws:
                pass
        finally:
            self.clients.pop(ws, None)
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
            web.put("/api/config", self.put_config), web.post("/api/switch", self.post_switch), web.post("/api/lamp_switch", self.post_lamp_switch), web.post("/api/check", self.post_check), web.post("/api/meddle", self.meddle.post), web.post("/api/notify_test", self.problems.post_test),
            web.post("/api/preview", self.post_preview), web.get("/api/live", self.get_live),
            web.get("/api/automations", self.guard.get), web.get("/api/entities", self.follow.get_entities), *self.learn.routes(), *self.saves.routes(), *self.speakers.routes(), web.static("/static", STATIC)])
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
    app.brightness.shut_down()
    try:
        await asyncio.wait_for(asyncio.gather(app.livetest.shut_down(), app.guard.stop(), app.speakers.shut_down(), app.problems.shut_down(), app.entities.shut_down()), 5)
    except asyncio.TimeoutError:
        LOG.warning("Paused automations and speakers will be put back at the next start")


if __name__ == "__main__":
    asyncio.run(main())
