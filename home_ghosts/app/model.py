"""Configuration model: room types, defaults and validation."""
from __future__ import annotations

import math
import re
from datetime import timedelta

# mean/sd: suggested stay in minutes.
# corridor: people switch the light on even when only passing through.
# profile: rooms that follow the routine of the people (getting up, going to bed, nights) or are
# mostly walked through; they have no curve. The numbers are the additional visits (5-10h, 10-17h, 17-22h, 22-5h), with one factor per weekday.
ROOM_TYPES = {
    "living": {"mean": 45, "sd": 20}, "kitchen": {"mean": 15, "sd": 8}, "dining": {"mean": 25, "sd": 10},
    "bathroom": {"mean": 9, "sd": 5, "profile": (1.5, 0.5, 0.8, 0.8)},
    "toilet": {"mean": 4, "sd": 2, "profile": (0.8, 0.7, 0.8, 0.7)},
    "bedroom": {"mean": 10, "sd": 6, "profile": (0.8, 0.4, 0.5, 0.6)},
    "kids": {"mean": 35, "sd": 20}, "office": {"mean": 50, "sd": 25}, "hobby": {"mean": 40, "sd": 20},
    "hallway": {"mean": 1, "sd": 0.5, "corridor": True, "profile": (0.05, 0.05, 0.05, 0.02)},
    "stairs": {"mean": 0.5, "sd": 0.2, "corridor": True, "profile": (0.0, 0.0, 0.0, 0.0)},
    "laundry": {"mean": 7, "sd": 4}, "storage": {"mean": 3, "sd": 2}, "garage": {"mean": 8, "sd": 5},
    "outdoor": {"mean": 12, "sd": 8},
    # The front door: no lamps, never a destination, people leave the home through it.
    "door": {"mean": 1, "sd": 0},
    "other": {"mean": 10, "sd": 5},
}

# How often a room is used in the course of a day: (hour, 0-100) from 0 to 24 h, one curve for
# weekdays, then Saturday and Sunday if they differ. See weight() for the meaning of the values.
CURVES = {
    "living": (((0, 45), (1.5, 20), (5, 5), (7, 30), (12, 40), (16, 50), (19, 85), (21.5, 90), (24, 60)),
               ((0, 60), (2, 25), (6, 5), (9, 45), (13, 60), (16, 65), (19.5, 88), (22, 90), (24, 70))),
    "kitchen": (((0, 15), (5, 15), (7, 75), (9, 45), (10.5, 25), (12.5, 65), (14.5, 30), (18.5, 75), (20.5, 35), (24, 15)),
                ((0, 15), (6, 10), (9.5, 80), (11.5, 45), (13, 70), (15, 50), (18.5, 75), (21, 35), (24, 20))),
    "dining": (((0, 0), (6, 10), (7.5, 55), (9.5, 15), (12.5, 45), (14, 15), (17.5, 25), (19, 65), (20.5, 25), (24, 0)),
               ((0, 0), (7, 5), (9.5, 65), (11.5, 30), (13, 60), (15, 35), (19, 68), (21, 30), (24, 0))),
    "kids": (((0, 5), (6, 10), (7, 38), (9, 20), (13, 35), (15.5, 55), (18, 50), (20, 30), (22, 8), (24, 5)),
             ((0, 5), (7, 15), (9, 50), (12, 50), (16, 58), (18, 52), (20.5, 30), (22, 8), (24, 5))),
    "office": (((0, 15), (5, 10), (8, 45), (10, 70), (12.5, 45), (15, 68), (18, 40), (20, 40), (24, 20)),
               ((0, 15), (7, 10), (11, 35), (16, 35), (20, 32), (24, 18))),
    "hobby": (((0, 10), (8, 10), (13, 30), (17, 35), (20, 45), (22, 30), (24, 12)),
              ((0, 12), (8, 15), (11, 50), (15, 58), (19, 45), (22, 35), (24, 15))),
    "laundry": (((0, 3), (7, 20), (10, 28), (18, 28), (21, 10), (24, 3)),
                ((0, 3), (8, 20), (11, 38), (16, 32), (19, 15), (24, 3)),
                ((0, 3), (9, 8), (13, 16), (19, 14), (24, 3))),
    "storage": (((0, 3), (7, 15), (12, 22), (18, 22), (22, 8), (24, 3)),),
    "garage": (((0, 2), (7, 22), (9, 15), (17, 25), (20, 10), (24, 2)),
               ((0, 2), (9, 25), (13, 38), (17, 30), (20, 10), (24, 2)),
               ((0, 2), (10, 12), (14, 16), (20, 8), (24, 2))),
    "outdoor": (((0, 2), (7, 12), (13, 24), (18, 34), (21, 20), (24, 4)),
                ((0, 5), (8, 20), (13, 38), (18, 38), (21.5, 30), (24, 8))),
    "door": (((0, 0), (24, 0)),),
    "other": (((0, 10), (7, 25), (14, 28), (20, 28), (24, 12)),),
}
MAX_POINTS = 40
PROFILES = {t: kind["profile"] for t, kind in ROOM_TYPES.items() if "profile" in kind}
PROFILE_SCALE = 6             # brings profiles to the scale of the curves
USAGE_STEPS = (0, 0.5, 1, 1.5, 2, 3)


