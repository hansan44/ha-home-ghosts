"""How bright real lamps are, if they can be dimmed.

The lamp of a television changes a little every few seconds. Other lamps are switched on somewhere within a range, if one is set.

Afterwards a lamp gets its own brightness and colour back. If it is off by then, that happens when it is switched on the
next time, unless somebody has chosen another brightness. What its own brightness is can only be seen while people use it.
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
        self.before = dict(app.state.get("flicker") or {})       # lamp -> {"look": as it was, if known, "told": last brightness from us, "at": when, "static": before it began to flicker}
        self.usual = dict(app.state.get("usual_look") or {})     # lamp with a range -> how people use it
        self.known = (None, {})   # revision of the setup, its lamps with a range

    @property
    def ranges(self):
        if self.known[0] != self.app.rev:
            self.known = self.app.rev, {l["entity_id"]: l["dim"] for r in self.app.config["rooms"] for l in r["lamps"] if l["dim"]}
        return self.known[1]

    def dimmed(self, entity, now):
        """What to switch a lamp on with, None: as it is."""
        limits = self.ranges.get(entity)
        if not limits or not dimmable(entity, self.ha.states.get(entity)):
            return None
        percent = random.randint(limits["from"], limits["to"])
        entry = self.before.setdefault(entity, {"look": self.usual.get(entity)})
        colour = {k: v for k, v in (entry.pop("static", None) or {}).items() if k != "brightness"}        # it went off while it was flickering
        entry.update(told=round(percent * 2.55), at=now)
        self._save()
        return {**colour, "brightness_pct": percent}

    def _watch(self):
        """How lamps with a range look while people use them."""
        app, seen = self.app, {}
        for entity in self.ranges:
            if self.ha.on(entity) and not (entity in self.before or entity in app.lamps.owned or entity in app.lamps.wanted or app.livetest.busy):
                seen[entity] = look(self.ha.states[entity])
        if any(l and self.usual.get(e) != l for e, l in seen.items()):
            self.usual.update({e: l for e, l in seen.items() if l})
            self._save()

    def check(self, now):
        app, engine = self.app, self.app.engine
        working = app.enabled and engine
        lamps = {l["entity_id"] for r in engine.rooms.values() for l in r["lamps"] if l["role"] == "tv" and l["flicker"]} if working else set()
        ours = {e for e in lamps & engine.duty if e not in engine.hands and engine.roles[e][0] not in engine.occupied} if working else set()
        shining = {e for e in ours if self.ha.on(e) and e not in engine.pending and e not in app.lamps.wanted and dimmable(e, self.ha.states.get(e))}
        self.next = {e: t for e, t in self.next.items() if e in shining}
        self._give_back(ours, now)
        self._watch()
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
            entry = self.before[entity]
            if entity in self.ranges and "static" not in entry:
                entry["static"] = look(state)
                self._save()
            entry.update(told=round(percent * 2.55), at=now)
        self.app.spawn(self._send(entity, data))

    def _give_back(self, ours, now):
        """Lamps that are on without flickering get back what they had. As long as the simulation needs them, that is how it has switched them on."""
        engine, lamps, busy = self.app.engine, self.app.lamps, self.app.livetest.busy
        for entity, entry in list(self.before.items()):
            if entity in ours or not self.ha.on(entity) or now - entry.get("at", 0) < SETTLE or entity in lamps.wanted or engine and entity in engine.pending:
                continue
            limits = self.ranges.get(entity) if entity in lamps.owned or busy else None
            if limits and "static" not in entry:
                continue
            current, back = look(self.ha.states[entity]), entry["look"]
            if limits:
                back = entry.pop("static") or {}
                low, high = round(limits["from"] * 2.55), round(limits["to"] * 2.55)
                back = {**back, "brightness": back["brightness"] if low <= back.get("brightness", 0) <= high else random.randint(low, high)}
            else:
                del self.before[entity]
            if current and back and abs(current["brightness"] - entry.get("told", 0)) <= ALIKE:           # else somebody has chosen another one
                self.app.spawn(self._send(entity, {**back, "transition": 1}))
                if limits:
                    entry.update(told=back["brightness"], at=now)
            self._save()

    def _save(self):
        self.app.state["flicker"], self.app.state["usual_look"] = self.before, self.usual
        self.app.save_state()

    async def _send(self, entity, data):
        try:
            await self.ha.call("call_service", domain="light", service="turn_on", target={"entity_id": entity}, service_data=data)
        except (self.ha.CommandError, ConnectionError, asyncio.TimeoutError) as err:
            LOG.warning("Changing %s failed: %s", entity, err or type(err).__name__)
