"""Which lamps are in use at the moment. Some are only set up now and then, e.g. a floor lamp on a smart plug.

Such a lamp can depend on an entity, on a switch the app creates for it, or on a label of Home Assistant."""
from __future__ import annotations

import asyncio
import logging
import time

from entities import helper_id
from ha import CommandError

LOG = logging.getLogger("ready")
NOT_ON = ("off", "not_home", "closed", "idle", "standby", "disarmed", "below_horizon", "false", "0")
UNKNOWN = (None, "unavailable", "unknown")
GRACE = 600               # seconds a new switch may wait for the setup in which a lamp uses it


class Ready:
    def __init__(self, app):
        self.app = app
        self.known = {}           # entity -> last known answer; it may be unavailable for a moment
        self.owner = {}           # entity_id of such a switch -> lamp it was created for, until that is part of the setup
        self.fresh = {}           # entity_id of such a switch -> when it was created, as long as no lamp uses it
        self.made = dict(app.state.get("lamp_switches") or {})      # entity_id of a switch we created -> id of the helper

    def _on(self, entity):
        state = (self.app.ha.states.get(entity) or {}).get("state")
        if state not in UNKNOWN:
            self.known[entity] = state.casefold() not in NOT_ON
        return self.known.get(entity, True)

    def out(self):
        """{lamp: why it takes no part}"""
        label, entries, result = self.app.config["settings"]["lamp_label"], self.app.power.entries, {}
        for lamp in (l for r in self.app.config["rooms"] for l in r["lamps"]):
            entity, by = lamp["entity_id"], lamp["enabled"]
            if by == "off" or by and not self._on(by):
                result[entity] = "not_set_up"
            elif label and entries and label not in ((entries.get(entity) or {}).get("labels") or ()):
                result[entity] = "no_label"
        return result

    def _save(self):
        self.app.state["lamp_switches"] = self.made
        self.app.save_state()

    async def create(self, lamp):
        """A switch that tells whether a lamp is set up. Returns its entity_id."""
        ha, name = self.app.ha, self.app.name_of(lamp)
        used = {l["enabled"]: l["entity_id"] for r in self.app.config["rooms"] for l in r["lamps"]}
        taken = {helper_id(s.name) for s in self.app.switches} | {i for e, i in self.made.items() if used.get(e, self.owner.get(e)) != lamp}       # another lamp of the same name
        wanted, number = f"Home Ghosts {name}", 2
        while helper_id(wanted) in taken:
            wanted, number = f"Home Ghosts {name} {number}", number + 1
        found = next((i["id"] for i in await ha.call("input_boolean/list") if i["id"] == helper_id(wanted)), None)
        item = found or (await ha.call("input_boolean/create", name=wanted, icon="mdi:floor-lamp"))["id"]
        if not found:
            await ha.call("input_boolean/update", input_boolean_id=item, name=self.app.texts["switch_lamp"].format(name=name), icon="mdi:floor-lamp")
        entity = next((e["entity_id"] for e in await ha.call("config/entity_registry/list") if e["platform"] == "input_boolean" and e["unique_id"] == item), f"input_boolean.{item}")
        self.made[entity], self.owner[entity], self.fresh[entity] = item, lamp, time.time()
        self._save()
        await ha.call("call_service", domain="input_boolean", service="turn_on", target={"entity_id": entity})
        return entity

    def tidy(self):
        """Removes switches no lamp uses any more."""
        used = {l["enabled"] for r in self.app.config["rooms"] for l in r["lamps"]} | self.app.saves.used()       # a kept setup may come back
        self.fresh = {e: t for e, t in self.fresh.items() if e not in used and time.time() - t < GRACE}       # an earlier change may still be on its way
        for entity in [e for e in self.made if e not in used and e not in self.fresh]:
            self.app.spawn(self._remove(entity))

    async def _remove(self, entity):
        try:
            await self.app.ha.call("input_boolean/delete", input_boolean_id=self.made[entity])
        except (CommandError, KeyError):
            pass                  # already gone
        except (ConnectionError, asyncio.TimeoutError):
            return                # next time
        self.made.pop(entity, None)
        self.owner.pop(entity, None)
        self._save()
