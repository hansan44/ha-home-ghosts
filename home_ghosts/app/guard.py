"""Pauses automations while the simulation is running, and starts them again afterwards.

Those the user chose, and on request those that are caught switching off a lamp of the simulation.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque

from aiohttp import web

from analyze import RECOMMENDED, Home, analyse, by_hand
from ha import CommandError

LOG = logging.getLogger("guard")
FAILURES = (CommandError, ConnectionError, asyncio.TimeoutError)
MEMORY = 3600                 # seconds; automations may wait before they act
NEARBY = 10                   # seconds; for lamps that report changes without saying who caused them
RETRY = 30
SETTLE = 5


class Guard:
    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.paused = set(app.state.get("paused", []))
        self.confirmed = set()    # really off, so "on" means that somebody switched it on again
        self.exempt = set()       # switched on again by hand: left alone until the next start
        self.seen = {}            # automation -> {"entities", "kind", "time"}
        self.related = {}         # automation -> entities it refers to
        self.findings = {}        # automation -> score and reasons
        self.looked = (None, 0)   # setup and time of the last look-up
        self.ready = False        # a look-up has been made: it is known what must not be paused
        self.modes = {}
        self.runs = deque(maxlen=300)
        self.sent = {}            # automation -> (on, time) of the last command

    @property
    def running(self):
        return self.ha.connected and (self.app.running or self.app.livetest.on)

    @property
    def catching(self):
        return self.app.config["settings"]["pause_automations"]

    def _locked(self, automation):
        """It switches the simulation itself: without it, the simulation might never end."""
        return self.findings.get(automation, {}).get("locked", False)

    def _concerns(self, automation):
        """With zones: whether it has to do with one that is being simulated. Where people live, everything goes on as usual."""
        touched = self.related.get(automation)
        if self.app.zones.on is None or not touched:
            return True
        return any(e in touched for r in self.app.current()["rooms"] for e in (*(l["entity_id"] for l in r["lamps"]), *r["covers"], r["speaker"]))

    def _save(self):
        self.app.state["paused"] = sorted(self.paused)
        self.app.save_state()

    # ------------------------------------------------------------- who did it?
    def triggered(self, data, context):
        if data.get("entity_id"):
            self.runs.append((time.time(), context.get("id"), data["entity_id"], data.get("source")))

    def _cause(self, entity, state):
        """(automation, trigger) behind a change, or None."""
        context, now = state.get("context") or {}, time.time()
        ids = {context.get("id"), context.get("parent_id")} - {None}
        recent = [r for r in reversed(self.runs) if now - r[0] < MEMORY]
        for _, run, automation, source in recent:
            if run in ids:
                return automation, source
        if not context.get("user_id") and not context.get("parent_id"):
            for started, _, automation, source in recent:
                if now - started < NEARBY and entity in self.related.get(automation, ()):
                    return automation, source
        return None

    def _remember(self, automation, entity, kind):
        entry = self.seen.setdefault(automation, {"entities": set(), "kind": kind, "time": 0})
        entry["entities"].add(entity)
        entry.update(kind=kind, time=time.time())

    def lamp_off(self, entity, state):
        """A lamp went off that the simulation wants to be on. Returns True if that is not to happen again."""
        cause = self._cause(entity, state)
        if not cause:
            return False
        automation, source = cause
        mode = self.app.config["automations"].get(automation)
        hand = by_hand(source) and mode != "always"
        self._remember(automation, entity, "hand" if hand else "off")
        if not hand and self.running:
            self.app.problems.once("automation", automation)
        if hand or mode == "never" or not self.running or not (self.catching or mode == "always") or automation in self.exempt or self._locked(automation):
            return False
        LOG.info("%s switched off %s, pausing it while the simulation is running", automation, entity)
        self._pause(automation)
        return True

    def cover_moved(self, entity, state):
        """Only shown: the automation may protect the shutters from wind or frost."""
        cause = self._cause(entity, state)
        if cause:
            self._remember(cause[0], entity, "cover")
            if self.running and not by_hand(cause[1]):
                self.app.problems.once("automation", cause[0])

    # ------------------------------------------------------------- pause and resume
    def _pause(self, automation):
        self.paused.add(automation)
        self._save()              # before switching: survives a crash
        self._command(automation, False)

    def _command(self, automation, on):
        self.sent[automation] = on, time.time()
        self.app.spawn(self._switch(automation, on))

    async def _switch(self, automation, on):
        try:
            await self.ha.call("call_service", domain="automation", service="turn_on" if on else "turn_off", target={"entity_id": automation})
            return True
        except FAILURES as err:
            LOG.warning("Switching %s %s failed: %s", automation, "on" if on else "off", err or type(err).__name__)
            return False

    def look(self):
        """Which of the paused automations are off, after connecting."""
        self.confirmed = {a for a in self.paused if self.ha.on(a) is False}

    def changed(self, automation):
        if automation not in self.paused:
            return
        if self.ha.on(automation) is False:
            self.confirmed.add(automation)
        elif self.ha.on(automation) and automation in self.confirmed:
            by_us = self.sent.get(automation, (False,))[0]
            self._forget(automation)
            if self.running and not by_us:
                self.exempt.add(automation)

    def _forget(self, automation):
        self.paused.discard(automation)
        self.confirmed.discard(automation)
        self.sent.pop(automation, None)
        self._save()

    def check(self, now):
        if not self.ha.connected:
            return
        modes, running = self.app.config["automations"], self.running
        for automation in self.exempt.copy():
            if modes.get(automation) != self.modes.get(automation):
                self.exempt.discard(automation)          # the user has changed their mind
        self.modes = dict(modes)
        if running and (self.catching or "always" in modes.values()) and (self.looked[0] != self.app.rev or now - self.looked[1] > 3600):
            self.looked = self.app.rev, now
            self.app.spawn(self._look_up_quietly())
        if running and self.ready:
            for automation, mode in modes.items():
                if mode == "always" and not self._locked(automation) and self._concerns(automation) and automation not in self.paused | self.exempt and self.ha.on(automation):
                    self._pause(automation)
        if not running:
            self.exempt.clear()
        for automation in sorted(self.paused):
            mode = modes.get(automation)
            caught = self.catching and mode != "never" and self.seen.get(automation, {}).get("kind") == "off"
            resume = not running or self._locked(automation) or not self._concerns(automation) or not (mode == "always" or caught)
            on, (command, sent) = self.ha.on(automation), self.sent.get(automation, (None, 0))
            if on is None:
                continue          # Home Assistant is still starting, or the automation is gone
            if resume and on:
                if now - sent > SETTLE:          # not while a command to pause is still on its way
                    self._forget(automation)
            elif on is not resume and (command is not resume or now - sent > RETRY):
                self._command(automation, resume)

    async def stop(self):
        """The app is shut down: nothing stays paused."""
        if self.ha.connected and self.paused:
            paused = sorted(self.paused)                     # those that are on again leave the set meanwhile
            done = await asyncio.gather(*(self._switch(a, True) for a in paused))
            self.paused -= {a for a, ok in zip(paused, done) if ok}
            self._save()

    # ------------------------------------------------------------- web
    async def look_up(self):
        """Automations that refer to lamps or shutters of the setup, and how much each is likely to interfere."""
        related = {}
        for entity in [e for r in self.app.config["rooms"] for e in [*(l["entity_id"] for l in r["lamps"]), *r["covers"]]]:
            found = await self.ha.call("search/related", item_type="entity", item_id=entity)
            for automation in found.get("automation", []):
                related.setdefault(automation, set()).add(entity)
        findings = await self._analyse()
        for automation, finding in findings.items():
            if finding["entities"]:
                related.setdefault(automation, set()).update(finding["entities"])
        self.related, self.findings = related, findings

    async def _config(self, entity, limit):
        """What is stored for an automation or script; blueprints are filled in."""
        domain = entity.split(".")[0]
        async with limit:
            try:
                config = (await self.ha.call(f"{domain}/config", entity_id=entity)).get("config") or {}
                blueprint = config.get("use_blueprint")
                if isinstance(blueprint, dict):
                    filled = await self.ha.call("blueprint/substitute", domain=domain, path=blueprint.get("path"), input=blueprint.get("input") or {})
                    config = {**config, **(filled.get("substituted_config") or {})}
                return entity, config
            except CommandError:      # not readable, e.g. broken or no longer there
                return entity, {}

    async def _analyse(self):
        entities, devices, areas = [await self.ha.call(f"config/{k}_registry/list") for k in ("entity", "device", "area")]
        limit, states = asyncio.Semaphore(8), dict(self.ha.states)
        found = dict(await asyncio.gather(*(self._config(e, limit) for e in states if e.startswith(("automation.", "script.")))))
        rooms = self.app.config["rooms"]
        home = Home(states, entities, devices, areas, {e: c for e, c in found.items() if e.startswith("script.")})
        return analyse(home, {e: c for e, c in found.items() if e.startswith("automation.")}, [l["entity_id"] for r in rooms for l in r["lamps"]],
                       [c for r in rooms for c in r["covers"]], {s.helper for s in self.app.switches if s.helper},
                       {a: s["kind"] for a, s in self.seen.items()}, speakers=[r["speaker"] for r in rooms if r["speaker"] and r["music"]])

    async def _look_up_quietly(self):
        try:
            await self.look_up()
        except FAILURES as err:
            LOG.warning("Looking up automations failed: %s", err or type(err).__name__)
        except Exception:  # those that were chosen are paused all the same
            LOG.exception("Looking up automations failed")
        self.ready = True

    async def get(self, _request):
        try:
            await self.look_up()
        except FAILURES as err:
            return web.json_response({"error": str(err) or type(err).__name__}, status=502)
        result = []
        for a in {*self.findings, *self.related, *self.seen, *self.paused, *self.app.config["automations"]}:
            state = self.ha.states.get(a)
            if state is None and a not in self.paused:
                continue
            seen, finding = self.seen.get(a), self.findings.get(a, {})
            result.append({"entity_id": a, "name": (state or {}).get("attributes", {}).get("friendly_name") or a, "on": self.ha.on(a), "paused": a in self.paused,
                           "entities": sorted(self.related.get(a, set()) | (seen["entities"] if seen else set())), "seen": seen and seen["kind"],
                           "score": finding.get("score", 0), "reasons": finding.get("reasons", []), "locked": self._locked(a)})
        result.sort(key=lambda a: (-a["score"], not a["entities"], a["name"].casefold()))
        return web.json_response({"automations": result, "recommended": RECOMMENDED})
