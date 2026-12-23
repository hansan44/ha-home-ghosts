"""Pauses automations that switch off the lamps of the simulation, and starts them again afterwards."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque

from aiohttp import web

from ha import CommandError

LOG = logging.getLogger("guard")
FAILURES = (CommandError, ConnectionError, asyncio.TimeoutError)
MEMORY = 3600                 # seconds; automations may wait before they act
NEARBY = 10                   # seconds; for lamps that report changes without saying who caused them
RETRY = 30
SETTLE = 5


def by_hand(source):
    """Whether a trigger looks like a wall switch or remote: then a real person wants something."""
    source = (source or "").lower()
    return source.startswith("event") or " event." in source or any(word in source for word in ("button", "remote", "click", "press", "tag "))


class Guard:
    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.paused = set(app.state.get("paused", []))
        self.confirmed = set()    # really off, so "on" means that somebody switched it on again
        self.exempt = set()       # switched on again by hand: left alone until the next start
        self.seen = {}            # automation -> {"entities", "kind", "time"}
        self.related = {}         # automation -> entities it refers to
        self.looked = (None, 0)   # setup and time of the last look-up
        self.runs = deque(maxlen=300)
        self.sent = {}            # automation -> (on, time) of the last command

    @property
    def running(self):
        return self.ha.connected and self.app.running and self.app.config["settings"]["pause_automations"]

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
        if hand or mode == "never" or not self.running or automation in self.exempt:
            return False
        LOG.info("%s switched off %s, pausing it while the simulation is running", automation, entity)
        self._pause(automation)
        return True

    def cover_moved(self, entity, state):
        """Only shown: the automation may protect the shutters from wind or frost."""
        cause = self._cause(entity, state)
        if cause:
            self._remember(cause[0], entity, "cover")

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
        if running and (self.looked[0] != self.app.rev or now - self.looked[1] > 3600):
            self.looked = self.app.rev, now
            self.app.spawn(self._look_up_quietly())
        if running:
            for automation, mode in modes.items():
                if mode == "always" and automation not in self.paused | self.exempt and self.ha.on(automation):
                    self._pause(automation)
        else:
            self.exempt.clear()
        for automation in sorted(self.paused):
            resume = not running or modes.get(automation) == "never"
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
            done = await asyncio.gather(*(self._switch(a, True) for a in sorted(self.paused)))
            self.paused -= {a for a, ok in zip(sorted(self.paused), done) if ok}
            self._save()

    # ------------------------------------------------------------- web
    async def look_up(self):
        """Automations that refer to lamps or shutters of the setup."""
        related = {}
        for entity in [e for r in self.app.config["rooms"] for e in [*(l["entity_id"] for l in r["lamps"]), *r["covers"]]]:
            found = await self.ha.call("search/related", item_type="entity", item_id=entity)
            for automation in found.get("automation", []):
                related.setdefault(automation, set()).add(entity)
        self.related = related

    async def _look_up_quietly(self):
        try:
            await self.look_up()
        except FAILURES as err:
            LOG.warning("Looking up automations failed: %s", err or type(err).__name__)

    async def get(self, _request):
        try:
            await self.look_up()
        except FAILURES as err:
            return web.json_response({"error": str(err) or type(err).__name__}, status=502)
        result = []
        for a in {*self.related, *self.seen, *self.paused, *self.app.config["automations"]}:
            state = self.ha.states.get(a)
            if state is None and a not in self.paused:
                continue
            seen = self.seen.get(a)
            result.append({"entity_id": a, "name": (state or {}).get("attributes", {}).get("friendly_name") or a, "on": self.ha.on(a), "paused": a in self.paused,
                           "entities": sorted(self.related.get(a, set()) | (seen["entities"] if seen else set())), "seen": seen and seen["kind"]})
        result.sort(key=lambda a: (not a["paused"], not a["seen"], a["name"].casefold()))
        return web.json_response({"automations": result})
