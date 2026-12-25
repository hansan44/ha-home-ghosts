"""Lamp check: switches all lamps on together, looks whether they are really on and use power, and puts them back.

How each lamp was before is kept by the live test, so it is also restored after a crash."""
from __future__ import annotations

import logging
from datetime import datetime

LOG = logging.getLogger("lampcheck")
AT_ONCE = 2                   # commands per round (about five rounds per second), so that bridges are not overloaded
AGAIN = 8                     # seconds until the command is repeated
STEADY = 2                    # seconds a lamp has to report on; some fall back to off right after they were switched on
TIMEOUT = 25                  # seconds a lamp may take; some bulbs need more than twelve
MEASURE = (5, 10)             # seconds from then on until the consumption counts, and at most, if a sensor has not reported by then
PROBLEMS = ("no_load", "does_not_switch", "unavailable")


class LampCheck:
    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.phase = None         # switch | measure
        self.result = app.state.get("lamp_check")
        self.lamps, self.todo, self.zones, self.since, self.again = [], [], [], 0.0, False
        self.lit = {}             # lamp -> since when it reports on
        self.burning = set()      # those that were on before
        self.readings = {}        # lamp -> {sensor: its value before}

    @property
    def running(self):
        return self.phase is not None

    def start(self, zones=None):
        """zones: ids, None: the whole home. Returns whether it has started."""
        if self.app.livetest.busy or not self.ha.connected:
            return False
        lamps = [l["entity_id"] for r in self.app.plan(zones)["rooms"] for l in r["lamps"]]
        if not lamps:
            return False
        LOG.info("Checking %s lamps", len(lamps))
        self.zones = [z["name"] for z in self.app.config["zones"] if zones is not None and z["id"] in zones]
        self.lamps, self.todo, self.again, self.phase, self.since, self.lit = lamps, list(lamps), False, "switch", 0.0, {}
        self.burning = {e for e in lamps if self.app.lamps.on(e)}
        self.readings = {e: {s: self._reading(s) for s in self.app.power.sensors(e)} for e in lamps}
        self.app.livetest.borrow()
        for entity in lamps:
            self.app.lamps.wanted.pop(entity, None)
            self.app.power.open.pop(entity, None)
        self.app.wake.set()
        return True

    def check(self, now):
        if not self.running or not self.ha.connected:
            return
        if self.phase == "switch":
            for entity in self.todo[:AT_ONCE]:
                self.todo.remove(entity)
                if self.ha.on(entity) is False:
                    self.app.livetest.switch_on(entity, now)
                self.since = now
            dark = [e for e in self.lamps if self.ha.on(e) is False]
            self.lit = {e: self.lit.get(e, now) for e in self.lamps if self.ha.on(e)}
            if self.todo:
                return
            if dark and not self.again and now - self.since > AGAIN:
                self.again = True
                for entity in dark:
                    self.app.livetest.switch_on(entity, now)
            steady = all(now - since >= STEADY for since in self.lit.values())
            if not dark and steady or now - self.since > TIMEOUT:
                self.phase, self.since = "measure", now
        elif now - self.since >= MEASURE[0]:
            found = {e: self._judge(e, now) for e in self.lamps}
            if now - self.since < MEASURE[1] and any(r == "no_load" or r == "not_measurable" and self.readings[e] for e, r in found.items()):
                return
            self.phase = None
            self.result = {"time": datetime.fromtimestamp(now, self.app.tz).isoformat(timespec="seconds"), "zones": self.zones, "lamps": found}
            self.app.state["lamp_check"] = self.result
            self.app.livetest.give_back()          # also saves the result
            for entity in self.problems():
                self.app.problems.once("lamp_check", entity)
            LOG.info("Lamp check: %s", ", ".join(f"{e} {r}" for e, r in found.items() if r != "ok") or "everything is fine")

    def _reading(self, sensor):
        return (self.ha.states.get(sensor) or {}).get("state")

    def _judge(self, entity, now):
        """A value from before tells nothing: with a small load some sensors take an hour to report."""
        if not self.ha.on(entity):
            return "unavailable" if self.ha.on(entity) is None else "does_not_switch"
        power = self.app.power
        value = power.value(power.sensors(entity))
        if value is None:
            return "not_measurable"
        reported = any(self._reading(s) != old for s, old in self.readings[entity].items())
        if value >= power.need(entity):
            return "ok" if reported or entity in self.burning else "not_measurable"
        overdue = power.overdue(entity, now - self.lit.get(entity, now))
        return "no_load" if overdue or overdue is None and reported else "not_measurable"

    def problems(self):
        """Lamps that are not all right, as long as they are still part of the setup."""
        known = self.app.power.lamps
        return {e: r for e, r in (self.result or {}).get("lamps", {}).items() if r in PROBLEMS and e in known}

    def live(self):
        return {"phase": self.phase, "result": self.result}
