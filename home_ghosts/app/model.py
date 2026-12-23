"""Configuration model: room types, defaults and validation."""
from __future__ import annotations

import math
import re

# mean/sd: suggested stay in minutes. usage: how often used, Monday to Sunday (1 = normal). profile: attractiveness as a destination
# (morning 5-10h, day 10-17h, evening 17-22h, late 22-5h).
# corridor: people switch the light on even when only passing through.
ROOM_TYPES = {
    "living":   {"mean": 45, "sd": 20, "profile": (0.6, 1.5, 4.0, 3.0), "usage": (1, 1, 1, 1, 1, 1.5, 1.5)},
    "kitchen":  {"mean": 15, "sd": 8, "profile": (3.0, 1.5, 2.0, 0.6), "usage": (1, 1, 1, 1, 1, 1.5, 1.5)},
    "dining":   {"mean": 25, "sd": 10, "profile": (1.5, 0.8, 1.5, 0.2), "usage": (1, 1, 1, 1, 1, 1.5, 1.5)},
    "bathroom": {"mean": 9, "sd": 5, "profile": (1.5, 0.5, 0.8, 0.8)},
    "toilet":   {"mean": 4, "sd": 2, "profile": (0.8, 0.7, 0.8, 0.7)},
    "bedroom":  {"mean": 10, "sd": 6, "profile": (0.8, 0.4, 0.5, 0.6)},
    "kids":     {"mean": 35, "sd": 20, "profile": (0.6, 1.2, 1.2, 0.1), "usage": (1, 1, 1, 1, 1, 1.5, 1.5)},
    "office":   {"mean": 50, "sd": 25, "profile": (1.0, 2.5, 1.2, 0.6), "usage": (1, 1, 1, 1, 1, 0.5, 0.5)},
    "hobby":    {"mean": 40, "sd": 20, "profile": (0.2, 0.8, 1.0, 0.4), "usage": (1, 1, 1, 1, 1, 2, 2)},
    "hallway":  {"mean": 1, "sd": 0.5, "profile": (0.05, 0.05, 0.05, 0.02), "corridor": True},
    "stairs":   {"mean": 0.5, "sd": 0.2, "profile": (0.0, 0.0, 0.0, 0.0), "corridor": True},
    "laundry":  {"mean": 7, "sd": 4, "profile": (0.3, 0.4, 0.4, 0.05), "usage": (1, 1, 1, 1, 1, 1.5, 0.5)},
    "storage":  {"mean": 3, "sd": 2, "profile": (0.2, 0.3, 0.3, 0.05)},
    "garage":   {"mean": 8, "sd": 5, "profile": (0.2, 0.3, 0.2, 0.02), "usage": (1, 1, 1, 1, 1, 2, 0.5)},
    "outdoor":  {"mean": 12, "sd": 8, "profile": (0.1, 0.4, 0.5, 0.1), "usage": (1, 1, 1, 1, 1, 1.5, 1.5)},
    # The front door: no lamps, never a destination, people leave the home through it.
    "door":     {"mean": 1, "sd": 0, "profile": (0.0, 0.0, 0.0, 0.0)},
    "other":    {"mean": 10, "sd": 5, "profile": (0.4, 0.5, 0.5, 0.2)},
}

USAGE_STEPS = (0, 0.5, 1, 1.5, 2, 3)
DAY_LIMITS = {"mean": (0.2, 600), "sd": (0, 300), "usage": (0, 3)}


def suggested_days(rtype):
    """Built-in values of a room type for each weekday."""
    kind = ROOM_TYPES[rtype]
    return {"mean": [kind["mean"]] * 7, "sd": [kind["sd"]] * 7, "usage": list(kind.get("usage", (1,) * 7))}


def effective_days(config, room):
    """Values that apply to a room: its own, else those of its type, else the suggestion."""
    return room["days"] or config["types"].get(room["type"]) or suggested_days(room["type"])


SETTINGS = {  # key: (default, min, max)
    "forget_percent": (8, 0, 100),
    "forget_minutes": (30, 1, 600),
    "night_trip_percent": (25, 0, 100),
    "sun_elevation": (0, -18, 20),
}

COLORS = ("#7c6cf0", "#e0719b", "#2fa58c", "#d98a2b", "#3f8fd6", "#a3a02f")
MAX_ROOMS, MAX_PERSONS, MAX_LINKS = 100, 12, 500
_ENTITY = re.compile(r"^(light|switch)\.[a-z0-9_]+$")
_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


class ConfigError(ValueError):
    pass


