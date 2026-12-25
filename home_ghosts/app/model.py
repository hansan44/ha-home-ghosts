"""Configuration model: room types, defaults and validation."""
from __future__ import annotations

import math
import re
from datetime import date, timedelta

from texts import LANGUAGES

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

# How long people stay who enter at that time: (hour, minutes), arranged like CURVES.
# Types that are missing here have the same stay ("mean" above) all day.
STAYS = {
    "living": (((0, 45), (6, 15), (9, 30), (16, 35), (20, 70), (22, 60), (24, 45)),
               ((0, 50), (8, 25), (13, 45), (17, 50), (20, 80), (22.5, 65), (24, 50))),
    "kitchen": (((0, 6), (6, 12), (7.5, 15), (10, 8), (12.5, 22), (14.5, 8), (18.5, 28), (20.5, 12), (24, 6)),
                ((0, 6), (8, 15), (9.5, 30), (11.5, 12), (13, 28), (15, 15), (18.5, 32), (21, 12), (24, 6))),
    "dining": (((0, 10), (7.5, 15), (10, 12), (12.5, 25), (15, 15), (19, 35), (21, 25), (24, 10)),
               ((0, 10), (8, 20), (10, 40), (11.5, 20), (13, 35), (15.5, 30), (19, 45), (21.5, 30), (24, 10))),
    "kids": (((0, 20), (7, 15), (10, 25), (15, 40), (18, 35), (20.5, 25), (24, 20)),
             ((0, 20), (8, 30), (11, 50), (16, 50), (19, 35), (21, 25), (24, 20))),
    "office": (((0, 25), (7, 20), (10, 70), (12.5, 35), (15, 65), (18, 35), (21, 35), (24, 25)),
               ((0, 20), (10, 30), (16, 35), (24, 20))),
    "hobby": (((0, 25), (10, 25), (17, 40), (20, 55), (22, 35), (24, 25)),
              ((0, 25), (9, 30), (14, 65), (19, 50), (24, 25))),
    "garage": (((0, 8), (24, 8)), ((0, 8), (10, 15), (14, 20), (18, 10), (24, 8)), ((0, 8), (24, 8))),
    "outdoor": (((0, 6), (8, 8), (14, 14), (18, 20), (21, 12), (24, 6)),
                ((0, 8), (9, 12), (14, 25), (18, 25), (21.5, 15), (24, 8))),
}
MAX_POINTS = 40
STAY_MIN, STAY_MAX, SPREAD_MAX = 0.5, 600, 200   # minutes, minutes, percent
PROFILES = {t: kind["profile"] for t, kind in ROOM_TYPES.items() if "profile" in kind}
PROFILE_SCALE = 6             # brings profiles to the scale of the curves
USAGE_STEPS = (0, 0.5, 1, 1.5, 2, 3)


def curve_at(points, hour, top=100):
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
    return max(0, min(top, y0 * (1 + 2 * s) * (1 - s) ** 2 + tangent(i - 1) * h * s * (1 - s) ** 2
                      + y1 * s * s * (3 - 2 * s) + tangent(i) * h * s * s * (s - 1)))


def treated_as(day_as, day):
    """Weekday a date or local time counts as: its own, or another one from the setup, e.g. Sunday for a public holiday."""
    return day_as.get(day.isoformat()[:10], day.weekday()) if day_as else day.weekday()


def day_index(rtype, moment, day_as=None):
    """Weekday whose values apply. Rooms with a profile count the night until 5 am to the day before."""
    return treated_as(day_as, moment - timedelta(hours=5) if rtype in PROFILES else moment)


def weight(rtype, days, moment, day_as=None):
    """Chance of a room to be chosen at a local time, relative to other rooms."""
    day = day_index(rtype, moment, day_as)
    if rtype in PROFILES:
        slot = 0 if 5 <= moment.hour < 10 else 1 if 10 <= moment.hour < 17 else 2 if 17 <= moment.hour < 22 else 3
        return PROFILES[rtype][slot] * days["usage"][day] / PROFILE_SCALE
    # Squared, so rarely used rooms stay adjustable.
    return (curve_at(days["curve"][day], moment.hour + moment.minute / 60) / 100) ** 2


