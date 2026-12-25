"""Music: an optional module next to the lamps, with a switch of its own.

Music is the behaviour and part of the simulation: whoever comes into a room and stays may put on one of the
sources chosen for it, and it ends when the last one has left. The real speakers are in speakers.py.
"""
from __future__ import annotations

import random
from datetime import datetime

MIN = 60.0


def minutes(clock):
    return int(clock[:2]) * 60 + int(clock[3:])


def quiet(clock, settings):
    at, start, end = clock.hour * 60 + clock.minute, minutes(settings["music_quiet_from"]), minutes(settings["music_quiet_to"])
    return start <= at < end if start <= end else at >= start or at < end


class Music:
    def __init__(self, engine, speakers):
        self.engine, self.speakers = engine, speakers
        self.rng = random.Random(f"{engine.seed} music")      # leaves the behaviour of the people as it is
        self.active = False
        self.rooms = {}
        self.visits = {}          # room -> {"at": when somebody thinks of music, "left": when it ends, "done"}
        self.playing = {}         # room -> source
        self.loud = {}            # room -> volume the user has chosen for the music that is on

    def update_config(self):
        rooms = {i: r for i, r in self.engine.rooms.items() if r["speaker"] and r["music"]}
        for room in list(self.playing):
            if room not in rooms or rooms[room]["speaker"] != self.rooms[room]["speaker"] or self.playing[room] not in rooms[room]["music"]:
                self.speakers.stop(self.rooms[room]["speaker"])
                del self.playing[room]
                self.loud.pop(room, None)
                self.visits.pop(room, None)
        self.rooms = rooms
        self.visits = {r: v for r, v in self.visits.items() if r in rooms}

    @property
    def settings(self):
        return self.engine.settings

    def _quiet(self, now):
        return quiet(datetime.fromtimestamp(now, self.engine.tz), self.settings)

    def step(self, now):
        if not self.active:
            for room in list(self.playing):
                self._end(room, now, None)
            self.visits.clear()
            return
        silent = self._quiet(now)
        for room, r in self.rooms.items():
            here = [p for p in self.engine._awake_in(room) if not p.transit]
            asleep = any(p.room == room and p.mode == "sleep" for p in self.engine.people.values())
            visit = self.visits.get(room)
            if here and visit is None:
                visit = self.visits[room] = {"at": now + self.rng.uniform(8, 70), "left": None, "done": False}
            if visit is None:
                continue
            if room in self.playing:
                self._keep_playing(room, r, now)
            if here:
                visit["left"] = None
                if (silent or asleep) and room in self.playing:
                    self._end(room, now, here[0])
                elif not visit["done"] and not silent and not asleep and visit["at"] <= now and room not in self.engine.occupied:
                    visit["done"] = True
                    long = max(p.until for p in here) - now >= self.settings["music_min_stay"] * MIN
                    if long and len(self.playing) < self.settings["music_max"] and self.rng.random() * 100 < self.settings["music_percent"]:
                        self._start(room, r, now, here[0])
            elif visit["left"] is None:
                visit["left"] = now + (self.rng.uniform(1, 5) if asleep else self.rng.uniform(5, 45))
            elif visit["left"] <= now or silent and room in self.playing:
                if room in self.playing:
                    self._end(room, now, None)
                del self.visits[room]

    def _start(self, room, r, now, person):
        last = self.playing.pop(room, None)
        source = self.rng.choice([s for s in r["music"] if s != last] or r["music"])
        if self.speakers.play(r["speaker"], source, self.volume(room), self.settings["music_shuffle"]):
            self.playing[room] = source
            self.engine._note(now, "music_next" if last else "music_on", person, room, what=source["name"])
        else:
            self.loud.pop(room, None)

    def _keep_playing(self, room, r, now):
        status = self.speakers.status(r["speaker"])
        if status == "ended":
            self._start(room, r, now, next(iter(self.engine._awake_in(room)), None))
        elif status == "lost":            # somebody else has taken over: not again before the next visit
            del self.playing[room]
            self.loud.pop(room, None)

    def volume(self, room):
        return self.loud.get(room) or self.rooms[room]["volume"] or self.settings["music_volume"]

    def meddle(self, room, source, now):
        """The user puts on a source, or None: ends the music. Without a ghost in the room it has been forgotten and ends after a while.
        Returns whether the speaker takes part."""
        person = self.engine.culprit(room)
        if source is None:
            if room in self.playing:
                self._end(room, now, person)
            if person:                    # accepts that, at least until the next visit
                self.visits[room] = {"at": now, "left": None, "done": True}
            return True
        if not self.speakers.play(self.rooms[room]["speaker"], source, self.volume(room), self.settings["music_shuffle"], insist=True):
            return False
        sleeper = any(p.room == room and p.mode == "sleep" for p in self.engine.people.values())
        self.playing[room] = source
        self.visits[room] = {"at": now, "left": None if person else now + (self.rng.uniform(1, 5) * MIN if sleeper else self.engine._forget_time()), "done": True}
        self.engine._note(now, "music_on" if person else "meddle_music", person, room, what=source["name"])
        return True

    def louder(self, room, volume):
        self.loud[room] = volume
        self.speakers.volume(self.rooms[room]["speaker"], volume)

    def _end(self, room, now, person):
        self.speakers.stop(self.rooms[room]["speaker"])
        del self.playing[room]
        self.loud.pop(room, None)
        self.engine._note(now, "music_off", person, room)


class VirtualSpeakers:
    """For the preview, and wherever nothing is to be heard."""

    def play(self, entity, source, volume, shuffle, insist=False):
        return True

    def volume(self, entity, volume):
        pass

    def stop(self, entity):
        pass

    def status(self, entity):
        return "on"