def _num(value, default, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return default
    return max(low, min(high, value))


def _text(value, default, length=60):
    value = value.strip()[:length] if isinstance(value, str) else ""
    return value or default


def _match(pattern, value):
    return isinstance(value, str) and bool(pattern.match(value))


def _later(value, minutes):
    hour, minute = map(int, value.split(":"))
    total = (hour * 60 + minute + minutes) % 1440
    return f"{total // 60:02d}:{total % 60:02d}"


def _items(raw, key, limit):
    items = raw.get(key, [])
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise ConfigError(f"{key} must be a list of objects")
    if len(items) > limit:
        raise ConfigError(f"too many {key} (max {limit})")
    return items


def _days(raw, base):
    result = {}
    for key, (low, high) in DAY_LIMITS.items():
        values = raw.get(key)
        ok = isinstance(values, list) and len(values) == 7
        result[key] = [_num(v, b, low, high) for v, b in zip(values, base[key])] if ok else list(base[key])
    return result


def _old_days(room, base):
    """Room values of versions before 0.3: one stay, usage for weekdays and weekend."""
    mean, sd = _num(room.get("mean"), base["mean"][0], 0.2, 600), _num(room.get("sd"), base["sd"][0], 0, 300)
    week = _num(room.get("weight"), 1, 0, 3)
    weekend = _num(room.get("weight_weekend"), week, 0, 3)
    usage = [min(USAGE_STEPS, key=lambda s: abs(s - u * (week if d < 5 else weekend))) for d, u in enumerate(base["usage"])]
    days = {"mean": [mean] * 7, "sd": [sd] * 7, "usage": usage}
    return None if days == base else days


def _times(raw, key, default, weekend_days=(), later=0):
    """Seven times. A single one (older versions) is spread over the week."""
    value = raw.get(key)
    if isinstance(value, list) and len(value) == 7:
        return [v if _match(_TIME, v) else default for v in value]
    value = value if _match(_TIME, value) else default
    weekend = raw.get(key + "_weekend")
    weekend = weekend if _match(_TIME, weekend) else _later(value, later)
    return [weekend if d in weekend_days else value for d in range(7)]


def _unique_id(item, seen, kind):
    if not _match(_ID, item.get("id")) or item["id"] in seen:
        raise ConfigError(f"invalid or duplicate {kind} id")
    seen.add(item["id"])
    return item["id"]


def default_config():
    return normalize({"persons": [
        {"id": "p1", "name": "Person 1"},
        {"id": "p2", "name": "Person 2", "wake": "07:30", "sleep": "23:30"},
    ]})


def normalize(raw):
    """Return a clean copy of raw; out-of-range values are clamped, broken structure raises."""
    if not isinstance(raw, dict):
        raise ConfigError("configuration must be an object")
    given = raw.get("types") if isinstance(raw.get("types"), dict) else {}
    types = {}
    for rtype in ROOM_TYPES:
        if rtype != "door" and isinstance(given.get(rtype), dict):
            days = _days(given[rtype], suggested_days(rtype))
            if days != suggested_days(rtype):
                types[rtype] = days
    rooms, room_ids, used = [], set(), set()
    for r in _items(raw, "rooms", MAX_ROOMS):
        rid = _unique_id(r, room_ids, "room")
        rtype = r.get("type") if isinstance(r.get("type"), str) and r["type"] in ROOM_TYPES else "other"
        door = rtype == "door"
        lamps = []
        for lamp in _items(r, "lamps", 100):
            eid = lamp.get("entity_id")
            if _match(_ENTITY, eid) and eid not in used and not door:  # a lamp belongs to one room only
                used.add(eid)
                lamps.append({"entity_id": eid, "chance": round(_num(lamp.get("chance"), 80, 1, 100))})
        if door:
            days = None
        elif isinstance(r.get("days"), dict):
            days = _days(r["days"], types.get(rtype) or suggested_days(rtype))
        elif "days" in r:
            days = None
        else:
            days = _old_days(r, suggested_days(rtype))
        rooms.append({
            "id": rid, "name": _text(r.get("name"), "Room"), "type": rtype,
            "x": round(_num(r.get("x"), 0, -20000, 20000)), "y": round(_num(r.get("y"), 0, -20000, 20000)),
            "w": round(_num(r.get("w"), 180, 60 if door else 100, 2000)), "h": round(_num(r.get("h"), 120, 60 if door else 80, 2000)),
            "days": days,          # None: values of the room type
            "windowless": r.get("windowless") is True,
            "area_id": r["area_id"] if isinstance(r.get("area_id"), str) else None,
            "lamps": lamps,
        })
    links, pairs = [], set()
    for link in _items(raw, "links", MAX_LINKS):
        a, b = link.get("a"), link.get("b")
        if not (isinstance(a, str) and isinstance(b, str)) or a == b or not {a, b} <= room_ids:
            continue
        if frozenset((a, b)) not in pairs:
            pairs.add(frozenset((a, b)))
            links.append({"a": a, "b": b})
    persons, person_ids = [], set()
    for i, p in enumerate(_items(raw, "persons", MAX_PERSONS)):
        days = p["out_days"] if isinstance(p.get("out_days"), list) else [0, 1, 2, 3, 4]
        persons.append({
            "id": _unique_id(p, person_ids, "person"),
            "name": _text(p.get("name"), f"Person {i + 1}"),
            "color": p["color"] if _match(_COLOR, p.get("color")) else COLORS[i % len(COLORS)],
            # Monday to Sunday. "sleep" is the bedtime of the evening of that day, even after midnight.
            "wake": _times(p, "wake", "07:00", (5, 6), 90),
            "sleep": _times(p, "sleep", "23:00", (4, 5), 45),
            # Regularly away from home (0 = Monday), plus spontaneous errands.
            "out": p.get("out") is True,
            "out_days": [d for d in range(7) if d in days],
            "out_from": _times(p, "out_from", "08:00"),
            "out_to": _times(p, "out_to", "17:00"),
            "errand_percent": round(_num(p.get("errand_percent"), 0, 0, 100)),
            "jitter": round(_num(p.get("jitter"), 30, 0, 120)),
            "bedroom": p["bedroom"] if isinstance(p.get("bedroom"), str) and p["bedroom"] in room_ids else None,
        })
    given = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}
    settings = {k: _num(given.get(k), *v) for k, v in SETTINGS.items()}
    return {"types": types, "rooms": rooms, "links": links, "persons": persons, "settings": settings}
