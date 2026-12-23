"""A tiny fake Home Assistant for development: python tests/fake_ha.py [port]"""
import asyncio
import json
import sys
from datetime import datetime

from aiohttp import WSMsgType, web

AREAS = {"wohnzimmer": "Wohnzimmer", "kueche": "Küche", "arbeitszimmer": "Arbeitszimmer", "schlafzimmer": "Schlafzimmer", "flur": "Flur", "bad": "Bad", "leer": "Leerer Bereich"}
LAMPS = {"light.stehlampe": ("Stehlampe", "wohnzimmer"), "light.vitrine": ("Vitrine", "wohnzimmer"), "light.kallax": ("Kallax", "wohnzimmer"),
         "light.kueche": ("Küchenlicht", "kueche"), "light.schreibtisch": ("Schreibtisch", "arbeitszimmer"), "light.nachttisch_1": ("Nachttisch links", "schlafzimmer"),
         "light.nachttisch_2": ("Nachttisch rechts", "schlafzimmer"), "light.flur": ("Flur vorne", "flur"), "light.bad": ("Bad Spiegel", "bad"),
         "switch.deckenlicht_schlafzimmer": ("Deckenlicht Schlafzimmer", "schlafzimmer"), "switch.waschmaschine": ("Waschmaschine", None)}

COVERS = (("wohnzimmer", "Rollladen Wohnzimmer", "shutter"), ("terrasse", "Rollladen Terrasse", "shutter"), ("kueche", "Rollladen Küche", None), ("schlafzimmer", "Rollladen Schlafzimmer", "shutter"),
          ("arbeitszimmer", "Vorhang Arbeitszimmer", "curtain"), ("garage", "Garagentor", "garage"))


class FakeHA:
    def __init__(self):
        self.states = {e: {"entity_id": e, "state": "off", "attributes": {"friendly_name": n}} for e, (n, _) in LAMPS.items()}
        self.states.update({f"cover.{e}": {"entity_id": f"cover.{e}", "state": "open", "attributes": {"friendly_name": n, "device_class": k, "supported_features": 15 if k else 11, "current_position": 100}} for e, n, k in COVERS})
        self.helpers, self.clients, self.calls = [], {}, []
        self.ignore = {}          # entity -> number of commands that get lost
        self.helper_ready = True
        self.related = {}         # entity -> automations
        self.configs = {}         # automation or script -> what is stored for it
        self.history = {}         # entity -> [[time, state], ...]

    async def trigger(self, automation, source, context):
        """An automation starts."""
        for (ws, kind), number in list(self.clients.items()):
            if kind == "automation_triggered":
                await ws.send_json({"id": number, "type": "event", "event": {"event_type": kind, "context": {"id": context},
                                    "data": {"entity_id": automation, "name": automation, "source": source}}})

    async def set(self, entity, state, context=None):
        if state is None:
            self.states.pop(entity, None)
        else:
            self.states[entity] = {"entity_id": entity, "attributes": {}, **self.states.get(entity, {}), "state": state, "context": {"id": context, "parent_id": None, "user_id": None}}
        for (ws, kind), number in list(self.clients.items()):
            if kind != "state_changed":
                continue
            await ws.send_json({"id": number, "type": "event", "event": {"event_type": "state_changed",
                                "data": {"entity_id": entity, "new_state": self.states.get(entity)}}})

    async def handle(self, ws, m):
        kind = m["type"]
        if kind == "subscribe_events":
            self.clients[ws, m["event_type"]] = m["id"]
        elif kind == "get_states":
            return list(self.states.values())
        elif kind == "get_config":
            return {"time_zone": "Europe/Berlin", "latitude": 51.5, "longitude": 10.0, "language": "de"}
        elif kind == "config/area_registry/list":
            return [{"area_id": k, "name": v} for k, v in AREAS.items()]
        elif kind == "config/device_registry/list":
            return []
        elif kind == "config/entity_registry/list":
            return [{"entity_id": e, "area_id": a, "device_id": None, "platform": "x", "unique_id": e} for e, (_, a) in LAMPS.items()] + [
                {"entity_id": h["entity_id"], "platform": "input_boolean", "unique_id": h["id"]} for h in self.helpers]
        elif kind.startswith("input_boolean/") and not self.helper_ready:
            raise KeyError(kind)
        elif kind == "history/history_during_period":
            start, end = (datetime.fromisoformat(m[k]).timestamp() for k in ("start_time", "end_time"))
            result = {}
            for e in m["entity_ids"]:
                rows = self.history.get(e, [])
                before = [r for r in rows if r[0] <= start][-1:] if m["include_start_time_state"] else []
                rows = [{"s": s, "lu": max(t, start)} for t, s in before + [r for r in rows if start < r[0] < end]]
                if rows:
                    result[e] = rows
            return result
        elif kind == "input_boolean/list":
            return self.helpers
        elif kind == "input_boolean/create":
            slug = m["name"].lower().replace(" ", "_")
            item = {"id": slug, "name": m["name"], "entity_id": f"input_boolean.{slug}"}
            self.helpers.append(item)
            await self.set(item["entity_id"], "off")
            return item
        elif kind == "input_boolean/update":
            next(h for h in self.helpers if h["id"] == m["input_boolean_id"])["name"] = m["name"]
        elif kind in ("automation/config", "script/config"):
            return {"config": self.configs[m["entity_id"]]}
        elif kind == "search/related":
            return {"automation": self.related[m["item_id"]]} if m["item_id"] in self.related else {}
        elif kind == "call_service":
            entity, on = m["target"]["entity_id"], m["service"] in ("turn_on", "open_cover")
            if m["service"] == "set_cover_position":
                self.calls.append((entity, m["service_data"]["position"]))
                self.states[entity]["attributes"]["current_position"] = m["service_data"]["position"]
                await self.set(entity, "open")
                return None
            if entity.startswith("cover."):
                self.states[entity]["attributes"]["current_position"] = 100 if on else 0
            self.calls.append((entity, on))
            if self.ignore.get(entity, 0) > 0:
                self.ignore[entity] -= 1
            else:
                await self.set(entity, ("open" if on else "closed") if entity.startswith("cover.") else "on" if on else "off")
        else:
            raise KeyError(kind)

    async def websocket(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        await ws.receive_json()
        await ws.send_json({"type": "auth_ok"})
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            m = json.loads(msg.data)
            try:
                result = {"success": True, "result": await self.handle(ws, m)}
            except KeyError:
                result = {"success": False, "error": {"code": "unknown_command", "message": "Unknown command."}}
            await ws.send_json({"id": m["id"], "type": "result", **result})
        self.clients = {k: v for k, v in self.clients.items() if k[0] is not ws}
        return ws

    async def start(self, port):
        app = web.Application()
        app.router.add_get("/api/websocket", self.websocket)
        runner = web.AppRunner(app, shutdown_timeout=0.1)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", port).start()
        return runner


async def main():
    await FakeHA().start(int(sys.argv[1]) if len(sys.argv) > 1 else 8123)
    await asyncio.Event().wait()

if __name__ == "__main__":
    asyncio.run(main())
