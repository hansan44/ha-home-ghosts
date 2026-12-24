"""The lamp of a television changes a little every few seconds. Only real lamps, and only those that can be dimmed.

Afterwards it gets its own brightness and colour back, as it may be an ordinary lamp as well. If it is off by then,
that happens when it is switched on the next time, unless somebody has chosen another brightness.
"""
from __future__ import annotations

import asyncio
import logging
import random

LOG = logging.getLogger("flicker")
COLOURED = {"hs", "xy", "rgb", "rgbw", "rgbww"}
SETTLE = 5                    # seconds until a lamp reports the brightness it was told
ALIKE = 8                     # of 255; lamps round


def modes(state):
    return set((state or {}).get("attributes", {}).get("supported_color_modes") or ())


def dimmable(entity, state):
    """Whether it has a brightness. Switches never have, and some lights only know on and off."""
    return entity.startswith("light.") and bool(modes(state) - {"onoff", "unknown"})


def look(state):
    """Brightness and colour of a burning lamp, as data to switch it on with; None if it does not tell."""
    attributes = state.get("attributes", {})
    if not isinstance(attributes.get("brightness"), (int, float)):
        return None
    mode, data = attributes.get("color_mode"), {"brightness": attributes["brightness"]}
    if mode == "color_temp" and attributes.get("color_temp_kelvin"):
        data["color_temp_kelvin"] = attributes["color_temp_kelvin"]
    elif mode in COLOURED and attributes.get("hs_color"):
        data["hs_color"] = list(attributes["hs_color"])
    return data


class Flicker:
    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.next = {}            # lamp -> time of the next change
        self.before = dict(app.state.get("flicker") or {})       # lamp -> {"look": as it was, "told": last brightness from us, "at": when}

    def check(self, now):
        app, engine = self.app, self.app.engine
        working = app.enabled and engine
        lamps = {l["entity_id"] for r in engine.rooms.values() for l in r["lamps"] if l["role"] == "tv" and l["flicker"]} if working else set()
        ours = {e for e in lamps & engine.duty if e not in engine.hands and engine.roles[e][0] not in engine.occupied} if working else set()
        shining = {e for e in ours if self.ha.on(e) and e not in engine.pending and e not in app.lamps.wanted and dimmable(e, self.ha.states.get(e))}
        self.next = {e: t for e, t in self.next.items() if e in shining}
        self._give_back(ours, now)
        pause = app.config["settings"]["tv_flicker_seconds"]
        for entity in shining:
            if now >= self.next.setdefault(entity, now):
                self.next[entity] = now + pause * random.uniform(0.4, 1.6)
                self._change(entity, min(1, pause / 4), now)

    def _change(self, entity, transition, now):
        percent, state = random.randint(35, 75), self.ha.states.get(entity)
        data = {"brightness_pct": percent, "transition": round(transition, 1)}
        if modes(state) & COLOURED:
            data["hs_color"] = [random.randint(205, 230), random.randint(15, 45)]         # bluish, like a screen
        if entity not in self.before and (was := look(state)):
            self.before[entity] = {"look": was}
            self._save()          # before the first change: survives a restart
        if entity in self.before:
            self.before[entity].update(told=round(percent * 2.55), at=now)
        self.app.spawn(self._send(entity, data))

    def _give_back(self, ours, now):
        """Lamps that are on without flickering get back what they had."""
        engine = self.app.engine
        for entity, entry in list(self.before.items()):
            if entity in ours or not self.ha.on(entity) or now - entry.get("at", 0) < SETTLE or entity in self.app.lamps.wanted or engine and entity in engine.pending:
                continue
            del self.before[entity]
            self._save()
            current = look(self.ha.states[entity])
            if current and abs(current["brightness"] - entry.get("told", 0)) <= ALIKE:           # else somebody has chosen another one
                self.app.spawn(self._send(entity, {**entry["look"], "transition": 1}))

    def _save(self):
        self.app.state["flicker"] = self.before
        self.app.save_state()

    async def _send(self, entity, data):
        try:
            await self.ha.call("call_service", domain="light", service="turn_on", target={"entity_id": entity}, service_data=data)
        except (self.ha.CommandError, ConnectionError, asyncio.TimeoutError) as err:
            LOG.warning("Changing %s failed: %s", entity, err or type(err).__name__)
