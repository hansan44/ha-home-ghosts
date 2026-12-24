"""Whether it is dark, according to an entity of Home Assistant instead of the sun."""
from __future__ import annotations

from follow import holds
from model import zone_rules

STEADY = 300                  # seconds a new answer has to last, so that passing clouds do not switch lamps


class Darkness:
    def __init__(self, app):
        self.app = app
        self.now = 0.0
        self.answers = {}         # condition -> [answer that counts, new answer, since when]

    def __call__(self, zone):
        """None: not known, e.g. because the sensor is unavailable. Then the sun decides."""
        rule = zone_rules(self.app.config).get(zone, self.app.config["rules"])["darkness"]
        if not rule:
            return None
        answer, key = holds(rule, self.app.ha.states.get(rule["entity"])), tuple(rule.values())
        entry = self.answers.setdefault(key, [answer, answer, self.now])
        if answer != entry[1]:
            entry[1:] = [answer, self.now]
        if answer == entry[0] or entry[0] is None or self.now - entry[2] >= STEADY:
            entry[0] = answer
        return entry[0]

    def live(self):
        """{zone id, "" for the whole home: what the entity says at the moment}"""
        config = self.app.config
        return {z or "": self(z) for z, rules in ((None, config["rules"]), *zone_rules(config).items()) if rules["darkness"]}
