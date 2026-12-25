"""A tiny fake Home Assistant for development: python tests/fake_ha.py [port]"""
import asyncio
import json
import re
import sys
import unicodedata
from datetime import datetime

from aiohttp import WSMsgType, web

AREAS = {"wohnzimmer": "Wohnzimmer", "kueche": "Küche", "arbeitszimmer": "Arbeitszimmer", "schlafzimmer": "Schlafzimmer", "flur": "Flur", "bad": "Bad", "treppe": "Treppe", "leer": "Leerer Bereich"}
LAMPS = {"light.stehlampe": ("Stehlampe", "wohnzimmer"), "light.vitrine": ("Vitrine", "wohnzimmer"), "light.kallax": ("Kallax", "wohnzimmer"),
         "light.kueche": ("Küchenlicht", "kueche"), "light.schreibtisch": ("Schreibtisch", "arbeitszimmer"), "light.nachttisch_1": ("Nachttisch links", "schlafzimmer"),
         "light.nachttisch_2": ("Nachttisch rechts", "schlafzimmer"), "light.flur": ("Flur vorne", "flur"), "light.bad": ("Bad Spiegel", "bad"),
         "switch.deckenlicht_schlafzimmer": ("Deckenlicht Schlafzimmer", "schlafzimmer"), "switch.waschmaschine": ("Waschmaschine", None)}

COVERS = (("wohnzimmer", "Rollladen Wohnzimmer", "shutter"), ("terrasse", "Rollladen Terrasse", "shutter"), ("kueche", "Rollladen Küche", None), ("schlafzimmer", "Rollladen Schlafzimmer", "shutter"),
          ("arbeitszimmer", "Vorhang Arbeitszimmer", "curtain"), ("garage", "Garagentor", "garage"))


SPEAKERS = (("wohnzimmer", "Lautsprecher Wohnzimmer", "wohnzimmer", 4 | 512 | 4096 | 32768 | 131072 | 4194304 | 1), ("kueche", "Radio Küche", "kueche", 1 | 4 | 128 | 256 | 512 | 2048))
MEDIA = {"": [("Playlists", "lib", "playlists", 0, 1), ("Radio", "lib", "radio", 0, 1), ("Text-to-speech", "app", "media-source://tts", 0, 1)],
         "playlists": [("Abendessen", "music", "pl/1", 1, 1), ("Jazz", "music", "pl/2", 1, 1)], "radio": [("NDR 2", "music", "radio/1", 1, 0)],
         "pl/2": [("So What", "music", "track/1", 1, 0), ("Blue in Green", "music", "track/2", 1, 0)]}
PICTURES = {"pl/1": ("playlist", "https://example.org/dinner.png"), "pl/2": ("playlist", "/api/brands/integration/jazz/logo.png"), "radio/1": ("music", "file:///etc/passwd"), "track/1": ("track", "/api/media_player_proxy/x?token=1"),
            "track/2": ("track", None)}


