"""The part of the setup that takes part at the moment. Pure functions; the simulation only ever sees the result."""
from __future__ import annotations


def _without(room, out):
    lamps = [l for l in room["lamps"] if l["entity_id"] not in out]
    if len(lamps) == len(room["lamps"]):
        return room
    return {**room, "lamps": lamps, **({} if lamps else {"unused": True})}        # nobody goes where no lamp would show it


def scoped(config, zones=None, out=frozenset()):
    """The setup without the zones that are off, and without lamps that are not in use at the moment (out).
    zones: ids of those that are on, None: all.

    A shared room takes part if one of its zones does. What is in it is used if one of these zones uses that module."""
    if out:
        config = {**config, "rooms": [_without(r, out) for r in config["rooms"]]}
    if not config["zones"]:
        return config
    on = {z["id"]: z for z in config["zones"] if zones is None or z["id"] in zones}
    rooms = []
    for room in config["rooms"]:
        mine = [on[z] for z in room["zones"] if z in on]
        if not mine:
            continue
        room = {**room, "zones": [z["id"] for z in mine]}
        if not any(z["lamps"] for z in mine):
            room["lamps"] = []
        if not any(z["shutters"] for z in mine):
            room["covers"] = []
        if not any(z["music"] for z in mine):
            room["speaker"] = None
        rooms.append(room)
    ids = {r["id"] for r in rooms}
    persons = [{**p, "visits": [z for z in p["visits"] if z in on]} for p in config["persons"] if p["zone"] in on]
    return {**config, "zones": list(on.values()), "rooms": rooms, "persons": persons,
            "links": [link for link in config["links"] if link["a"] in ids and link["b"] in ids]}
