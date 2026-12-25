"""Tells the user when something does not work as it should: in Home Assistant, by a notify service, and always as an event.

Some problems last, e.g. a lamp that is unavailable. They are reported once they have lasted for a while, and what was
shown in Home Assistant disappears when they are over. Others just happen. The same problem is never reported twice
within a few hours.
"""
from __future__ import annotations

import asyncio
import logging
import time

from aiohttp import web

from ha import CommandError

LOG = logging.getLogger("problems")
EVENT = "home_ghosts_problem"
WARNING, INFO = "warning", "info"
SEVERITY = {"lamp_unavailable": WARNING, "no_reaction": WARNING, "lamp_check": WARNING, "shutter_stuck": WARNING, "entity_unavailable": WARNING,
            "shutter_held": INFO, "automation": INFO, "stopped": INFO}
LASTS = {"lamp_unavailable": 600, "entity_unavailable": 600, "shutter_held": 1800, "no_reaction": 0}        # seconds until it counts
GATHER = 5                    # seconds; what happens together is told together
UNKNOWN = ("unavailable", "unknown")


class Problems:
    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.since = {}           # (kind, entity) -> since when it lasts
        self.told = {k: set(v) for k, v in (app.state.get("problems_shown") or {}).items() if k in LASTS}       # kind -> entities that Home Assistant shows at the moment
        self.waiting = {}         # kind -> [entities to be told, since when]

    # ------------------------------------------------------------- what is wrong
    def _lasting(self):
        """{(kind, entity)} of everything that is not all right now."""
        app, states = self.app, self.ha.states
        gone = lambda e: e not in states or states[e]["state"] in UNKNOWN
        config, needed = app.config, set()

        def entities(rule):
            for item in rule["items"]:
                if "items" in item:
                    entities(item)
                else:
                    needed.add(item["entity"])
        if config["follow"]["on"]:
            entities(config["follow"]["rule"])
        for z in config["zones"]:
            if z["follow"]["on"]:
                entities(z["follow"]["rule"])
        found = {("no_reaction", e) for e in app.power.failed}
        if app.running:
            setup = app.current()
            for rules in (config["rules"], *(z["rules"] for z in setup["zones"])):
                if rules.get("darkness"):
                    needed.add(rules["darkness"]["entity"])
            needed.update(config["home"], *(z["home"] for z in setup["zones"]), *(r["presence"] for r in setup["rooms"]))
            needed.update(l["enabled"] for r in setup["rooms"] for l in r["lamps"] if l["enabled"])
            if app.enabled:
                found |= {("lamp_unavailable", l["entity_id"]) for r in setup["rooms"] for l in r["lamps"] if self.ha.on(l["entity_id"]) is None}
            if app.moving:
                covers = [c for r in setup["rooms"] for c in r["covers"]]
                needed.update(b["entity"] for c in covers for b in config["cover_options"].get(c, {}).get("blockers", ()))
                if app.engine:
                    found |= {("shutter_held", c) for c in covers if c in app.engine.shutters.held}
        return found | {("entity_unavailable", e) for e in needed if gone(e)}

    def once(self, kind, entity=""):
        """Something has just happened."""
        self._tell(kind, entity, time.time())

    def check(self, now):
        if not self.ha.connected:
            self.since.clear()
            return
        lasting = self._lasting()
        self.since = {p: self.since.get(p, now) for p in lasting}
        for (kind, entity), begin in self.since.items():
            if now - begin >= LASTS[kind] and entity not in self.told.get(kind, ()):
                self._tell(kind, entity, now)
        for kind in LASTS:
            shown = self.told.get(kind)
            over = {e for e in shown or () if (kind, e) not in lasting}
            if over:
                shown -= over
                self._remember()
                if kind in self.waiting:
                    self.waiting[kind][0] -= over
                if self.setting == "persistent" and self._wanted(kind):
                    self.app.spawn(self._show(kind, shown) if shown else self._call("persistent_notification", "dismiss", notification_id=f"home_ghosts_{kind}"))
        for kind, (entities, begin) in list(self.waiting.items()):
            if now - begin >= GATHER:
                del self.waiting[kind]
                if entities:
                    self.app.spawn(self._send(kind, entities))

    # ------------------------------------------------------------- tell it
    @property
    def setting(self):
        return self.app.config["settings"]["notify"]

    def _wanted(self, kind):
        return self.setting != "off" and (SEVERITY[kind] == WARNING or self.app.config["settings"]["notify_level"] == INFO)

    def _due(self, kind, entity, now):
        """Not again within a few hours."""
        pause, key = self.app.config["settings"]["notify_hours"] * 3600, f"{kind} {entity}"
        last = {k: t for k, t in (self.app.state.get("problems") or {}).items() if now - t < pause}
        due = key not in last
        if due:
            self.app.state["problems"] = {**last, key: now}
            self.app.save_state()
        return due

    def _tell(self, kind, entity, now):
        if kind in LASTS:
            self.told.setdefault(kind, set()).add(entity)
            self._remember()
        if self._due(kind, entity, now):
            self.waiting.setdefault(kind, [set(), now])[0].add(entity)

    def _remember(self):
        """So that it also disappears if the app has been started again in between."""
        self.app.state["problems_shown"] = {k: sorted(v) for k, v in self.told.items() if v}
        self.app.save_state()

    def message(self, kind, entities):
        return self.app.texts[f"problem_{kind}"].replace("{what}", ", ".join(sorted(self.app.name_of(e) for e in entities)))

    async def _send(self, kind, entities):
        LOG.info("Problem %s: %s", kind, ", ".join(sorted(entities)) or "-")
        for entity in sorted(entities):
            room = next((r["name"] for r in self.app.config["rooms"] if entity in r["covers"] or any(l["entity_id"] == entity for l in r["lamps"])), None)
            await self._try(self.ha.call("fire_event", event_type=EVENT, event_data={
                "kind": kind, "severity": SEVERITY[kind], "entity_id": entity or None, "name": self.app.name_of(entity) if entity else None, "room": room, "message": self.message(kind, {entity})}))
        if self._wanted(kind):
            await self._show(kind, self.told.get(kind) or entities if self.setting == "persistent" else entities)

    async def _show(self, kind, entities):
        await self.notify(self.message(kind, entities), kind)

    async def notify(self, message, kind):
        """Returns whether it has worked."""
        setting = self.setting
        if setting == "persistent":
            return await self._call("persistent_notification", "create", title="Home Ghosts", message=message, notification_id=f"home_ghosts_{kind}")
        if setting in self.ha.states:         # notify entities have no service of their own
            return await self._call("notify", "send_message", target={"entity_id": setting}, title="Home Ghosts", message=message)
        return setting != "off" and await self._call("notify", setting.partition(".")[2], title="Home Ghosts", message=message)

    async def _call(self, domain, service, target=None, **data):
        return await self._try(self.ha.call("call_service", domain=domain, service=service, service_data=data, **({"target": target} if target else {})))

    @staticmethod
    async def _try(call):
        try:
            await call
            return True
        except (ConnectionError, asyncio.TimeoutError, CommandError) as err:
            LOG.warning("Reporting a problem failed: %s", err or type(err).__name__)
            return False

    async def shut_down(self):
        """The app is stopped while the simulation is running."""
        if self.ha.connected and self.app.main.on and self._due("stopped", "", time.time()):
            await self._send("stopped", {""})

    # ------------------------------------------------------------- web
    async def targets(self):
        """Where messages can be sent: services and entities of notify."""
        try:
            services = (await self.ha.call("get_services")).get("notify", {})
        except CommandError:
            services = {}
        found = {f"notify.{s}": (d or {}).get("name") for s, d in services.items() if s not in ("send_message", "persistent_notification")}
        found.update({e: self.app.name_of(e) for e in self.ha.states if e.startswith("notify.")})
        return [{"id": k, "name": v or k} for k, v in sorted(found.items())]

    async def post_test(self, _request):
        return web.json_response({}, status=200 if await self.notify(self.app.texts["problem_test"], "test") else 502)