class FakeHA:
    def __init__(self):
        self.states = {e: {"entity_id": e, "state": "off", "attributes": {"friendly_name": n}} for e, (n, _) in LAMPS.items()}
        self.states.update({f"cover.{e}": {"entity_id": f"cover.{e}", "state": "open", "attributes": {"friendly_name": n, "device_class": k, "supported_features": 15 if k else 11, "current_position": 100}} for e, n, k in COVERS})
        self.states.update({f"media_player.{e}": {"entity_id": f"media_player.{e}", "state": "off" if e == "kueche" else "idle", "attributes": {
            "friendly_name": n, "supported_features": f, "volume_level": .5, **({"shuffle": False} if f & 32768 else {"source_list": ["Tuner", "AUX"]})}} for e, n, _, f in SPEAKERS})
        self.slow = 0             # seconds until a speaker is heard
        self.stopped = "idle"     # what speakers report after media_stop; some say paused
        self.messages = []        # (domain, service, what)
        self.fired = []           # events the app has fired
        self.dimmed = []          # (lamp, brightness and colour)
        self.told = []            # (script, variables)
        self.played = []          # everything speakers were told
        self.helpers, self.clients, self.calls = [], {}, []
        self.ignore = {}          # entity -> number of commands that get lost
        self.bouncing = set()     # lamps that report off right after they were switched on, although they shine
        self.shining = set()      # those of them that really are on
        self.bounces = []         # their tasks
        self.deaf = 0             # number of commands to go off they do not hear; they become unavailable instead
        self.helper_ready = True
        self.related = {}         # entity -> automations
        self.configs = {}         # automation or script -> what is stored for it
        self.labels = {}          # entity -> labels
        self.history = {}         # entity -> [[time, state], ...]

    async def event(self, kind, /, **data):
        for (ws, wanted), number in list(self.clients.items()):
            if wanted == kind:
                await ws.send_json({"id": number, "type": "event", "event": {"event_type": kind, "data": data}})

    async def trigger(self, automation, source, context):
        """An automation starts."""
        for (ws, kind), number in list(self.clients.items()):
            if kind == "automation_triggered":
                await ws.send_json({"id": number, "type": "event", "event": {"event_type": kind, "context": {"id": context},
                                    "data": {"entity_id": automation, "name": automation, "source": source}}})

    async def set(self, entity, state, context=None, user=None):
        if state is None:
            self.states.pop(entity, None)
        else:
            self.states[entity] = {"entity_id": entity, "attributes": {}, **self.states.get(entity, {}), "state": state, "context": {"id": context, "parent_id": None, "user_id": user}}
        for (ws, kind), number in list(self.clients.items()):
            if kind != "state_changed":
                continue
            await ws.send_json({"id": number, "type": "event", "event": {"event_type": "state_changed",
                                "data": {"entity_id": entity, "new_state": self.states.get(entity)}}})

    async def _bounce(self, entity, state="off"):
        await asyncio.sleep(0.3)
        await self.set(entity, state, "call", "app")

    async def handle(self, ws, m):
        kind = m["type"]
        if kind == "subscribe_events":
            self.clients[ws, m["event_type"]] = m["id"]
        elif kind == "get_states":
            return list(self.states.values())
        elif kind == "get_config":
            return {"time_zone": "Europe/Berlin", "latitude": 51.5, "longitude": 10.0, "language": "de"}
        elif kind == "config/area_registry/list":
            return [{"area_id": k, "name": v, "floor_id": "og" if k in ("schlafzimmer", "bad") else "eg"} for k, v in AREAS.items()]
        elif kind == "config/floor_registry/list":
            return [{"floor_id": "eg", "name": "EG", "level": 0}, {"floor_id": "og", "name": "OG", "level": 1}]
        elif kind == "config/label_registry/list":
            return [{"label_id": "vacation", "name": "Urlaub"}]
        elif kind == "config/device_registry/list":
            return []
        elif kind == "config/entity_registry/list":
            return [{"entity_id": e, "area_id": a, "device_id": None, "platform": "x", "unique_id": e, "labels": self.labels.get(e, [])} for e, (_, a) in LAMPS.items()] + [
                {"entity_id": f"media_player.{e}", "area_id": a, "platform": "fake", "unique_id": e} for e, _, a, _ in SPEAKERS] + [
                {"entity_id": h["entity_id"], "platform": "input_boolean", "unique_id": h["id"]} for h in self.helpers]
        elif kind.startswith("input_boolean/") and not self.helper_ready:
            raise KeyError(kind)
        elif kind == "history/history_during_period":
            start, end = (datetime.fromisoformat(m[k]).timestamp() for k in ("start_time", "end_time"))
            result = {}
            for e in m["entity_ids"]:
                rows = self.history.get(e, [])
                before = [r for r in rows if r[0] <= start][-1:] if m["include_start_time_state"] else []
                rows = [{"s": s, "lu": max(t, start), **({} if m["no_attributes"] else {"a": {"brightness": more[0] if more else None}})} for t, s, *more in before + [r for r in rows if start < r[0] < end]]
                if rows:
                    result[e] = rows
            return result
        elif kind == "input_boolean/list":
            return self.helpers
        elif kind == "input_boolean/create":
            # Like the real one: "Küche" becomes "kuche", and the second one "kuche_2".
            slug = first = re.sub(r"[^a-z0-9]+", "_", "".join(c for c in unicodedata.normalize("NFKD", m["name"].lower().replace("ß", "ss")) if not unicodedata.combining(c))).strip("_")
            while any(h["id"] == slug for h in self.helpers):
                slug = f"{first}_{int(slug[len(first) + 1:] or 1) + 1}"
            item = {"id": slug, "name": m["name"], "entity_id": f"input_boolean.{slug}"}
            self.helpers.append(item)
            await self.set(item["entity_id"], "off")
            return item
        elif kind == "input_boolean/update":
            next(h for h in self.helpers if h["id"] == m["input_boolean_id"])["name"] = m["name"]
        elif kind == "input_boolean/delete":
            helper = next(h for h in self.helpers if h["id"] == m["input_boolean_id"])
            self.helpers.remove(helper)
            await self.set(helper["entity_id"], None)
        elif kind in ("automation/config", "script/config"):
            return {"config": self.configs[m["entity_id"]]}
        elif kind == "search/related":
            return {"automation": self.related[m["item_id"]]} if m["item_id"] in self.related else {}
        elif kind == "auth/current_user":
            return {"id": "app"}
        elif kind == "media_player/browse_media":
            if not self.states[m["entity_id"]]["attributes"]["supported_features"] & 131072:
                raise KeyError(kind)
            return {"title": "Musik", "children": [{"title": n, "media_content_type": t, "media_content_id": i, "can_play": bool(p), "can_expand": bool(x), "media_class": PICTURES.get(i, ("directory",))[0], "thumbnail": PICTURES.get(i, (0, None))[1]} for n, t, i, p, x in MEDIA[m.get("media_content_id", "")]]}
        elif kind == "media_player/search_media":
            return {"result": [{"title": n, "media_content_type": t, "media_content_id": i, "can_play": bool(p), "can_expand": bool(x), "media_class": PICTURES.get(i, ("directory",))[0]}
                               for some in MEDIA.values() for n, t, i, p, x in some if p and m["search_query"].lower() in n.lower()]}
        elif kind == "auth/sign_path":
            return {"path": m["path"] + "?authSig=x"}
        elif kind == "call_service" and m["domain"] == "media_player":
            entity, service, data = m["target"]["entity_id"], m["service"], m.get("service_data", {})
            self.played.append((entity.split(".")[1], service, *data.values()))
            attributes = self.states[entity]["attributes"]
            if service == "volume_set":
                attributes["volume_level"] = data["volume_level"]
                await self.set(entity, self.states[entity]["state"])
            elif service == "shuffle_set":
                attributes["shuffle"] = data["shuffle"]
                await self.set(entity, self.states[entity]["state"])
            else:
                state = {"play_media": "playing", "select_source": "on", "turn_on": "on" if self.slow == 0 else "idle", "turn_off": "off", "media_stop": self.stopped, "media_pause": "paused"}[service]
                if service == "turn_on":
                    state = "idle"
                if state == "playing" and self.slow:
                    asyncio.get_running_loop().call_later(self.slow, lambda: asyncio.ensure_future(self.set(entity, state)))
                    return None
                await self.set(entity, state)
        elif kind == "get_services":
            return {"notify": {"send_message": {}, "persistent_notification": {}, "mobile_app_phone": {"name": "Phone"}}, "light": {"turn_on": {}}}
        elif kind == "call_service" and m["domain"] in ("notify", "persistent_notification"):
            self.messages.append((m["domain"], m["service"], {**m.get("target", {}), **m["service_data"]}))
        elif kind == "fire_event":
            self.fired.append((m["event_type"], m["event_data"]))
            await self.event(m["event_type"], **m["event_data"])
        elif kind == "call_service" and m["domain"] == "script":
            self.told.append((m["target"]["entity_id"], m["service_data"]["variables"]))
        elif kind == "call_service" and m["domain"] == "light":
            data = m["service_data"]
            self.dimmed.append((m["target"]["entity_id"], data))
            self.states[m["target"]["entity_id"]]["attributes"]["brightness"] = data.get("brightness", round(data.get("brightness_pct", 100) * 2.55))
            await self.set(m["target"]["entity_id"], "on")
        elif kind == "call_service" and m["service"] == "stop_cover":
            self.calls.append((m["target"]["entity_id"], "stop"))
            await self.set(m["target"]["entity_id"], "open")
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
            elif entity in self.bouncing:
                if not on and self.deaf:
                    self.deaf -= 1
                    self.bounces.append(asyncio.create_task(self._bounce(entity, "unavailable")))
                    return None
                fresh = on and entity not in self.shining
                (self.shining.add if on else self.shining.discard)(entity)
                await self.set(entity, "on" if on else "off", "call", "app")
                if fresh:
                    self.bounces.append(asyncio.create_task(self._bounce(entity)))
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

    async def rest(self, request):
        """States that are set from outside, like the sensors of the app."""
        entity = request.match_info["entity"]
        if request.headers.get("Authorization") != "Bearer x":
            return web.Response(status=401)
        if request.method == "DELETE":
            return web.Response(status=200 if self.states.pop(entity, None) else 404)
        body = await request.json()
        self.states[entity] = {"entity_id": entity, **body}
        return web.json_response(self.states[entity], status=201)

    async def start(self, port):
        self.clients = {}         # nobody is connected any more if it has been stopped before
        app = web.Application()
        app.router.add_route("*", "/api/states/{entity}", self.rest)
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
