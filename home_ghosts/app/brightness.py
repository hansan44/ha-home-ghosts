"""How bright people have their lamps, to learn a range from it later.

Home Assistant does not keep the brightness of a lamp in its history. So the app writes it down itself: for each day and
lamp the seconds at each percent, and how often it was switched on. Only lamps of the setup that can be dimmed, and only
while neither the simulation nor a test is in charge of them. It stays on this system, for as long as anything can be learned from it.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from flicker import dimmable
from learn import MAX_DAYS, dim_range

FILE = "brightness.json"
SAVE = 600                    # seconds between two times it is stored
EVERY = 30                    # seconds between two looks at the lamps; what is shorter does not matter
GAP = 90                      # seconds without a look, after which it is not known what they did


class Brightness:
    def __init__(self, app):
        self.app = app
        stored = app._load(FILE)
        self.stored = stored if isinstance(stored, dict) and isinstance(stored.get("since"), str) and isinstance(stored.get("days"), dict) else {"since": None, "days": {}}
        self.last, self.saved, self.changed = None, 0, False
        self.today = None
        self.shining = set()

    @property
    def since(self):
        return self.stored["since"]

    def _used(self):
        """Lamps that are on without us, and how bright: percent."""
        app, used = self.app, {}
        if app.livetest.busy:
            return used
        simulated = {l["entity_id"] for r in app.engine.rooms.values() for l in r["lamps"]} if app.enabled and app.engine else ()
        for entity in (l["entity_id"] for r in app.config["rooms"] for l in r["lamps"]):
            if entity in simulated or not app.ha.on(entity) or entity in app.flicker.before or entity in app.lamps.owned or entity in app.lamps.wanted:
                continue
            state = app.ha.states[entity]
            value = state.get("attributes", {}).get("brightness")
            if dimmable(entity, state) and isinstance(value, (int, float)):
                used[entity] = max(1, min(100, round(value / 2.55)))
        return used

    def check(self, now):
        if self.last and 0 <= now - self.last < EVERY:
            return
        today, passed = datetime.fromtimestamp(now, self.app.tz).date(), now - self.last if self.last else 0
        self.last = now
        if not self.since:
            self.stored["since"], self.changed = today.isoformat(), True
        if today != self.today:            # old days go even if no lamp is used any more
            self.today = today
            self.changed = self.changed or any(d < self._oldest(today) for d in self.stored["days"])
        used = self._used()
        for entity, percent in used.items():
            entry = self.stored["days"].setdefault(today.isoformat(), {}).setdefault(entity, {"times": 0})
            if entity not in self.shining:
                entry["times"] += 1
            if 0 < passed <= GAP:
                entry[str(percent)] = entry.get(str(percent), 0) + passed
            self.changed = True
        self.shining = set(used)
        if self.changed and not 0 <= now - self.saved < SAVE:
            self.save(now, today)

    @staticmethod
    def _oldest(today):
        return (today - timedelta(days=MAX_DAYS)).isoformat()

    def shut_down(self):
        if self.changed:
            now = datetime.now(self.app.tz)
            self.save(now.timestamp(), now.date())

    def save(self, now, today):
        oldest = self._oldest(today)
        self.stored["days"] = {d: {e: {k: round(v, 1) for k, v in seen.items()} for e, seen in lamps.items()} for d, lamps in self.stored["days"].items() if d >= oldest}
        self.saved, self.changed = now, False
        self.app._store(FILE, self.stored)

    def about(self):
        """What the user is told of it; None: there is nothing."""
        lamps = {e for seen in self.stored["days"].values() for e in seen}
        file = self.app.data / FILE
        return {"since": self.since, "lamps": len(lamps), "bytes": file.stat().st_size if file.exists() else 0} if lamps else None

    def clear(self):
        self.stored, self.shining = {"since": None, "days": {}}, set()
        self.changed, self.saved = False, 0
        (self.app.data / FILE).unlink(missing_ok=True)

    def ranges(self, start: date, end: date, lamps):
        """Per lamp the range to propose, see dim_range; those of which too little is known are missing."""
        found = {}
        for lamp in lamps:
            spent, times = {}, 0
            for day, seen in self.stored["days"].items():
                if start.isoformat() <= day <= end.isoformat() and lamp in seen:
                    times += seen[lamp].get("times", 0)
                    for percent, seconds in seen[lamp].items():
                        if percent != "times":
                            spent[int(percent)] = spent.get(int(percent), 0) + seconds
            limits = dim_range(spent, times)
            if limits is not False:
                found[lamp] = limits
        return found
