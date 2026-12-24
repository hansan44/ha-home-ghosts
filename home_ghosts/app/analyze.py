"""Which automations could spoil the simulation? Reads what they do and what starts them, and gives each a score.

Pure functions, nothing is switched here. The score (0-100) says how much an automation is likely to interfere:
what it does with the lamps and shutters of the simulation, and whether it starts although nobody is there.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime

LOG = logging.getLogger("analyze")
RECOMMENDED = 60              # from here on it should be off while the simulation is running
EFFECT = {"off": 70, "toggle": 65, "scene": 55, "cover": 50, "on": 45, "music": 40}
TRIGGER = {"time": 25, "lamp": 25, "other": 5, "left": 0, "motion": -25, "hand": -55}
# Other jobs of an automation that would be missed while it is off.
ALSO = {"security": (-50, ("lock", "alarm_control_panel", "siren", "valve")), "climate": (-10, ("climate", "water_heater", "humidifier"))}
DAY = 86400
_ID = re.compile(r"\b(?:light|switch|group|scene|script|cover|input_boolean)\.[a-z0-9_]+\b")
_AREA = re.compile(r"area_entities\(\s*['\"](.+?)['\"]\s*\)")
_VERB = {"turn_on": "on", "turn_off": "off", "toggle": "toggle", "open": "on", "close": "off"}
# Whole words only: neither "air_pressure" nor "espresso" is a hand. A remote also reports its temperature and battery.
_word = lambda words: re.compile(rf"(?<![a-z])(?:{words})(?![a-z])")
_HAND = _word(r"[a-z]*buttons?|[a-z]*click(?:s|ed)?|(?:key|button|push|short|long|single|double|triple)?press(?:es|ed)?|remotes?")
_HAND_TYPE = _word("key|switch|nfc|tag")
_READING = _word("temperature|temperatur|humidity|pressure|battery|batterie|voltage|signal|linkquality|rssi|lqi")
_CLOCKS = ("time", "time_pattern", "sun", "calendar")
_CLOCK_WORDS = ("now()", "utcnow()", "sun.sun", "sensor.time", "sensor.date", "input_datetime.", "as_timestamp", "today_at")
_SAFETY = {"smoke", "gas", "moisture", "carbon_monoxide", "safety", "tamper", "cold"}
_MOTION = {"motion", "occupancy", "presence", "door", "window", "opening", "garage_door", "vibration", "sound", "moving"}


def _hand(text):
    return bool(_HAND.search(text)) and not _READING.search(text)


def by_hand(source):
    """Whether what Home Assistant says about a trigger looks like a wall switch or remote: then a real person wants something."""
    source = (source or "").lower()
    return source.startswith("event") or bool(re.search(r" (event|button|input_button)\.|\btag ", source)) or not source.startswith("numeric") and _hand(source)


def _list(value):
    return value if isinstance(value, list) else [] if value is None else [value]


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)


def _dynamic(value):
    return any("{{" in s or "{%" in s for s in _strings(value))


class Home:
    """What is known about the home, to resolve groups, areas, devices, labels, scenes and scripts."""

    def __init__(self, states, entities=(), devices=(), areas=(), scripts=None):
        self.states, self.scripts = states, scripts or {}
        self.by_uuid = {e["id"]: e["entity_id"] for e in entities if e.get("id")}
        self.names = {}
        for eid, state in states.items():
            if eid.startswith("light."):
                self.names.setdefault((state.get("attributes", {}).get("friendly_name") or "").strip(), eid)
        self.places = {}          # ("area" | "device" | "label" | "floor", id) -> entities
        device = {d["id"]: d for d in devices}
        area = {a["area_id"]: a for a in areas}
        for e in entities:
            d = device.get(e.get("device_id")) or {}
            place = e.get("area_id") or d.get("area_id")
            a = area.get(place) or {}
            keys = [("device", e.get("device_id")), ("area", place), ("area", a.get("name")), ("floor", a.get("floor_id"))]
            keys += [("label", label) for x in (e, d, a) for label in x.get("labels") or ()]
            for key in keys:
                if key[1]:
                    self.places.setdefault(key, set()).add(e["entity_id"])

    def expand(self, entity, seen=None):
        """A group and its members, down to the single lamps."""
        seen = set() if seen is None else seen
        entity = self.by_uuid.get(entity, entity)
        if entity in seen:
            return seen
        seen.add(entity)
        attributes = self.states.get(entity, {}).get("attributes", {})
        if entity.startswith("scene."):
            return seen
        members = attributes.get("entity_id")
        for member in members if isinstance(members, (list, tuple)) else ():
            self.expand(member, seen)
        if attributes.get("is_hue_group") and not members:
            for name in attributes.get("lights") or ():
                if str(name).strip() in self.names:
                    self.expand(self.names[str(name).strip()], seen)
        return seen

    def targets(self, action, mentioned):
        """(entities, sure) an action refers to. `mentioned` are entities found in templates around it."""
        data = action.get("data") or action.get("service_data") or {}
        spots = [x for x in (action.get("target"), data, action) if isinstance(x, dict)]
        found, sure = set(), True
        for kind in ("entity", "device", "area", "floor", "label"):
            for value in [v for s in spots for v in _list(s.get(f"{kind}_id"))]:
                if not isinstance(value, str):
                    continue
                if _dynamic(value):
                    found |= mentioned
                    sure = False
                elif kind == "entity":
                    for eid in value.split(","):
                        eid = eid.strip()
                        found |= {e for e in self.states} if eid == "all" else self.expand(eid)
                else:
                    for eid in self.places.get((kind, value), ()):
                        found |= self.expand(eid)
        if any(_dynamic(s) for s in spots if isinstance(s, str)) or isinstance(action.get("target"), str):
            found |= mentioned
            sure = False
        return found, sure

    def mentioned(self, config):
        """Entities named in templates, variables and loops."""
        found = set()

        def visit(node, inside):
            if isinstance(node, dict):
                for key, value in node.items():
                    visit(value, inside or key in ("variables", "for_each"))
            elif isinstance(node, list):
                for value in node:
                    visit(value, inside)
            elif isinstance(node, str) and (inside or _dynamic(node)):
                for eid in _ID.findall(node):
                    if eid in self.states:
                        found.update(self.expand(eid))
                for name in _AREA.findall(node):
                    found.update(self.places.get(("area", name), ()))
                for domain in ("light", "switch", "cover"):
                    if f"states.{domain}" in node:
                        found.update(e for e in self.states if e.startswith(domain + "."))
        visit(config, False)
        return found


def effects(home, config, depth=0, done=None):
    """What a list of actions does: {(entity, verb): sure}. Follows scripts and scenes. Other jobs: (kind, "also")."""
    done = set() if done is None else done
    mentioned, result = home.mentioned(config), {}

    def add(entities, verb, sure=True):
        for e in entities:
            result[e, verb] = sure or result.get((e, verb), False)

    def also(domain):
        for kind, (_, domains) in ALSO.items():
            if domain in domains:
                result[kind, "also"] = True

    def script(entity, sure=True):
        if entity in home.scripts and entity not in done and depth < 6:
            for (e, verb), certain in effects(home, home.scripts[entity], depth + 1, done | {entity}).items():
                add([e], verb, sure and certain)

    def scene(entities, sure=True):
        for s in entities:
            if s.startswith("scene."):
                members = home.states.get(s, {}).get("attributes", {}).get("entity_id")
                for member in members if isinstance(members, (list, tuple)) else ():
                    add(home.expand(member), "scene", sure)

    def visit(node):
        if isinstance(node, list):
            for item in node:
                visit(item)
            return
        if not isinstance(node, dict) or node.get("enabled") is False:
            return
        service = node.get("action") or node.get("service")
        if isinstance(service, str):
            call(node, service)
        elif isinstance(node.get("scene"), str):
            scene([node["scene"]])
        elif node.get("domain") in ("light", "switch", "cover") and isinstance(node.get("type"), str) and "condition" not in node and "trigger" not in node and "platform" not in node:
            verb = _VERB.get(node["type"], "on" if node["type"].startswith(("bright", "set_", "flash")) else None)
            if verb:
                found, sure = home.targets({"entity_id": node.get("entity_id")} if node.get("entity_id") else {"device_id": node.get("device_id")}, mentioned)
                add([e for e in found if e.startswith(node["domain"] + ".")], verb, sure)
        elif isinstance(node.get("type"), str) and node.get("device_id") and "condition" not in node:
            also(str(node.get("domain")))
        for key, value in node.items():
            if key not in ("data", "service_data", "target", "conditions", "condition", "if", "while", "until", "wait_for_trigger", "variables"):
                visit(value)

    def call(node, service):
        domain, _, verb = service.partition(".")
        found, sure = home.targets(node, mentioned)
        also(domain)
        if _dynamic(service):
            verb = "off" if "turn_off" in service and "turn_on" not in service else "toggle"
            domain, sure = re.split(r"[^a-z_]", service)[0] or "homeassistant", False
        if domain == "script":
            for entity in found if verb in ("turn_on", "toggle") else [service]:
                script(entity, sure)
        elif domain == "scene":
            if verb == "turn_on":
                scene(found, sure)
            elif verb == "apply":
                data = node.get("data")          # may be a template
                wanted = data.get("entities") if isinstance(data, dict) else None
                add({x for e in (wanted if isinstance(wanted, dict) else ()) for x in home.expand(e)}, "scene", sure)
        elif domain == "cover":
            add([e for e in found if e.startswith("cover.")], "off" if verb.startswith("close") else "toggle" if verb == "toggle" else "on", sure)
        elif domain == "media_player":
            add([e for e in found if e.startswith("media_player.")], "music", sure)
        elif domain in ("light", "switch", "homeassistant", "group", "input_boolean", "hue") and verb in ("turn_on", "turn_off", "toggle", "activate_scene"):
            for entity in found:
                kind = entity.split(".")[0]
                if domain in ("homeassistant", "group") or kind == domain:
                    if kind == "scene":
                        scene([entity], sure)
                    elif kind == "script":
                        script(entity, sure)
                    else:
                        add([entity], _VERB.get(verb, "scene"), sure)
    visit(config)
    return result


def triggers(home, config, lamps):
    """Kinds of triggers of an automation, plus "safety" for those that protect the home."""
    kinds = set()

    def visit(t):
        if isinstance(t, list):
            for x in t:
                visit(x)
            return
        if not isinstance(t, dict) or t.get("enabled") is False:
            return
        if "triggers" in t and "trigger" not in t:
            visit(t["triggers"])
            return
        platform = t.get("trigger") or t.get("platform") or ""
        entities = [home.by_uuid.get(e, e) for e in _list(t.get("entity_id")) if isinstance(e, str)]
        text = " ".join(_strings({k: v for k, v in t.items() if k not in ("id", "alias")})).lower()
        classes = {home.states.get(e, {}).get("attributes", {}).get("device_class") for e in entities}
        domains = {e.split(".")[0] for e in entities}
        if classes & _SAFETY or "alarm_control_panel" in domains or any(w in text for w in ("smoke", "alarm_control_panel", "water_leak")):
            kinds.add("safety")
        elif platform in _CLOCKS or domains & {"input_datetime", "schedule", "sun", "calendar"}:
            kinds.add("time")
        elif platform == "event":
            event = " ".join(_strings(t.get("event_type"))).lower()
            system = event.startswith(("homeassistant", "timer")) or event.endswith(("_updated", "_reloaded", "_changed", "_triggered", "call_service"))
            kinds.add("other" if system else "hand")
        elif platform in ("tag", "conversation") or domains & {"button", "input_button", "event", "remote"}:
            kinds.add("hand")
        elif platform == "device":
            kind = f"{t.get('type', '')} {t.get('subtype', '')}".lower()
            kinds.add("motion" if any(w in kind for w in ("motion", "occupied", "opened", "present")) and "not_" not in kind else
                      "hand" if t.get("subtype") is not None or _hand(kind) or _HAND_TYPE.search(kind) else "other")
        elif platform in ("zone", "geo_location") or domains & {"person", "device_tracker", "zone"}:
            kinds.add("left" if t.get("event") == "leave" or "not_home" in _list(t.get("to")) or t.get("from") == "home" else "motion")
        elif {x for e in entities for x in home.expand(e)} & lamps:
            kinds.add("lamp")
        elif classes & _MOTION:
            kinds.add("motion")
        elif platform == "template" and any(w in text for w in _CLOCK_WORDS):
            kinds.add("time")
        elif platform != "homeassistant":
            kinds.add("other")
    visit(_list(config.get("triggers", config.get("trigger"))))
    return kinds


def _somebody_home(config):
    """Whether it only runs while somebody is at home."""
    def needs(c):
        if isinstance(c, list):
            return any(needs(x) for x in c)
        if not isinstance(c, dict) or c.get("condition") in ("or", "not"):
            return False
        if c.get("condition") == "state":
            return "home" in _list(c.get("state")) and any(str(e).startswith(("person.", "device_tracker.")) for e in _list(c.get("entity_id")))
        if c.get("condition") == "numeric_state":
            return "zone.home" in _list(c.get("entity_id")) and c.get("above") is not None
        return needs(c.get("conditions"))
    return needs(_list(config.get("conditions", config.get("condition"))))


def analyse(home, configs, lamps, covers=(), helpers=(), observed=None, now=None, speakers=()):
    """{automation: {"score", "reasons", "entities", "locked"}}. `observed`: automation -> what it was seen doing."""
    lamps, covers, speakers, observed, now = set(lamps), set(covers), set(speakers), observed or {}, now or time.time()
    result = {}
    for automation, config in configs.items():
        try:
            result[automation] = _judge(home, automation, config if isinstance(config, dict) else {}, lamps, covers, speakers, helpers, observed, now)
        except Exception:  # one with something unforeseen in it must not spoil the others
            LOG.warning("%s cannot be judged", automation, exc_info=True)
            result[automation] = {"score": 0, "reasons": [], "entities": [], "locked": any(h in s for s in _strings(config) for h in helpers)}
    return result


def _judge(home, automation, config, lamps, covers, speakers, helpers, observed, now):
    done = effects(home, _list(config.get("actions", config.get("action"))))
    locked = any(e in helpers for e, _ in done)
    hits = {}                 # verb -> entities
    for (entity, verb), sure in done.items():
        if entity in lamps or entity in covers or entity in speakers:
            hits.setdefault("cover" if entity in covers else "music" if entity in speakers else verb, set()).add((entity, sure))
    touched = {e for found in hits.values() for e, _ in found}
    kinds = triggers(home, config, lamps)
    state = home.states.get(automation, {})
    reasons, score = [], 0
    if hits:
        verb = max(hits, key=lambda v: (EFFECT[v] * (1 if any(s for _, s in hits[v]) else .8), v))
        sure = any(s for _, s in hits[verb])
        score = EFFECT[verb] * (1 if sure else .8)
        reasons.append({"code": verb if sure else verb + "_maybe", "n": len({e for e, _ in hits[verb]})})
        score += max((TRIGGER[k] for k in kinds if k in TRIGGER), default=0)
        reasons += [{"code": "t_" + k} for k in sorted(kinds, key=lambda k: -TRIGGER.get(k, 99))]
        if len(touched & lamps) >= 3 and len(touched & lamps) * 2 >= len(lamps):
            score += 10
            reasons.append({"code": "many"})
        for kind, (points, _) in ALSO.items():
            if (kind, "also") in done:
                score += points
                reasons.append({"code": "also_" + kind})
        if _somebody_home(config):
            score -= 30
            reasons.append({"code": "home"})
        days = _days_since(state.get("attributes", {}).get("last_triggered"), now)
        if days is None or days > 60:
            score -= 15
            reasons.append({"code": "never" if days is None else "ago", "n": round(days or 0)})
        else:
            score += 5 if days <= 7 else 0
            reasons.append({"code": "ago", "n": int(days)})
    seen = observed.get(automation)
    if seen == "off":
        score = max(score, 95)
        reasons.insert(0, {"code": "seen"})
    elif seen == "hand":
        score = min(score, 20)
    if "safety" in kinds:
        score = min(score, 10)
    if state.get("state") == "off" and hits:
        reasons.insert(0, {"code": "disabled"})
    if locked:
        score, reasons = 0, [{"code": "locked"}]
    return {"score": max(0, min(100, round(score))), "reasons": reasons, "entities": sorted(touched), "locked": locked}


def _days_since(value, now):
    try:
        return max(0.0, (now - datetime.fromisoformat(value).timestamp()) / DAY)
    except (TypeError, ValueError):
        return None
