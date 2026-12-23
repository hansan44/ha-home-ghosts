"""Configuration model: room types, defaults and validation."""
from __future__ import annotations

import math
import re

# mean/sd: suggested stay in minutes. profile: attractiveness as a destination
# (morning 5-10h, day 10-17h, evening 17-22h, late 22-5h).
# weekend: factors on the profile for Saturday and Sunday, where they differ.
# corridor: people switch the light on even when only passing through.
ROOM_TYPES = {
    "living":   {"mean": 45, "sd": 20, "profile": (0.6, 1.5, 4.0, 3.0), "weekend": (1.3, 1.8, 1, 1.2)},
    "kitchen":  {"mean": 15, "sd": 8, "profile": (3.0, 1.5, 2.0, 0.6), "weekend": (1.3, 1.4, 1, 1)},
    "dining":   {"mean": 25, "sd": 10, "profile": (1.5, 0.8, 1.5, 0.2), "weekend": (1.5, 1.5, 1.1, 1)},
    "bathroom": {"mean": 9, "sd": 5, "profile": (1.5, 0.5, 0.8, 0.8)},
    "toilet":   {"mean": 4, "sd": 2, "profile": (0.8, 0.7, 0.8, 0.7)},
    "bedroom":  {"mean": 10, "sd": 6, "profile": (0.8, 0.4, 0.5, 0.6), "weekend": (1.3, 1, 1, 1)},
    "kids":     {"mean": 35, "sd": 20, "profile": (0.6, 1.2, 1.2, 0.1), "weekend": (1.8, 1.6, 1, 1.5)},
    "office":   {"mean": 50, "sd": 25, "profile": (1.0, 2.5, 1.2, 0.6), "weekend": (0.25, 0.3, 0.5, 0.7)},
    "hobby":    {"mean": 40, "sd": 20, "profile": (0.2, 0.8, 1.0, 0.4), "weekend": (2, 2.2, 1.2, 1.3)},
    "hallway":  {"mean": 1, "sd": 0.5, "profile": (0.05, 0.05, 0.05, 0.02), "corridor": True},
    "stairs":   {"mean": 0.5, "sd": 0.2, "profile": (0.0, 0.0, 0.0, 0.0), "corridor": True},
    "laundry":  {"mean": 7, "sd": 4, "profile": (0.3, 0.4, 0.4, 0.05), "weekend": (1.2, 1.6, 0.8, 1)},
    "storage":  {"mean": 3, "sd": 2, "profile": (0.2, 0.3, 0.3, 0.05)},
    "garage":   {"mean": 8, "sd": 5, "profile": (0.2, 0.3, 0.2, 0.02), "weekend": (1.2, 1.8, 1, 1)},
    "outdoor":  {"mean": 12, "sd": 8, "profile": (0.1, 0.4, 0.5, 0.1), "weekend": (1.5, 1.8, 1.3, 1.5)},
    "other":    {"mean": 10, "sd": 5, "profile": (0.4, 0.5, 0.5, 0.2)},
}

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
    rooms, room_ids, used = [], set(), set()
    for r in _items(raw, "rooms", MAX_ROOMS):
        rid = _unique_id(r, room_ids, "room")
        rtype = r.get("type") if isinstance(r.get("type"), str) and r["type"] in ROOM_TYPES else "other"
        lamps = []
        for lamp in _items(r, "lamps", 100):
            eid = lamp.get("entity_id")
            if _match(_ENTITY, eid) and eid not in used:  # a lamp belongs to one room only
                used.add(eid)
                lamps.append({"entity_id": eid, "chance": round(_num(lamp.get("chance"), 80, 1, 100))})
        rooms.append({
            "id": rid, "name": _text(r.get("name"), "Room"), "type": rtype,
            "x": round(_num(r.get("x"), 0, -20000, 20000)), "y": round(_num(r.get("y"), 0, -20000, 20000)),
            "w": round(_num(r.get("w"), 180, 100, 2000)), "h": round(_num(r.get("h"), 120, 80, 2000)),
            "mean": _num(r.get("mean"), ROOM_TYPES[rtype]["mean"], 0.2, 600),
            "sd": _num(r.get("sd"), ROOM_TYPES[rtype]["sd"], 0, 300),
            "weight": _num(r.get("weight"), 1, 0, 3),
            "weight_weekend": _num(r.get("weight_weekend"), _num(r.get("weight"), 1, 0, 3), 0, 3),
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
        wake = p["wake"] if _match(_TIME, p.get("wake")) else "07:00"
        sleep = p["sleep"] if _match(_TIME, p.get("sleep")) else "23:00"
        persons.append({
            "id": _unique_id(p, person_ids, "person"),
            "name": _text(p.get("name"), f"Person {i + 1}"),
            "color": p["color"] if _match(_COLOR, p.get("color")) else COLORS[i % len(COLORS)],
            "wake": wake,
            "sleep": sleep,
            # Mornings of Saturday and Sunday, nights after Friday and Saturday.
            "wake_weekend": p["wake_weekend"] if _match(_TIME, p.get("wake_weekend")) else _later(wake, 90),
            "sleep_weekend": p["sleep_weekend"] if _match(_TIME, p.get("sleep_weekend")) else _later(sleep, 45),
            "jitter": round(_num(p.get("jitter"), 30, 0, 120)),
            "bedroom": p["bedroom"] if isinstance(p.get("bedroom"), str) and p["bedroom"] in room_ids else None,
        })
    given = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}
    settings = {k: _num(given.get(k), *v) for k, v in SETTINGS.items()}
    return {"rooms": rooms, "links": links, "persons": persons, "settings": settings}
