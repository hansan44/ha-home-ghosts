"""Lets the main switch, or that of a zone, follow other entities of Home Assistant, combined with and, or and not.

The switch only moves when the result changes. Whoever switches by hand in between is not overruled until then.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

from aiohttp import web

LOG = logging.getLogger("follow")
SETTLE = 5                    # seconds after a change of the setup: conditions are entered one by one
RETRY = 30
ON_OFF = {"binary_sensor", "switch", "input_boolean", "light", "automation", "script", "fan", "schedule", "calendar", "remote", "siren", "humidifier", "update"}
STATES = {"person": ["home", "not_home"], "device_tracker": ["home", "not_home"], "sun": ["above_horizon", "below_horizon"], "lock": ["locked", "unlocked"], "cover": ["open", "closed"],
          "alarm_control_panel": ["disarmed", "armed_home", "armed_away", "armed_night", "armed_vacation"], "media_player": ["playing", "paused", "idle", "off"]}


def holds(condition, state):
    """Whether a condition is met by a state, or None if that is not known."""
    if state is None:
        return None
    value, wanted, op = state["state"], condition["value"], condition["op"]
    if op in ("above", "below"):
        try:
            number = float(value)
            return number > float(wanted) if op == "above" else number < float(wanted)
        except ValueError:
            return None
    if value in ("unavailable", "unknown") and wanted not in ("unavailable", "unknown"):
        return None
    return (value.casefold() == wanted.casefold()) is (op == "is")


def used(node):
    """Entities a rule depends on."""
    return {e for n in node["items"] for e in used(n)} if "items" in node else {node["entity"]}


def empty(node):
    return "items" in node and all(empty(n) for n in node["items"])


def combine(kind, results):
    """None is "not known", unless it does not matter."""
    if not results:
        return None
    if kind == "and":
        return False if False in results else None if None in results else True
    found = True if True in results else None if None in results else False
    return found if kind == "or" or found is None else not found


class Follow:
    def __init__(self, app, switch=None, setup=None, key="followed"):
        self.app, self.key = app, key
        self.switch, self.setup = switch or app.main, setup or (lambda: app.config["follow"])
        self.since = {}           # condition -> time since when it is met
        self.parts = {}           # position in the rule -> result, for the user interface
        self.result = None
        self.rule, self.changed = None, 0.0
        self.pause = 0.0

    def _condition(self, c, now):
        own = {s.helper for s in self.app.switches}
        state = None if c["entity"] in own else self.app.ha.states.get(c["entity"])
        met, key = holds(c, state), (c["entity"], c["op"], c["value"])
        if met is not True:
            self.since.pop(key, None)
            return met
        if key not in self.since:
            try:                  # it may have been like this for long
                self.since[key] = min(now, datetime.fromisoformat(state["last_changed"]).timestamp())
            except (KeyError, TypeError, ValueError):
                self.since[key] = now
        return now - self.since[key] >= c["minutes"] * 60

    def _evaluate(self, node, now, position=""):
        if "items" in node:
            result = combine(node["type"], [self._evaluate(n, now, f"{position}{i}.") for i, n in enumerate(node["items"]) if not empty(n)])
        else:
            result = self._condition(node, now)
        self.parts[position.rstrip(".")] = result
        return result

    def check(self, now):
        app, setup = self.app, self.setup()
        if not app.ha.connected:
            return
        if setup["rule"] != self.rule:
            # Only an edit needs time to settle, not the start of the app.
            self.rule, self.changed = setup["rule"], now if self.rule is not None else 0.0
        self.parts = {}
        self.result = self._evaluate(setup["rule"], now)
        if not setup["on"]:
            if app.state.pop(self.key, None) is not None:
                app.save_state()
            return
        if self.result is None or self.result == app.state.get(self.key) or now < max(self.pause, self.changed + SETTLE) or not self.switch.helper:
            return
        self.pause = now + RETRY
        app.spawn(self._switch(self.result))

    async def _switch(self, on):
        try:
            if on != self.switch.on:
                LOG.info("%s: conditions %s, switching %s", self.switch.name, "met" if on else "no longer met", "on" if on else "off")
                await self.switch.switch(on)
            self.app.state[self.key] = on
            self.app.save_state()
            self.pause = 0.0
        except (self.app.ha.CommandError, ConnectionError, TimeoutError) as err:
            LOG.warning("Switching failed: %s", err or type(err).__name__)

    def live(self):
        return {"result": self.result, "parts": self.parts}

    # ------------------------------------------------------------- web
    async def get_entities(self, _request):
        """Everything that can be followed, with the states to choose from."""
        states, own = self.app.ha.states, {s.helper for s in self.app.switches}
        zones = [s["attributes"].get("friendly_name") for e, s in states.items() if e.startswith("zone.") and e != "zone.home"]
        result = []
        for entity, state in states.items():
            domain, attributes, value = entity.split(".")[0], state.get("attributes", {}), state["state"]
            if entity in own or ".home_ghosts_" in entity or domain in ("zone", "tts", "stt", "conversation"):
                continue
            options = attributes.get("options") if isinstance(attributes.get("options"), list) else ["on", "off"] if domain in ON_OFF else STATES.get(domain, [])
            if domain == "group":
                options = next((o for o in (["on", "off"], ["home", "not_home"], ["open", "closed"], ["locked", "unlocked"]) if value in o), ["on", "off"])
            if domain in ("person", "device_tracker"):
                options = options + [z for z in zones if z]
            result.append({"entity_id": entity, "name": attributes.get("friendly_name") or entity, "state": value[:100], "unit": attributes.get("unit_of_measurement"), "kind": attributes.get("device_class"),
                           "options": [str(o) for o in options[:100]]})
        result.sort(key=lambda e: str(e["name"]).casefold())
        return web.json_response(result)