def stay(rtype, days, moment, day_as=None):
    """Average stay and standard deviation in minutes for somebody who enters at a local time."""
    day = day_index(rtype, moment, day_as)
    if rtype in PROFILES:
        return days["mean"][day], days["sd"][day]
    mean = curve_at(days["stay"][day], moment.hour + moment.minute / 60, STAY_MAX)
    return mean, mean * days["spread"][day] / 100


def _week(curves):
    return [[list(p) for p in c] for c in [curves[0]] * 5 + [curves[min(1, len(curves) - 1)], curves[-1]]]


def _flat(value):
    return [[0, value], [24, value]]


def _spread(mean, sd):
    return min(SPREAD_MAX, round(100 * sd / mean))


def suggested_days(rtype):
    """Built-in values of a room type for each weekday."""
    kind = ROOM_TYPES[rtype]
    if rtype in PROFILES:
        return {"mean": [kind["mean"]] * 7, "sd": [kind["sd"]] * 7, "usage": [1] * 7}
    return {"curve": _week(CURVES[rtype]), "stay": _week(STAYS.get(rtype) or (_flat(kind["mean"]),)),
            "spread": [_spread(kind["mean"], kind["sd"])] * 7}


def parts(room):
    """A room can be used in several ways, e.g. an open kitchen in the living room. Each way has a type and perhaps
    values of its own ("days"); the first one is the room itself."""
    return [room, *room["also"]]


def kinds(room):
    return [p["type"] for p in parts(room)]


def stair_links(rooms):
    """Stairs lead from floor to floor without a drawn connection. Stairs with the same name belong together;
    other ones only connect floors that have no stairs of that kind between them. Same as stairLinks() in app.js."""
    stairs = [r for r in rooms if r["floor"] is not None]

    def climb(group):
        floors = sorted({r["floor"] for r in group})
        return [(a, b) for low, high in zip(floors, floors[1:]) for a in group if a["floor"] == low for b in group if b["floor"] == high]

    names = dict.fromkeys(r["name"].casefold() for r in stairs)
    same = [pair for name in names for pair in climb([r for r in stairs if r["name"].casefold() == name])]
    joined = {(a["floor"], b["floor"]) for a, b in same}
    return [(a["id"], b["id"]) for a, b in same + [(a, b) for a, b in climb(stairs) if (a["floor"], b["floor"]) not in joined]]


def connections(cfg):
    """All pairs of connected rooms, drawn or by stairs."""
    return [(link["a"], link["b"]) for link in cfg["links"]] + stair_links(cfg["rooms"])


def part_key(room, part):
    return room["id"] if part is room else f"{room['id']}/{part['type']}"


def effective_days(config, room):
    """Values that apply to a room (or part of it): its own, else those of its type, else the suggestion."""
    return room["days"] or config["types"].get(room["type"]) or suggested_days(room["type"])


