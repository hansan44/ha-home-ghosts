"""The switches of the app: helpers in Home Assistant, created and looked after by the app itself."""
from __future__ import annotations

import asyncio
import logging

from entities import helper_id
from follow import Follow
from ha import CommandError

LOG = logging.getLogger("switches")
FAILURES = (CommandError, ConnectionError, asyncio.TimeoutError)


class Switch:
    """An input_boolean in Home Assistant that switches a part of the app."""

    def __init__(self, app, prefix, name, label=None, default=False):
        self.app, self.name, self.label = app, name, label or (lambda: app.texts["switch_" + (prefix.strip("_") or "main")])
        self.key_on, self.key_helper = f"{prefix}enabled", f"{prefix}helper"
        self.default = default    # whether it is on at first
        self.on = bool(app.state.get(self.key_on, default))
        self.helper = None        # entity_id
        self.wish = None          # switched while there was no helper to pass it on to
        self.needed = lambda: True

    async def find(self):
        """Find or create the helper."""
        ha, state = self.app.ha, self.app.state
        items = await ha.call("input_boolean/list")
        item = state.get(self.key_helper)
        known = {i["id"] for i in items}
        taken = {state.get(s.key_helper) for s in self.app.switches if s is not self} | {helper_id(s.name) for s in self.app.switches if s is not self and not s.default}
        name, number = self.name, 2
        while helper_id(name) in taken:              # two zones with the same name, or one called "Music"
            name, number = f"{self.name} {number}", number + 1
        if item not in known and helper_id(name) in known:           # from an earlier installation of the app
            item = state[self.key_helper] = helper_id(name)
            self.app.save_state()
        if item not in known:
            # The first name decides the entity_id, the second one is only the label.
            created = await ha.call("input_boolean/create", name=name, icon="mdi:ghost")
            item = state[self.key_helper] = created["id"]
            self.app.save_state()
            if self.default and self.on and self.wish is None:
                self.wish = True
            label = self.label()
            if label != name:
                await ha.call("input_boolean/update", input_boolean_id=item, name=label, icon="mdi:ghost")
        registry = await ha.call("config/entity_registry/list")
        self.helper = next((e["entity_id"] for e in registry
                            if e["platform"] == "input_boolean" and e["unique_id"] == item), f"input_boolean.{item}")
        LOG.info("Switch entity: %s", self.helper)
        if self.wish is not None:
            await self.switch(self.wish)
        else:
            self.follow()

    def follow(self):
        current = self.app.ha.on(self.helper)
        if current is not None:
            self.set(current)

    def set(self, on):
        if on != self.on:
            LOG.info("%s %s", self.name, "on" if on else "off")
            self.on = on
            self.app.save_state()
            self.app.wake.set()

    async def switch(self, on):
        if self.helper and self.app.ha.connected:
            await self.app.ha.call("call_service", domain="input_boolean",
                                   service="turn_on" if on else "turn_off", target={"entity_id": self.helper})
            self.wish = None
        else:
            self.wish = on
        self.set(on)

    async def rename(self):
        """The label only; the entity_id stays, as dashboards may use it."""
        if self.app.ha.connected and self.helper:
            await self.app.ha.call("input_boolean/update", input_boolean_id=self.app.state[self.key_helper], name=self.label(), icon="mdi:ghost")

    async def remove(self):
        """Its part of the setup is gone, so nobody needs the helper any more."""
        async with self.app.helper_lock:         # it may just be being created
            item = self.app.state.pop(self.key_helper, None)
            self.app.state.pop(self.key_on, None)
            if item:
                self.app.state.setdefault("unused_helpers", []).append(item)
            self.app.save_state()
            await sweep(self.app)


async def sweep(app):
    """Deletes helpers nobody needs any more. If Home Assistant cannot be reached, they are left for the next time."""
    unused = app.state.get("unused_helpers")
    if not unused or not app.ha.connected:
        return
    known = {i["id"] for i in await app.ha.call("input_boolean/list")}
    for item in list(unused):
        if item in known:
            try:
                await app.ha.call("input_boolean/delete", input_boolean_id=item)
            except CommandError as err:
                LOG.warning("Helper %s cannot be deleted: %s", item, err)
        unused.remove(item)
        app.save_state()


class Zones:
    """A switch and a rule to follow for each zone of the setup. All of them only count while the main switch is on."""

    def __init__(self, app):
        self.app = app
        self.switches, self.follows, self.names = {}, {}, {}
        self.sync()

    def sync(self):
        """After every change of the setup."""
        zones = {z["id"]: z for z in self.app.config["zones"]}
        for i in [i for i in self.switches if i not in zones]:
            self.app.spawn(self._quietly(self.switches.pop(i).remove()))
            del self.follows[i], self.names[i]
            self.app.state.pop(f"zone_{i}_followed", None)
        for i, zone in zones.items():
            before, self.names[i] = self.names.get(i), zone["name"]
            if i not in self.switches:
                self.switches[i] = Switch(self.app, f"zone_{i}_", f"Home Ghosts {zone['name']}", lambda i=i: self.app.texts["switch_zone"].format(name=self.names.get(i, "")), default=True)
                self.follows[i] = Follow(self.app, self.switches[i], lambda i=i: self._zone(i)["follow"], f"zone_{i}_followed")
            elif before != zone["name"]:
                self.app.spawn(self._quietly(self.switches[i].rename()))

    def _zone(self, i):
        return next(z for z in self.app.config["zones"] if z["id"] == i)

    @staticmethod
    async def _quietly(coro):
        try:
            await coro
        except FAILURES as err:
            LOG.warning("Helper of a zone: %s", err or type(err).__name__)

    @property
    def on(self):
        """Ids of the zones that are switched on, None if there are no zones."""
        return frozenset(i for i, s in self.switches.items() if s.on) if self.switches else None

    @property
    def running(self):
        """Those on that are not paused because somebody is at home there."""
        return self.on and self.on - self.app.presence.homes if self.switches else None

    def check(self, now):
        for follow in self.follows.values():
            follow.check(now)

    def live(self):
        return {i: {"on": s.on, "helper": s.helper, "running": self.app.main.on and i in self.running and "" not in self.app.presence.homes, "home": i in self.app.presence.homes or "" in self.app.presence.homes, "follow": self.follows[i].live()} for i, s in self.switches.items()}
