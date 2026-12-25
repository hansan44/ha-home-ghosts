"""Real people take precedence over the ghosts: where somebody is, nothing is switched under them."""
from __future__ import annotations

import time

from analyze import by_hand
from ready import NOT_ON, UNKNOWN

OURS = 15                     # seconds after our own command in which a lamp that goes on was probably switched on by us


class Presence:
    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.known = {}           # entity -> last known answer
        self.last = {}            # room, zone id or "" for the whole home -> when somebody was there last
        self.rooms, self.homes = frozenset(), frozenset()
        self.hands = set(app.state.get("hands") or [])       # lamps switched on by hand
        self.lit = {}             # lamp -> whether it was on

    def _here(self, entity):
        state = (self.ha.states.get(entity) or {}).get("state")
        if state not in UNKNOWN:
            people = entity.startswith(("person.", "device_tracker.")) or state in ("home", "not_home")
            self.known[entity] = state == "home" if people else state.casefold() not in NOT_ON
        return self.known.get(entity, False)

    def _somebody(self, key, entities, now):
        if any([self._here(e) for e in entities]):
            self.last[key] = now
        return bool(entities) and now - self.last.get(key, float("-inf")) < max(1, self.app.config["settings"]["presence_hold"] * 60)

    def check(self, now):
        config = self.app.config
        self.rooms = frozenset(r["id"] for r in config["rooms"] if self._somebody(r["id"], r["presence"], now))
        homes = {z["id"] for z in config["zones"] if self._somebody("zone " + z["id"], z["home"], now)}
        self.homes = frozenset(homes | ({""} if self._somebody("", config["home"], now) else set()))
        if self.hands and not config["settings"]["respect_hand"]:
            self.hands.clear()
            self._save()

    def with_people(self, entity):
        """Whether somebody needs this lamp: it is in their room, or they have switched it on themselves."""
        return entity in self.hands or any(l["entity_id"] == entity for r in self.app.config["rooms"] if r["id"] in self.rooms for l in r["lamps"])

    # ------------------------------------------------------------- switched by hand
    def _save(self):
        self.app.state["hands"] = sorted(self.hands)
        self.app.save_state()

    def look(self):
        """How the lamps are now, after connecting or a change of the setup: what happened before is not known."""
        self.lit = {e: self.app.lamps.on(e) for e in self.app.power.lamps}
        gone = {e for e in self.hands if self.ha.on(e) is False}
        if gone:
            self.hands -= gone
            self._save()

    def lamp(self, entity, state):
        """A lamp of the setup has changed. Notices when somebody has switched it on."""
        before, on = self.lit.get(entity), self.app.lamps.on(entity)
        self.lit[entity] = on
        app = self.app
        if not on:
            if entity in self.hands and on is False:
                self.hands.discard(entity)
                self._save()
            return
        if before is not False or not app.config["settings"]["respect_hand"] or not (app.enabled and app.engine) or app.livetest.busy:
            return
        told, at = app.lamps.told.get(entity, (False, 0))
        if told and time.time() - at < OURS or (state.get("context") or {}).get("user_id") == (self.ha.user or ""):
            return
        cause = app.guard._cause(entity, state)
        if cause and not by_hand(cause[1]):
            return                # an automation
        self.hands.add(entity)
        self._save()
