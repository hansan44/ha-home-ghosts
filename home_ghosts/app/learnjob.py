"""Fetches the lamp history from Home Assistant and has learn.py analyse it in a process of its own."""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

from aiohttp import web

from ha import CommandError
from flicker import dimmable
from learn import GHOST_REST, PARTS, PERSON_PARTS, dim_range, merge, values_of
from model import part_key, parts as uses_of
from scope import scoped

LOG = logging.getLogger("learn")
MAX_DAYS = 183
PROBES = (1, 3, 5, 7, 9, 10, 11, 14, 21, 30, 45, 60, 90, 120, MAX_DAYS)
ALL_PARTS = {*PARTS, *PERSON_PARTS, "lamps", "forget", "dim"}
BACKUP = "before-learning.json"
FAILURES = (CommandError, ConnectionError, asyncio.TimeoutError)


def both_on(first, second):
    """History of "both are on" from the histories of two switches."""
    states, result = [None, None], []
    for at, which, state in sorted([(t, 0, s) for t, s in first] + [(t, 1, s) for t, s in second]):
        states[which] = state
        now = "on" if states == ["on", "on"] else "off"
        if not result or result[-1][1] != now:
            result.append([at, now])
    return result


def only_here(config, zone, proposal):
    """A proposal from the lamps of one zone must not change the others: values of a type they use as well become those of the rooms."""
    others = {u["type"] for r in config["rooms"] if zone not in r["zones"] for u in uses_of(r) if u["days"] is None}
    for kind in others & set(proposal["types"]):
        days = proposal["types"].pop(kind)
        for r in config["rooms"]:
            for u in uses_of(r) if zone in r["zones"] else ():
                if u["type"] == kind and u["days"] is None:
                    proposal["rooms"][part_key(r, u)] = days
    proposal["settings"] = {}


