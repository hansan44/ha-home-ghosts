"""Which area an entity belongs to. Standard library only."""
from __future__ import annotations

import re


def _words(text):
    return " " + " ".join(re.findall(r"[^\W_]+", str(text or "").casefold())) + " "


def finder(states, entities, devices, areas):
    """Returns entity_id -> area_id. Many homes have not assigned everything, so there are fallbacks: the common area of
    the members of a group, then an area whose name is part of the name of the entity."""
    known = {a["area_id"] for a in areas}
    names = []
    for a in areas:
        for name in (a.get("name"), *(a.get("aliases") or ())):
            if len(_words(name)) > 4:          # at least three letters
                names.append((_words(name), a["area_id"]))
    names.sort(key=lambda n: -len(n[0]))       # "Bathroom upstairs" before "Bathroom"

    def assigned(entity, seen=()):
        entry = entities.get(entity) or {}
        area = entry.get("area_id") or (devices.get(entry.get("device_id")) or {}).get("area_id")
        if area in known:
            return area
        members = ((states.get(entity) or {}).get("attributes") or {}).get("entity_id")
        if isinstance(members, (list, tuple)) and entity not in seen and len(seen) < 5:
            found = {assigned(m, (*seen, entity)) for m in members if isinstance(m, str)}
            if len(found) == 1:
                return found.pop()
        return None

    def area_of(entity):
        if area := assigned(entity):
            return area
        if entity.startswith("switch."):       # many are settings of a device, not lamps
            return None
        name = _words(((states.get(entity) or {}).get("attributes") or {}).get("friendly_name"))
        return next((area for words, area in names if words in name), None)

    return area_of