SETTINGS = {  # key: (default, min, max)
    "forget_percent": (8, 0, 100),
    "forget_minutes": (30, 1, 600),
    "night_trip_percent": (25, 0, 100),
    "sun_elevation": (0, -18, 20),
    "presence_hold": (5, 0, 240),             # minutes a room still counts as occupied after its sensors went off
    "tv_percent": (75, 0, 100),               # how often somebody who stays in a room with a television lamp watches
    "tv_flicker_seconds": (4, 1, 60),         # average time until the lamp changes a little
    "notify_hours": (6, 1, 168),              # the same problem is not reported again within this time
    "min_power": (1, 0.1, 100),               # watts; a relay without a lamp may need a little itself
    "power_wait": (45, 10, 3600),             # seconds until a lamp without consumption is reported at the earliest
    "shutter_sun": (-3, -18, 20),
    "shutter_dark_minutes": (0, 0, 240),      # it has to be dark for this long before shutters are closed
    "shutter_delay": (45, 0, 240),
    "shutter_skip_percent": (10, 0, 100),
    "shutter_full_percent": (100, 0, 100),    # how often a shutter is closed completely ...
    "shutter_partial_from": (70, 10, 95),     # ... otherwise it stops somewhere in this range
    "shutter_partial_to": (90, 10, 95),
    "days_ahead": (14, 1, 60),                # length of the list of days that can count as another weekday
    "music_percent": (60, 0, 100),            # how often somebody puts on music ...
    "music_min_stay": (10, 0, 240),           # ... if they stay at least this long
    "music_volume": (20, 1, 100),
    "music_max": (12, 1, 12),                 # rooms at the same time, e.g. for streaming accounts
}
FLAGS = {
    "module_lamps": True,         # the other modules have a switch of their own in Home Assistant
    "night_lights_off": True,     # nobody leaves a light on while somebody is asleep
    "check_power": True,          # see power.py
    "check_at_start": False,      # see lampcheck.py
    "respect_hand": False,        # lamps switched on by hand are left alone
    "shutter_light": True,        # no light in rooms that are completely covered
    "shutter_drive": True,        # people move the shutters
    "shutter_darkness": False,    # the sensor for darkness also counts for the shutters
    "pause_automations": False,   # automations that switch off the lamps of the simulation
    "ghost_animation": True,      # only for the eye
    "tile_lamps": True,           # names of the lamps that are on in the floor plan
    "music_shuffle": True,
    "publish_entities": True,     # sensors in Home Assistant
}
NIGHT_USES = ("on", "may")    # while people are asleep a lamp can be on as a night light, or may at least be left on
ROLES = ("ambient", "tv")     # lamps that nobody switches: on from dusk until a set time, or while somebody watches television
CLOCKS = {"music_quiet_from": "22:00", "music_quiet_to": "07:00"}        # no music in between
CHOICES = {                                  # the first one is the default
    "color_source": ("own", "custom", "ha"),    # colours of the app: its own, a chosen one, those of the Home Assistant user
    "language": ("auto", *LANGUAGES),           # auto: that of Home Assistant
    "notify_level": ("warning", "info"),        # what is reported; info includes everything
    "night_lights_from": ("one", "all"),        # night_lights_off applies when one person is asleep, or not before all are
}
APP_COLOR = "#5b4bd6"

COLORS = ("#7c6cf0", "#e0719b", "#2fa58c", "#d98a2b", "#3f8fd6", "#a3a02f")
MAX_ROOMS, MAX_PERSONS, MAX_LINKS, MAX_KINDS, MAX_ZONES, MAX_DAYS = 100, 12, 500, 6, 12, 400
_ENTITY = re.compile(r"^(light|switch)\.[a-z0-9_]+$")
_COVER = re.compile(r"^cover\.[a-z0-9_]+$")
_SPEAKER = re.compile(r"^media_player\.[a-z0-9_]+$")
_SENSOR = re.compile(r"^sensor\.[a-z0-9_]+$")
_NOTIFY = re.compile(r"^notify\.[a-z0-9_]{1,200}$")
_VIA = re.compile(r"^(input_boolean|script)\.[a-z0-9_]+$")
_ANY_ENTITY = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]{1,200}$")
_AUTOMATION = re.compile(r"^automation\.[a-z0-9_]+$")
_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


class ConfigError(ValueError):
    pass


