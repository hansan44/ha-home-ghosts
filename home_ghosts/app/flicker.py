"""The lamp of a television changes a little every few seconds. Only real lamps, and only those that can be dimmed."""
from __future__ import annotations

import asyncio
import logging
import random

LOG = logging.getLogger("flicker")
COLOURED = {"hs", "xy", "rgb", "rgbw", "rgbww"}


def modes(state):
    return set((state or {}).get("attributes", {}).get("supported_color_modes") or ())


def dimmable(entity, state):
    """Whether it has a brightness. Switches never have, and some lights only know on and off."""
    return entity.startswith("light.") and bool(modes(state) - {"onoff", "unknown"})


class Flicker:
    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.next = {}            # lamp -> time of the next change

    def check(self, now):
        app, engine = self.app, self.app.engine
        if not (app.enabled and engine):
            self.next.clear()
            return
        lamps = {l["entity_id"] for r in engine.rooms.values() for l in r["lamps"] if l["role"] == "tv" and l["flicker"]}
        shining = {e for e in lamps & engine.duty if self.ha.on(e) and e not in engine.pending and e not in app.lamps.wanted and e not in engine.hands
                   and engine.roles[e][0] not in engine.occupied and dimmable(e, self.ha.states.get(e))}
        self.next = {e: t for e, t in self.next.items() if e in shining}
        pause = app.config["settings"]["tv_flicker_seconds"]
        for entity in shining:
            if now >= self.next.setdefault(entity, now):
                self.next[entity] = now + pause * random.uniform(0.4, 1.6)
                app.spawn(self._change(entity, min(1, pause / 4)))

    async def _change(self, entity, transition):
        data = {"brightness_pct": random.randint(35, 75), "transition": round(transition, 1)}
        if modes(self.ha.states.get(entity)) & COLOURED:
            data["hs_color"] = [random.randint(205, 230), random.randint(15, 45)]         # bluish, like a screen
        try:
            await self.ha.call("call_service", domain="light", service="turn_on", target={"entity_id": entity}, service_data=data)
        except (self.ha.CommandError, ConnectionError, asyncio.TimeoutError) as err:
            LOG.warning("Changing %s failed: %s", entity, err or type(err).__name__)
