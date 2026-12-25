"""Checks with power sensors whether lamps really react.

Home Assistant often only knows what a lamp was told. If its device also measures power, the consumption has to rise when
it goes on and fall when it goes off. If not, the command is sent once more, and if this happens again and again, the
lamp is reported. Some sensors report within a second, others only once an hour if the load is small. So the time to wait
is learned for each lamp. While a lamp is on its consumption is watched as well: somebody may pull the plug.
"""
from __future__ import annotations

import logging
import os.path
import time

LOG = logging.getLogger("power")
UNSURE = 3600.0               # as long as it is not known how fast the sensor of a lamp reports
LONGEST = 3 * 3600.0
SURE = 6                      # reactions seen until a single failure is enough
KNOWN = 3                     # reactions seen until the usual delay is known
RISE = 0.3                    # watts; less than any lamp needs
DOUBT = 2                     # failures in a row before a lamp is reported, unless it clearly uses nothing and its sensor is known to be fast
QUICK = 120                   # seconds; a sensor that has always been faster than that is fast
# What the name of a sensor may add to that of the lamp. Anything else is another device: light.kitchen and sensor.kitchen_fridge_power.
MEASURES = set("""power active actual current currently instantaneous electric electrical electricity energy consumption consumed usage load measurement meter w watt watts
    leistung wirkleistung momentanleistung leistungsaufnahme leistungsmessung aktuell aktuelle aktueller momentan momentane verbrauch stromverbrauch strom energie
    puissance actuelle instantanee electrique consommation potencia activa instantanea electrica consumo potenza attiva attuale istantanea elettrica
    vermogen huidig actueel verbruik stroomverbruik energieverbruik""".split())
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
    Without a common device the name of the sensor has to be that of the lamp and what it measures, e.g. switch.desk and sensor.desk_power."""
    device = (entries.get(entity) or {}).get("device_id")
    own = entity.partition(".")[2]
    named = [e for e, state in states.items() if e.startswith(f"sensor.{own}_") and is_power(state) and all(w in MEASURES or w.isdigit() for w in e[len(f"sensor.{own}_"):].split("_"))]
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
        self.low = {}             # entity -> since when a burning lamp uses next to nothing
        self.found, self.until = {}, 0.0        # sensors found by themselves, kept for a minute

    @property
    def lamps(self):
        return {l["entity_id"]: l["power"] for r in self.app.config["rooms"] for l in r["lamps"]}

    def sensors(self, entity):
        """Sensors that measure this lamp, chosen or found."""
        chosen = self.lamps.get(entity, "none")
        if chosen:
            return [] if chosen == "none" else [chosen] if isinstance(chosen, str) else chosen
        if self.until <= time.time():
            self.found, self.until = {}, time.time() + 60
        if entity not in self.found:
            self.found[entity] = sensor_of(entity, self.ha.states, self.entries)
        return [self.found[entity]] if self.found[entity] else []

    def value(self, sensors):
        """With several the highest one counts: a lamp may be connected here or there."""
        return max((w for w in (watts(self.ha.states.get(s)) for s in sensors) if w is not None), default=None)

    def need(self, entity):
        """Watts a burning lamp uses at least. Lamps known to need less than the general value are measured by their own."""
        least, usual = self.app.config["settings"]["min_power"], self.usual.get(entity)
        return min(least, usual / 2) if usual else least

    def expect(self, entity, on, now):
        """The simulation is about to switch a lamp."""
        self.open.pop(entity, None)
        if not self.app.config["settings"]["check_power"] or self.ha.on(entity) is not (not on):
            return                # already as wanted: nothing will change
        sensors = self.sensors(entity)
        before = self.value(sensors)
        self.low.pop(entity, None)
        usual = self.usual.get(entity)
        if before is None or not on and before < 2 * RISE:
            return
        if usual and (before > usual / 2 if on else before < usual / 2):
            return                # the sensor has not even reported the last change yet
        self.open[entity] = {"on": on, "sensors": sensors, "before": before, "since": now, "due": now + self.patience(entity, on), "again": False}

    def _seen(self, entity, on):
        """Delays of the sensor of a lamp. At first those of other lamps of the same integration have to do."""
        own = self.delays.get(self._key(entity, on), [])
        if len(own) >= KNOWN:
            return own
        platform = lambda e: (self.entries.get(e) or {}).get("platform")
        kind = platform(entity)
        others = [d for e in self.lamps if kind and e != entity and platform(e) == kind for d in self.delays.get(self._key(e, on), [])]
        return own + others if len(others) >= 2 * KNOWN else own

    def patience(self, entity, on):
        seen = self._seen(entity, on)
        return UNSURE if len(seen) < KNOWN else min(LONGEST, max(self.app.config["settings"]["power_wait"], 3 * max(seen)))

    def verdict(self, entity, on):
        """Seconds until a missing reaction says something. Its sensor may be much slower than those of other lamps, for example with a small load."""
        known = len(self.delays.get(self._key(entity, on), [])) >= KNOWN
        return self.patience(entity, on) if known else max(UNSURE, self.patience(entity, on))

    def overdue(self, entity, seconds):
        """Whether the sensor would have reported a lamp that has been on for so long; None if it is not known yet."""
        own = self.delays.get(self._key(entity, True), [])
        return seconds > max(own) if len(own) >= KNOWN else None

    def slow(self, entity):
        """Whether the sensor is known to take its time."""
        return max(self._seen(entity, True), default=0) > QUICK

    def _clear_case(self, entity, entry, value):
        return entry["on"] and value < self.need(entity) and len(self.delays.get(self._key(entity, True), [])) >= SURE and not self.slow(entity)

    @staticmethod
    def _key(entity, on):
        return f"{entity} {'on' if on else 'off'}"

    def _reacted(self, entity, entry, value):
        if entry["on"]:
            return value - entry["before"] >= RISE and value >= self.need(entity)
        # Something else may be connected to the same sensor.
        return entry["before"] - value >= max(RISE, 0.5 * min(entry["before"], self.usual.get(entity, entry["before"])))

    def check(self, now):
        if not self.app.config["settings"]["check_power"]:
            self.open.clear()
            self.low.clear()
            if self.failed:
                self.failed.clear()
                self.app.save_state()
            return
        for entity in [e for e in self.failed if self.lamps.get(e, "none") == "none"]:
            del self.failed[entity]
            self.app.save_state()
        for entity, entry in list(self.open.items()):
            value = self.value(entry["sensors"])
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
            elif now - entry["since"] < self.verdict(entity, entry["on"]):
                entry["due"] = entry["since"] + self.verdict(entity, entry["on"])
            else:
                entry["due"] = float("inf")           # keep watching: it may just be slower than usual
                key = self._key(entity, entry["on"])
                self.misses[key] = self.misses.get(key, 0) + 1
                if entity not in self.failed and self.misses[key] >= (1 if self._clear_case(entity, entry, value) else DOUBT):
                    LOG.warning("%s was switched %s, but its consumption has not changed", entity, "on" if entry["on"] else "off")
                    self.failed[entity] = entry["on"]
                    self.app.save_state()
                    self.app.no_reaction(entity)
        self._watch(now)

    def _watch(self, now):
        """Lamps that the simulation has switched on and that have used power before."""
        for entity in [e for e in self.app.lamps.owned if e in self.lamps and self.ha.on(e) and e not in self.open and e not in self.app.flicker.next]:
            value = self.value(self.sensors(entity))
            if value is None or entity not in self.usual:
                continue
            if value >= self.need(entity):
                self.low.pop(entity, None)
                if self.failed.pop(entity, None) is not None:
                    self.app.save_state()
            elif entity not in self.failed and now - self.low.setdefault(entity, now) >= self.verdict(entity, True):
                LOG.warning("%s is on, but no longer uses any power", entity)
                self.failed[entity] = True
                self.app.save_state()
                self.app.no_reaction(entity)
        for entity in [e for e in self.low if not self.ha.on(e)]:
            del self.low[entity]