def _num(value, default, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or isinstance(value, float) and not math.isfinite(value):
        return default
    return max(low, min(high, value))


def _dim(value):
    """Percent of brightness between which a lamp is switched on, None: as it is."""
    if not isinstance(value, dict):
        return None
    ends = sorted(round(_num(value.get(k), usual, 1, 100)) for k, usual in (("from", 40), ("to", 70)))
    return {"from": ends[0], "to": ends[1]}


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


def _curve(raw, base, low=0, high=100):
    if not isinstance(raw, list) or not 2 <= len(raw) <= MAX_POINTS:
        return base
    points = {}
    for p in raw:
        if not isinstance(p, list) or len(p) != 2 or None in (_num(p[0], None, 0, 24), _num(p[1], None, low, high)):
            return base
        points[round(_num(p[0], 0, 0, 24) * 4) / 4] = round(_num(p[1], 0, low, high), 1)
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


def _numbers(raw, key, base, low, high):
    values = raw.get(key)
    if not isinstance(values, list) or len(values) != 7:
        return list(base)
    return [_num(v, b, low, high) for v, b in zip(values, base)]


def _curves(raw, key, base, *limits):
    values = raw.get(key)
    if not isinstance(values, list) or len(values) != 7:
        return base
    return [_curve(c, b, *limits) for c, b in zip(values, base)]


def _days(raw, rtype, base):
    if rtype in PROFILES:
        return {"mean": _numbers(raw, "mean", base["mean"], 0.2, 600), "sd": _numbers(raw, "sd", base["sd"], 0, 300),
                "usage": _numbers(raw, "usage", base["usage"], 0, 3)}
    result = {"curve": _curves(raw, "curve", base["curve"]),
              "stay": _curves(raw, "stay", base["stay"], STAY_MIN, STAY_MAX),
              "spread": _numbers(raw, "spread", base["spread"], 0, SPREAD_MAX)}
    suggestion, kind = suggested_days(rtype), ROOM_TYPES[rtype]
    if "curve" not in raw and isinstance(raw.get("usage"), list) and len(raw["usage"]) == 7:      # 0.3.0
        normal = (1,) * 5 + _OLD_WEEKEND.get(rtype, (1, 1))
        result["curve"] = [_scaled(c, _num(u, n, 0, 3) / n) for c, u, n in zip(suggestion["curve"], raw["usage"], normal)]
    if "stay" not in raw and "mean" in raw:           # before 0.6: one number per day; changed ones are kept all day
        means = _numbers(raw, "mean", [kind["mean"]] * 7, STAY_MIN, STAY_MAX)
        sds = _numbers(raw, "sd", [kind["sd"]] * 7, 0, 300)
        result["stay"] = [s if v == kind["mean"] else _flat(v) for v, s in zip(means, suggestion["stay"])]
        result["spread"] = [_spread(v, sd) for v, sd in zip(means, sds)]
    return result


def _old_days(room, rtype):
    """Room values of versions before 0.3: one stay, usage for weekdays and weekend."""
    base, kind = suggested_days(rtype), ROOM_TYPES[rtype]
    week = _num(room.get("weight"), 1, 0, 3)
    weekend = _num(room.get("weight_weekend"), week, 0, 3)
    old = {"mean": [_num(room.get("mean"), kind["mean"], 0.2, 600)] * 7, "sd": [_num(room.get("sd"), kind["sd"], 0, 300)] * 7}
    if rtype in PROFILES:
        old["usage"] = [min(USAGE_STEPS, key=lambda s: abs(s - (week if d < 5 else weekend))) for d in range(7)]
    else:
        old["curve"] = [_scaled(c, week if d < 5 else weekend) for d, c in enumerate(base["curve"])]
    days = _days(old, rtype, base)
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


def _sensors(raw):
    """Power sensors of a lamp: None (found by itself), "none", one, or a list of several."""
    if raw == "none" or _match(_SENSOR, raw):
        return raw
    chosen = list(dict.fromkeys(s for s in raw if _match(_SENSOR, s)))[:6] if isinstance(raw, list) else []
    return chosen if len(chosen) > 1 else chosen[0] if chosen else None


def _unique_id(item, seen, kind):
    if not _match(_ID, item.get("id")) or item["id"] in seen:
        raise ConfigError(f"invalid or duplicate {kind} id")
    seen.add(item["id"])
    return item["id"]


def _rule(raw, depth=0):
    """Conditions the main switch follows: a group {"type": and, or, not; "items"} with conditions and further groups."""
    raw = raw if isinstance(raw, dict) else {}
    items = []
    for item in raw["items"][:30] if isinstance(raw.get("items"), list) else ():
        if isinstance(item, dict) and "items" in item:
            if depth < 3:
                items.append(_rule(item, depth + 1))
        elif isinstance(item, dict) and _match(_ANY_ENTITY, item.get("entity")):
            op = item["op"] if item.get("op") in ("is", "not", "above", "below") else "is"
            value = str(item.get("value", "on") if isinstance(item.get("value"), (str, int, float)) else "on")[:255]
            if op in ("above", "below"):
                value = value.strip().replace(",", ".") if re.fullmatch(r"\s*-?\d{1,15}([.,]\d{1,10})?\s*", value) else "0"
            items.append({"entity": item["entity"], "op": op, "value": value, "minutes": round(_num(item.get("minutes"), 0, 0, 10080))})
    return {"type": raw["type"] if raw.get("type") in ("and", "or", "not") else "and", "items": items}


def _entities(raw, limit=20):
    return list(dict.fromkeys(e for e in raw if _match(_ANY_ENTITY, e)))[:limit] if isinstance(raw, list) else []


def _follow(raw):
    raw = raw if isinstance(raw, dict) else {}
    return {"on": raw.get("on") is True, "rule": _rule(raw.get("rule"))}


def _darkness(raw):
    """A condition that tells whether it is dark. None: the sun decides."""
    if not isinstance(raw, dict) or not _match(_ANY_ENTITY, raw.get("entity")):
        return None
    return {k: v for k, v in _rule({"items": [raw]})["items"][0].items() if k != "minutes"}


def _window(raw):
    """Hours in which lamps may be on, for each weekday. None: always."""
    if not isinstance(raw, dict):
        return None
    days = raw["days"] if isinstance(raw.get("days"), list) else range(7)
    return {"days": [d for d in range(7) if d in days], "from": _times(raw, "from", "16:30"), "to": _times(raw, "to", "23:30")}


def _earliest(raw):
    """Before this time no shutter is closed, for each weekday. None: whenever it is dark."""
    return {"from": _times(raw, "from", "16:30")} if isinstance(raw, dict) else None


def _cover_options(raw, covers):
    """What has to be closed before a shutter goes down, and how it is moved. Only of shutters that differ from the usual."""
    result, raw = {}, raw if isinstance(raw, dict) else {}
    for cover in covers:
        given = raw[cover] if isinstance(raw.get(cover), dict) else {}
        blockers = {}
        for b in given["blockers"][:10] if isinstance(given.get("blockers"), list) else ():
            if isinstance(b, dict) and _match(_ANY_ENTITY, b.get("entity")):
                limit = _num(b.get("limit"), None, 1, 99)
                blockers.setdefault(b["entity"], None if limit is None else round(limit))       # percent closed at most while it is tilted, None: stays open
        via = given.get("via")
        via = via if via == "event" or _match(_VIA, via) else "cover"
        if blockers or via != "cover":
            result[cover] = {"blockers": [{"entity": e, "limit": limit} for e, limit in blockers.items()], "via": via}
    return result


def _day_as(raw):
    """{date: weekday it counts as}. Days that are over are dropped; the night still belongs to the day before."""
    result, oldest = {}, date.today() - timedelta(days=2)
    for key, weekday in raw.items() if isinstance(raw, dict) else ():
        try:
            day = date.fromisoformat(key)
        except (TypeError, ValueError):
            continue
        if day >= oldest and type(weekday) is int and 0 <= weekday < 7 and weekday != day.weekday():
            result[day.isoformat()] = weekday
    return dict(sorted(result.items())[:MAX_DAYS])


RULES = {"darkness": _darkness, "window": _window, "shutter_from": _earliest}        # for the whole home, and different ones for zones


def in_window(window, moment, day_as=None):
    """Whether lamps may be on at a local time. Hours after midnight belong to the evening before."""
    if not window:
        return True
    clock = f"{moment.hour:02d}:{moment.minute:02d}"
    for ago in (0, 1):
        day = treated_as(day_as, moment - timedelta(days=ago))
        begin, end = window["from"][day], window["to"][day]
        late = begin >= end                # until after midnight
        if day in window["days"] and (late and clock < end if ago else clock >= begin and (late or clock < end)):
            return True
    return False


def zone_rules(cfg):
    """{zone id: rules that apply there}; without zones the only id is None."""
    return {z["id"]: {**cfg["rules"], **z["rules"]} for z in cfg["zones"]} or {None: cfg["rules"]}


def _zones(raw):
    """Parts of the home that are simulated independently, e.g. apartments. Without any, the home is one."""
    zones, ids = [], set()
    for i, z in enumerate(_items(raw, "zones", MAX_ZONES)):
        zones.append({"id": _unique_id(z, ids, "zone"), "name": _text(z.get("name"), f"Zone {i + 1}"),
                      "color": z["color"] if _match(_COLOR, z.get("color")) else COLORS[i % len(COLORS)],
                      "lamps": z.get("lamps") is not False, "shutters": z.get("shutters") is not False, "music": z.get("music") is not False,      # modules
                      "home": _entities(z.get("home")),        # pauses while one of them is at home
                      "rules": {k: clean(z["rules"][k]) for k, clean in RULES.items() if k in z["rules"]} if isinstance(z.get("rules"), dict) else {},      # missing: like the whole home
                      "follow": _follow(z.get("follow"))})
    return zones


def _chosen(raw, ids):
    return [i for i in ids if isinstance(raw, list) and i in raw]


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
    zones = _zones(raw)
    zone_ids = [z["id"] for z in zones]
    rooms, room_ids, used, covered, speaking = [], set(), set(), set(), set()
    for r in _items(raw, "rooms", MAX_ROOMS):
        rid = _unique_id(r, room_ids, "room")
        rtype = r.get("type") if isinstance(r.get("type"), str) and r["type"] in ROOM_TYPES else "other"
        door = rtype == "door"
        lamps = []
        for lamp in _items(r, "lamps", 100):
            eid = lamp.get("entity_id")
            if _match(_ENTITY, eid) and eid not in used and not door:  # a lamp belongs to one room only
                used.add(eid)
                role = lamp["role"] if lamp.get("role") in ROLES else None
                night = lamp["night"] if lamp.get("night") in NIGHT_USES and not role else None
                # 0 is for night lights that have no other use.
                lamps.append({"entity_id": eid, "chance": round(_num(lamp.get("chance"), 80, 0 if night == "on" or role == "tv" else 1, 100)), "night": night,
                              "role": role, "until": lamp["until"] if _match(_TIME, lamp.get("until")) else "23:00", "flicker": lamp.get("flicker") is not False,
                              "enabled": lamp["enabled"] if _match(_ANY_ENTITY, lamp.get("enabled")) or lamp.get("enabled") == "off" else None,        # takes part while this entity is on; None: always
                              "power": _sensors(lamp.get("power")), "dim": _dim(lamp.get("dim")) if eid.startswith("light.") else None})
        covers = []
        for eid in r["covers"][:50] if isinstance(r.get("covers"), list) and not door else ():
            if _match(_COVER, eid) and eid not in covered:
                covered.add(eid)
                covers.append(eid)
        speaker = r.get("speaker") if _match(_SPEAKER, r.get("speaker")) and r["speaker"] not in speaking and not door else None
        speaking.add(speaker)
        music = []
        for source in r["music"][:50] if isinstance(r.get("music"), list) and not door else ():
            if isinstance(source, dict) and all(isinstance(source.get(k), str) and 0 < len(source[k]) <= 2000 for k in ("type", "id")):
                entry = {"name": _text(source.get("name"), source["id"][:60], 120), "type": source["type"], "id": source["id"]}
                if entry not in music:
                    music.append(entry)
        if door:
            days = None
        elif isinstance(r.get("days"), dict):
            days = _days(r["days"], rtype, types.get(rtype) or suggested_days(rtype))
        elif "days" in r:
            days = None
        else:
            days = _old_days(r, rtype)
        also = []
        for extra in r["also"] if isinstance(r.get("also"), list) and not door else ():
            kind = extra.get("type") if isinstance(extra, dict) else None
            if isinstance(kind, str) and kind in ROOM_TYPES and kind != "door" and kind not in (rtype, *(a["type"] for a in also)) and len(also) < MAX_KINDS - 1:
                own = extra.get("days")
                also.append({"type": kind, "days": _days(own, kind, types.get(kind) or suggested_days(kind)) if isinstance(own, dict) else None})
        rooms.append({
            "id": rid, "name": _text(r.get("name"), "Room"), "type": rtype,
            "x": round(_num(r.get("x"), 0, -20000, 20000)), "y": round(_num(r.get("y"), 0, -20000, 20000)),
            "w": round(_num(r.get("w"), 180, 60 if door else 100, 2000)), "h": round(_num(r.get("h"), 120, 60 if door else 80, 2000)),
            "zones": _chosen(r.get("zones"), zone_ids) or zone_ids[:1],        # several: shared, e.g. a stairwell
            "days": days,          # None: values of the room type
            "also": also,          # further types of the room
            "floor": round(_num(r.get("floor"), 0, -9, 99)) if "stairs" in (rtype, *(a["type"] for a in also)) else None,  # stairs only
            "windowless": r.get("windowless") is True,
            "forget": None if door or _num(r.get("forget"), None, 0, 100) is None else round(_num(r["forget"], 0, 0, 100)),  # None: general value
            "presence": _entities(r.get("presence")),         # while one of them is on, real people are here
            "area_id": r["area_id"] if isinstance(r.get("area_id"), str) else None,
            "lamps": lamps,
            "covers": covers,
            "blackout": r.get("blackout") is not False,     # closed shutters leave no gap
            "speaker": speaker, "music": music,
            "volume": None if _num(r.get("volume"), None, 1, 100) is None else round(_num(r["volume"], 0, 1, 100)),        # None: general value
        })
    links, pairs, floors = [], set(), {r["id"]: r["floor"] for r in rooms}
    for link in _items(raw, "links", MAX_LINKS):
        a, b = link.get("a"), link.get("b")
        if not (isinstance(a, str) and isinstance(b, str)) or a == b or not {a, b} <= room_ids:
            continue
        if None not in (floors[a], floors[b]) and floors[a] != floors[b]:
            continue        # stairs of different floors are connected anyway
        if frozenset((a, b)) not in pairs:
            pairs.add(frozenset((a, b)))
            links.append({"a": a, "b": b})
    persons, person_ids = [], set()
    for i, p in enumerate(_items(raw, "persons", MAX_PERSONS)):
        days = p["out_days"] if isinstance(p.get("out_days"), list) else [0, 1, 2, 3, 4]
        zone = p.get("zone")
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
            "out_percent": [round(v) for v in _numbers(p, "out_percent", [100] * 7, 0, 100)],     # really out on that day
            "out_from": _times(p, "out_from", "08:00"),
            "out_to": _times(p, "out_to", "17:00"),
            "errand_percent": round(_num(p.get("errand_percent"), 0, 0, 100)),
            "jitter": round(_num(p.get("jitter"), 30, 0, 120)),
            "bedroom": p["bedroom"] if isinstance(p.get("bedroom"), str) and p["bedroom"] in room_ids else None,
            "zone": zone if zone in zone_ids else zone_ids[0] if zones else None,
            "visits": [z for z in _chosen(p.get("visits"), zone_ids) if z != (zone if zone in zone_ids else zone_ids[0])],      # other zones this person may enter ...
            "visit_percent": round(_num(p.get("visit_percent"), 15, 0, 100)),                                   # ... and how often
        })
    given = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}
    if "shutter_partial_percent" in given and "shutter_full_percent" not in given:       # 0.9.0 counted the other way round
        given = {**given, "shutter_full_percent": 100 - _num(given["shutter_partial_percent"], 0, 0, 100)}
    settings = {k: _num(given.get(k), *v) for k, v in SETTINGS.items()}
    settings.update({k: given[k] if isinstance(given.get(k), bool) else v for k, v in FLAGS.items()})
    settings.update({k: given[k] if _match(_TIME, given.get(k)) else v for k, v in CLOCKS.items()})
    settings.update({k: given[k] if given.get(k) in v else v[0] for k, v in CHOICES.items()})
    settings["lamp_label"] = _text(given.get("lamp_label"), "", 100)       # only lamps with this label of Home Assistant take part; empty: all
    notify = given.get("notify")               # where problems are reported: in Home Assistant, not at all, or by a service or entity
    settings["notify"] = notify if notify == "off" or _match(_NOTIFY, notify) else "persistent"
    settings["color"] = given["color"] if _match(_COLOR, given.get("color")) else APP_COLOR
    rules = raw["rules"] if isinstance(raw.get("rules"), dict) else {}
    given = raw.get("automations") if isinstance(raw.get("automations"), dict) else {}
    automations = {a: mode for a, mode in list(given.items())[:500] if _match(_AUTOMATION, a) and mode in ("never", "always")}
    return {"types": types, "zones": zones, "rooms": rooms, "links": links, "persons": persons, "settings": settings, "automations": automations,
            "cover_options": _cover_options(raw.get("cover_options"), sorted(covered)), "follow": _follow(raw.get("follow")), "home": _entities(raw.get("home")), "day_as": _day_as(raw.get("day_as")),
            "rules": {k: clean(rules.get(k)) for k, clean in RULES.items()}}
