"""Checks with power sensors whether lamps really react.

Home Assistant often only knows what a lamp was told. If its device also measures power, the consumption has to rise when
it goes on and fall when it goes off. If not, the command is sent once more, and if this happens again and again, the
lamp is reported. Some sensors report within a second, others only once an hour if the load is small. So the time to wait
is learned for each lamp.
"""
from __future__ import annotations

import logging
import os.path
import time

LOG = logging.getLogger("power")
WAIT = 90.0                   # seconds to wait at least; many sensors only report once a minute
UNSURE = 3600.0               # as long as it is not known how fast the sensor of a lamp reports
LONGEST = 3 * 3600.0
KNOWN = 3                     # reactions seen until the usual delay is known
RISE = 0.3                    # watts; less than any lamp needs
DOUBT = 2                     # failures in a row before a lamp is reported
UNITS = {"mW": 0.001, "W": 1.0, "kW": 1000.0, "MW": 1e6}


def watts(state):
    """Reading of a power sensor in watts; None if it is none or has no value at the moment."""
    if not is_power(state):
        return None
    try:
        value = float(state["state"]) * UNITS[state["attributes"]["unit_of_measurement"]]
    except (KeyError, TypeError, ValueError):
        return None
    return value if abs(value) < 1e9 else None


def is_power(state):
    attributes = (state or {}).get("attributes") or {}
    return attributes.get("device_class") == "power" and attributes.get("unit_of_measurement") in UNITS


def sensor_of(entity, states, entries):
    """The power sensor that measures this lamp, or None. With several on one device the names have to tell which one.
    Without a common device the name of the sensor has to begin with that of the lamp, e.g. switch.desk and sensor.desk_power."""
    device = (entries.get(entity) or {}).get("device_id")
    own = entity.partition(".")[2]
    named = [e for e, state in states.items() if e.startswith(f"sensor.{own}_") and is_power(state)]
    if not device:
        return named[0] if len(named) == 1 else None
    found = [e for e, entry in entries.items() if e.startswith("sensor.") and entry.get("device_id") == device and is_power(states.get(e))]
    if len(found) < 2:
        return found[0] if found else named[0] if len(named) == 1 else None
    others = [e.partition(".")[2] for e, entry in entries.items() if e != entity and e.startswith(("light.", "switch.")) and entry.get("device_id") == device and not entry.get("entity_category")]
    alike = lambda a, b: len(os.path.commonprefix((a, b)))
    scores = {}
    for e in found:
        name = e.partition(".")[2]
        if all(alike(name, own) > alike(name, o) for o in others if o != own):
            scores[e] = alike(name, own)
    best = [e for e, score in scores.items() if score == max(scores.values())]
    return best[0] if len(best) == 1 else None


class PowerCheck:
    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.entries = {}         # entity registry
        self.open = {}            # entity -> what is expected
        self.usual = dict(app.state.get("watts") or {})           # entity -> watts seen when it was switched on
        self.delays = {k: list(v) for k, v in (app.state.get("power_delays") or {}).items()}      # "entity on/off" -> latest delays in seconds
        self.failed = dict(app.state.get("no_reaction") or {})    # entity -> whether it should have gone on
        self.misses = {}
        self.found, self.until = {}, 0.0        # sensors found by themselves, kept for a minute

    @property
    def lamps(self):
        return {l["entity_id"]: l["power"] for r in self.app.config["rooms"] for l in r["lamps"]}

    def sensor(self, entity):
        chosen = self.lamps.get(entity, "none")
        if chosen:
            return None if chosen == "none" else chosen
        if self.until <= time.time():
            self.found, self.until = {}, time.time() + 60
        if entity not in self.found:
            self.found[entity] = sensor_of(entity, self.ha.states, self.entries)
        return self.found[entity]

    def value(self, sensor):
        return watts(self.ha.states.get(sensor)) if sensor else None

    def expect(self, entity, on, now):
        """The simulation is about to switch a lamp."""
        self.open.pop(entity, None)
        if not self.app.config["settings"]["check_power"] or self.ha.on(entity) is not (not on):
            return                # already as wanted: nothing will change
        sensor = self.sensor(entity)
        before = self.value(sensor)
        usual = self.usual.get(entity)
        if before is None or not on and before < 2 * RISE:
            return
        if usual and (before > usual / 2 if on else before < usual / 2):
            return                # the sensor has not even reported the last change yet
        self.open[entity] = {"on": on, "sensor": sensor, "before": before, "since": now, "due": now + self.patience(entity, on), "again": False}

    def patience(self, entity, on):
        seen = self.delays.get(self._key(entity, on), [])
        return UNSURE if len(seen) < KNOWN else min(LONGEST, max(WAIT, 3 * max(seen)))

    @staticmethod
    def _key(entity, on):
        return f"{entity} {'on' if on else 'off'}"

    def _reacted(self, entity, entry, value):
        if entry["on"]:
            return value - entry["before"] >= RISE
        # Something else may be connected to the same sensor.
        return entry["before"] - value >= max(RISE, 0.5 * min(entry["before"], self.usual.get(entity, entry["before"])))

    def check(self, now):
        if not self.app.config["settings"]["check_power"]:
            self.open.clear()
            if self.failed:
                self.failed.clear()
                self.app.save_state()
            return
        for entity in [e for e in self.failed if self.lamps.get(e, "none") == "none"]:
            del self.failed[entity]
            self.app.save_state()
        for entity, entry in list(self.open.items()):
            value = self.value(entry["sensor"])
            if value is not None and self._reacted(entity, entry, value):
                del self.open[entity]
                key = self._key(entity, entry["on"])
                self.misses.pop(key, None)
                self.delays[key] = [*self.delays.get(key, []), round(now - entry["since"])][-8:]
                if entry["on"]:
                    self.usual[entity] = round(value - entry["before"], 1)
                self.failed.pop(entity, None)
                self.app.save_state()
            elif now - entry["since"] > 30 and self.ha.on(entity) is not entry["on"]:
                del self.open[entity]                 # somebody else has switched it: says nothing
            elif entry["due"] > now:
                continue
            elif value is None:
                del self.open[entity]
            elif not entry["again"]:
                entry["again"], entry["due"] = True, now + self.patience(entity, entry["on"])
                self.app.spawn(self.app.lamps.call(entity, entry["on"]))
            else:
                entry["due"] = float("inf")           # keep watching: it may just be slower than usual
                key = self._key(entity, entry["on"])
                self.misses[key] = self.misses.get(key, 0) + 1
                if entity not in self.failed and self.misses[key] >= DOUBT:
                    LOG.warning("%s was switched %s, but its consumption has not changed", entity, "on" if entry["on"] else "off")
                    self.failed[entity] = entry["on"]
                    self.app.save_state()
                    self.app.no_reaction(entity)