class LearnJob:
    def __init__(self, app):
        self.app = app
        self.state, self.progress, self.error, self.result = "idle", 0, None, None
        self.task = None

    def status(self):
        return {"state": self.state, "progress": self.progress, "error": self.error}

    def _lamps(self):
        return [l["entity_id"] for r in self.app.config["rooms"] for l in r["lamps"]]

    async def _history(self, start, end, entities, first=True):
        """Rows of [time, state] per entity."""
        found = await self.app.ha.call(
            "history/history_during_period", timeout=120, start_time=start.isoformat(), end_time=end.isoformat(), entity_ids=entities,
            include_start_time_state=first, significant_changes_only=False, minimal_response=True, no_attributes=True)
        return {e: [[r.get("lc", r.get("lu")), r.get("s")] for r in rows] for e, rows in found.items()}

    async def _brightness(self, start, end, lamps, first):
        """Rows of [time, state, brightness] per lamp. Takes the attributes, so only for lamps that can be dimmed."""
        found = await self.app.ha.call(
            "history/history_during_period", timeout=120, start_time=start.isoformat(), end_time=end.isoformat(), entity_ids=lamps,
            include_start_time_state=first, significant_changes_only=False, minimal_response=False, no_attributes=False)
        return {e: [[r.get("lu", r.get("lc")), r.get("s"), (r.get("a") or {}).get("brightness")] for r in rows] for e, rows in found.items()}

    def _dims(self, brightness, ghosts, stop):
        """Proposed ranges. What the simulation and tests have done does not count, nor the time right after it."""
        rows, app = [*ghosts, [stop, "off"]], self.app
        skip = [(a, b + GHOST_REST * 60) for (a, state), (b, _) in zip(rows, rows[1:]) if state == "on"]
        skip += [(a, (b or stop) + 60) for a, b in app.state.get("tests", [])]
        joined = []                   # nothing is taken off twice
        for a, b in sorted(skip):
            if joined and a <= joined[-1][1]:
                joined[-1][1] = max(b, joined[-1][1])
            else:
                joined.append([a, b])
        ranges = {lamp: dim_range([*rows, [stop, "off", None]], joined) for lamp, rows in brightness.items()}
        return {lamp: limits for lamp, limits in ranges.items() if limits is not False}

    async def _oldest(self):
        """First day with recorded lamps."""
        lamps = self._lamps()
        if not lamps:
            return None
        now, known = datetime.now(self.app.tz), 0
        for back in PROBES:
            start = now - timedelta(days=back)
            if not await self._history(start, start + timedelta(minutes=1), lamps):
                break
            known = back
        limit = next((p for p in PROBES if p > known), known)
        while limit - known > 1:
            middle = (known + limit) // 2
            start = now - timedelta(days=middle)
            if await self._history(start, start + timedelta(minutes=1), lamps):
                known = middle
            else:
                limit = middle
        return (now - timedelta(days=known)).date() if known else None

    async def _analyse(self, start, end, people, per_day, zone):
        app, config = self.app, self.app.config
        if zone:                  # looks at this zone as if there were nothing else
            config = {**scoped(config, {zone}), "zones": []}
        config = {**config, "day_as": {}, "rules": {}, "zones": [{**z, "rules": {}} for z in config["zones"]]}           # real life knows no hours for lamps, and of the past only the sun is known
        dims = [l["entity_id"] for r in config["rooms"] for l in r["lamps"] if dimmable(l["entity_id"], app.ha.states.get(l["entity_id"]))]
        # Ambient lights say nothing about people; one of the television says as much as any other.
        config = {**config, "rooms": [{**r, "lamps": [{**l, "role": None} for l in r["lamps"] if l["role"] != "ambient"]} for r in config["rooms"]]}
        lamps, switch = [l["entity_id"] for r in config["rooms"] for l in r["lamps"]], app.zones.switches[zone].helper if zone else None
        entities = sorted({*lamps, *people.values(), *([app.helper] if app.helper else []), *([switch] if switch else [])})
        begin = datetime.combine(start, time(), app.tz)
        stop = min(datetime.combine(end + timedelta(days=1), time(), app.tz), datetime.now(app.tz))
        history, moment, total, brightness = {e: [] for e in entities}, begin, (stop - begin).total_seconds(), {e: [] for e in dims}
        while moment < stop:
            until = min(moment + timedelta(days=1), stop)
            for entity, rows in (await self._history(moment, until, entities, moment == begin)).items():
                history.setdefault(entity, []).extend(rows)
            for entity, rows in (await self._brightness(moment, until, dims, moment == begin) if dims else {}).items():
                brightness[entity].extend(rows)
            moment = until
            self.progress = round(0.2 * (moment - begin).total_seconds() / total, 3)
        self.state = "run"
        if switch and app.helper:
            history[app.helper] = both_on(history[app.helper], history.pop(switch))
        dims = self._dims(brightness, history.get(app.helper, []), stop.timestamp())
        job = {"config": config, "time_zone": str(app.tz), "latitude": app.lat, "longitude": app.lon, "history": history, "helper": app.helper, "tests": app.state.get("tests", []),
               "people": people, "per_day": per_day, "start": begin.timestamp(), "end": stop.timestamp()}
        process = await asyncio.create_subprocess_exec(
            sys.executable, str(Path(__file__).with_name("learn.py")), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=2 ** 24)
        try:
            process.stdin.write(json.dumps(job).encode())
            await process.stdin.drain()
            process.stdin.close()
            async for line in process.stdout:
                message = json.loads(line)
                if "progress" in message:
                    self.progress = round(0.2 + 0.8 * message["progress"], 3)
                elif "error" in message:
                    raise LookupError(message["error"])
                else:
                    self.result = message["result"]
                    self.result["proposal"]["dim"] = dims
                    if zone and len(app.config["zones"]) > 1:
                        only_here(app.config, zone, self.result["proposal"])
            if await process.wait() or not self.result:
                raise RuntimeError(f"analysis ended with code {process.returncode}")
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()

    async def _run(self, *args):
        try:
            await self._analyse(*args)
            self.state, self.progress = "done", 1
            LOG.info("Learned from %s days, similarity %s", self.result["days"], self.result["compare"]["score"])
        except LookupError as err:
            self.state, self.error = "error", str(err.args[0])
        except asyncio.CancelledError:
            self.state = "idle"
            raise
        except Exception as err:  # report it instead of leaving a progress bar forever
            LOG.exception("Learning failed")
            self.state, self.error = "error", str(err) or type(err).__name__
        finally:
            self.app.wake.set()

    # ------------------------------------------------------------------ web
    async def get(self, _request):
        """Everything the dialog needs."""
        app, oldest, error = self.app, None, None
        try:
            oldest = await self._oldest()
        except FAILURES as err:
            error = str(err) or type(err).__name__
        trackers = sorted(({"entity_id": e, "name": s.get("attributes", {}).get("friendly_name") or e}
                           for e, s in app.ha.states.items() if e.startswith("person.")), key=lambda p: p["name"].casefold())
        return web.json_response({**self.status(), "result": self.result, "oldest": oldest and oldest.isoformat(), "today": datetime.now(app.tz).date().isoformat(),
                                  "trackers": trackers, "backup": (app.data / BACKUP).exists(), "history_error": error})

    async def start(self, request):
        body = await self.app._json(request)
        try:
            start, end = date.fromisoformat(body.get("from")), date.fromisoformat(body.get("to"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(text="from and to must be dates") from None
        people, zones = body.get("people", {}), [z["id"] for z in self.app.config["zones"]]
        zone = body.get("zone") if zones else None
        if zones and zone not in zones:
            raise web.HTTPBadRequest(text="choose a zone")
        ids = {p["id"] for p in self.app.config["persons"] if p["zone"] == zone}
        if not isinstance(people, dict) or not all(k in ids and isinstance(e, str) and e.startswith("person.") for k, e in people.items()):
            raise web.HTTPBadRequest(text="people must assign person entities")
        if not 1 <= (end - start).days + 1 <= MAX_DAYS or start > datetime.now(self.app.tz).date():
            raise web.HTTPBadRequest(text=f"choose 1 to {MAX_DAYS} days")
        if self.task and not self.task.done():
            return web.json_response({"error": "busy"}, status=409)
        self.state, self.progress, self.error, self.result = "load", 0, None, None
        self.task = asyncio.create_task(self._run(start, end, people, body.get("per_day") is True, zone))
        return web.json_response(self.status())

    async def discard(self, _request):
        await self.stop()
        self.state, self.progress, self.error, self.result = "idle", 0, None, None
        return web.json_response(self.status())

    async def stop(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def apply(self, request):
        body, app = await self.app._json(request), self.app
        parts = body.get("parts")
        if not isinstance(parts, list) or not parts or not all(isinstance(p, str) and p in ALL_PARTS for p in parts):
            raise web.HTTPBadRequest(text="unknown parts")
        if body.get("rev") != app.rev or not self.result:
            return web.json_response({"error": "conflict"}, status=409)
        config = merge(app.config, self.result["proposal"], set(parts))
        app._store(BACKUP, values_of(app.config))
        app.set_config(config)
        self.state, self.progress, self.result = "idle", 0, None
        app.wake.set()
        return web.json_response({"rev": app.rev})

    async def restore(self, request):
        """Back to the values before the last time something learned was applied."""
        body, app = await self.app._json(request), self.app
        backup = app._load(BACKUP)
        if body.get("rev") != app.rev or not backup:
            return web.json_response({"error": "conflict"}, status=409)
        app.set_config(merge(app.config, backup, ALL_PARTS))
        (app.data / BACKUP).unlink()
        app.wake.set()
        return web.json_response({"rev": app.rev})

    def routes(self):
        return [web.get("/api/learn", self.get), web.post("/api/learn", self.start), web.delete("/api/learn", self.discard),
                web.post("/api/learn/apply", self.apply), web.post("/api/learn/restore", self.restore)]
