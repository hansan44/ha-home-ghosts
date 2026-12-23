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


class FakeHA:
    def __init__(self):
        self.states = {e: {"entity_id": e, "state": "off", "attributes": {"friendly_name": n}} for e, (n, _) in LAMPS.items()}
        self.helpers, self.clients, self.calls = [], {}, []
        self.ignore = {}          # entity -> number of commands that get lost
        self.helper_ready = True
        self.history = {}         # entity -> [[time, state], ...]

    async def set(self, entity, state):
        if state is None:
            self.states.pop(entity, None)
        else:
            self.states[entity] = {"entity_id": entity, "attributes": {}, **self.states.get(entity, {}), "state": state}
        for ws, number in list(self.clients.items()):
            await ws.send_json({"id": number, "type": "event", "event": {"event_type": "state_changed",
                                "data": {"entity_id": entity, "new_state": self.states.get(entity)}}})

    async def handle(self, ws, m):
        kind = m["type"]
        if kind == "subscribe_events":
            self.clients[ws] = m["id"]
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
            item = {"id": "home_ghosts", "name": m["name"], "entity_id": "input_boolean.home_ghosts"}
            self.helpers.append(item)
            await self.set(item["entity_id"], "off")
            return item
        elif kind == "input_boolean/update":
            self.helpers[0]["name"] = m["name"]
        elif kind == "call_service":
            entity, on = m["target"]["entity_id"], m["service"] == "turn_on"
            self.calls.append((entity, on))
            if self.ignore.get(entity, 0) > 0:
                self.ignore[entity] -= 1
            else:
                await self.set(entity, "on" if on else "off")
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
        self.clients.pop(ws, None)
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