def curve_at(points, hour):
    """Smooth curve through the points without overshoot (monotone cubic). app.js does the same."""
    i = max(1, next((k for k, p in enumerate(points) if p[0] >= hour), len(points) - 1))

    def slope(k):  # of the segment before point k
        return (points[k][1] - points[k - 1][1]) / (points[k][0] - points[k - 1][0])

    def tangent(k):
        if k == 0 or k == len(points) - 1:
            return slope(max(k, 1))
        a, b = slope(k), slope(k + 1)
        if a * b <= 0:
            return 0
        left, right = points[k][0] - points[k - 1][0], points[k + 1][0] - points[k][0]
        w1, w2 = 2 * right + left, right + 2 * left
        return (w1 + w2) / (w1 / a + w2 / b)

    (x0, y0), (x1, y1) = points[i - 1], points[i]
    h = x1 - x0
    s = (hour - x0) / h
    return max(0, min(100, y0 * (1 + 2 * s) * (1 - s) ** 2 + tangent(i - 1) * h * s * (1 - s) ** 2
                      + y1 * s * s * (3 - 2 * s) + tangent(i) * h * s * s * (s - 1)))


def day_index(rtype, moment):
    """Weekday whose values apply. Rooms with a profile count the night until 5 am to the day before."""
    return (moment - timedelta(hours=5) if rtype in PROFILES else moment).weekday()


def weight(rtype, days, moment):
    """Chance of a room to be chosen at a local time, relative to other rooms."""
    day = day_index(rtype, moment)
    if rtype in PROFILES:
        slot = 0 if 5 <= moment.hour < 10 else 1 if 10 <= moment.hour < 17 else 2 if 17 <= moment.hour < 22 else 3
        return PROFILES[rtype][slot] * days["usage"][day] / PROFILE_SCALE
    # Squared, so rarely used rooms stay adjustable.
    return (curve_at(days["curve"][day], moment.hour + moment.minute / 60) / 100) ** 2


def suggested_days(rtype):
    """Built-in values of a room type for each weekday."""
    kind = ROOM_TYPES[rtype]
    if rtype in PROFILES:
        return {"mean": [kind["mean"]] * 7, "sd": [kind["sd"]] * 7, "usage": [1] * 7}
    curves = CURVES[rtype]
    days = [curves[0]] * 5 + [curves[min(1, len(curves) - 1)], curves[-1]]
    return {"mean": [kind["mean"]] * 7, "sd": [kind["sd"]] * 7, "curve": [[list(p) for p in c] for c in days]}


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


def _curve(raw, base):
    if not isinstance(raw, list) or not 2 <= len(raw) <= MAX_POINTS:
        return base
    points = {}
    for p in raw:
        if not isinstance(p, list) or len(p) != 2 or None in (_num(p[0], None, 0, 24), _num(p[1], None, 0, 100)):
            return base
        points[round(_num(p[0], 0, 0, 24) * 4) / 4] = round(_num(p[1], 0, 0, 100), 1)
    result = [[x, points[x]] for x in sorted(points)]
    if result[0][0] != 0:
        result.insert(0, [0, result[0][1]])
    if result[-1][0] != 24:
        result.append([24, result[-1][1]])
    return result


def _scaled(curve, factor):
    return [[x, round(min(100, y * math.sqrt(factor)), 1)] for x, y in curve]


# Version 0.3.0 had one number per weekday instead of a curve; these were its suggestions.
_OLD_WEEKEND = {"living": (1.5, 1.5), "kitchen": (1.5, 1.5), "dining": (1.5, 1.5), "kids": (1.5, 1.5), "office": (0.5, 0.5),
                "hobby": (2, 2), "laundry": (1.5, 0.5), "garage": (2, 0.5), "outdoor": (1.5, 1.5)}


def _days(raw, rtype, base):
    result = {}
    for key, low, high in (("mean", 0.2, 600), ("sd", 0, 300), ("usage", 0, 3)):
        if key not in base:
            continue
        values = raw.get(key)
        ok = isinstance(values, list) and len(values) == 7
        result[key] = [_num(v, b, low, high) for v, b in zip(values, base[key])] if ok else list(base[key])
    if rtype in PROFILES:
        return result
    curves, usage = raw.get("curve"), raw.get("usage")
    if isinstance(curves, list) and len(curves) == 7:
        result["curve"] = [_curve(c, b) for c, b in zip(curves, base["curve"])]
    elif isinstance(usage, list) and len(usage) == 7:
        normal = (1,) * 5 + _OLD_WEEKEND.get(rtype, (1, 1))
        result["curve"] = [_scaled(c, _num(u, n, 0, 3) / n)
                           for c, u, n in zip(suggested_days(rtype)["curve"], usage, normal)]
    else:
        result["curve"] = base["curve"]
    return result


def _old_days(room, rtype):
    """Room values of versions before 0.3: one stay, usage for weekdays and weekend."""
    base = suggested_days(rtype)
    week = _num(room.get("weight"), 1, 0, 3)
    weekend = _num(room.get("weight_weekend"), week, 0, 3)
    days = {"mean": [_num(room.get("mean"), base["mean"][0], 0.2, 600)] * 7,
            "sd": [_num(room.get("sd"), base["sd"][0], 0, 300)] * 7}
    if rtype in PROFILES:
        days["usage"] = [min(USAGE_STEPS, key=lambda s: abs(s - (week if d < 5 else weekend))) for d in range(7)]
    else:
        days["curve"] = [_scaled(c, week if d < 5 else weekend) for d, c in enumerate(base["curve"])]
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
            days = _days(given[rtype], rtype, suggested_days(rtype))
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
            days = _days(r["days"], rtype, types.get(rtype) or suggested_days(rtype))
        elif "days" in r:
            days = None
        else:
            days = _old_days(r, rtype)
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
