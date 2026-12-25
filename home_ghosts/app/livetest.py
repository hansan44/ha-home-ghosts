"""Live test: real devices follow the preview, at its speed. Afterwards everything is as it was before.

The preview itself stays a pure simulation. What it wants is passed on here, slowly enough for real devices, and
how a device was before is stored before it is touched. So it is also put back after a crash.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

from music import quiet
from shutters import CLOSE_ENOUGH, CLOSED, OPEN

LOG = logging.getLogger("livetest")
PAUSE = 2                     # seconds a lamp has rest after it was switched
REPEAT = 5                    # seconds until a command that did nothing is repeated
AT_ONCE = 2                   # commands per round (about five rounds per second)
LISTEN = 3                    # seconds music has to go on in the preview before a real speaker starts
GIVE_UP = 40                  # seconds for putting things back


class LiveSpeakers:
    """The speakers of the preview; remembers what should be heard."""

    def __init__(self):
        self.wanted = {}          # entity -> (time, what to play)

    def play(self, entity, source, volume, shuffle, insist=False):
        self.wanted[entity] = time.time(), (source, volume, shuffle)
        return True

    def volume(self, entity, volume):
        if entity in self.wanted:
            since, (source, _, shuffle) = self.wanted[entity]
            self.wanted[entity] = since, (source, volume, shuffle)

    def stop(self, entity):
        self.wanted.pop(entity, None)

    def status(self, entity):
        return "on"


class LiveTest:
    def __init__(self, app):
        self.app, self.ha = app, app.ha
        self.on = False
        self.ending = None        # since when things are being put back
        self.before = app.state.get("live_before") or {}       # entity -> on, or percent closed; survives a crash
        self.sent = {}            # entity -> (command, time)
        self.shown = {}           # shutter -> position in the preview
        self.playing = {}         # speaker -> what was started
        if self.before:
            self.ending = 0

    @property
    def busy(self):
        return self.on or self.ending is not None or self.app.check.running

    def start(self):
        if not self.on:
            self.app.pause_simulation()
            self.on, self.ending = True, None
            self.sent, self.playing = {}, {}
            self._note(True)
            LOG.info("Live test started")
        self.shown = {}

    def end(self):
        if self.on:
            self.on, self.ending, self.sent = False, 0, {}
            self.app.speakers.release()
            self._note(False)
            LOG.info("Live test ended")

    # ------------------------------------------------------------- lamp check
    def borrow(self):
        """The lamp check uses the same way to put everything back."""
        self.sent = {}
        self._note(True)

    def switch_on(self, entity, now):
        self._touch(entity, self.app.lamps.on(entity))
        self._lamp(entity, True, now)

    def give_back(self):
        self.ending, self.sent = 0, {}
        self._note(False)

    def _note(self, begin):
        """Learning must not take a test for everyday life."""
        now, tests = time.time(), self.app.state.get("tests", [])
        if begin:
            tests = [*tests[-200:], [now, None]]
        elif tests and tests[-1][1] is None:
            tests = [*tests[:-1], [tests[-1][0], now]]
        self.app.state["tests"] = tests
        self.app.save_state()

    def _touch(self, entity, state):
        if entity not in self.before:
            self.before[entity] = state
            self.app.state["live_before"] = self.before
            self.app.save_state()

    def _lamp(self, entity, on, now, dim=False):
        self.sent[entity] = on, now
        self.app.spawn(self.app.lamps.call(entity, on, self.app.flicker.dimmed(entity, now) if on and dim else None))

    def check(self, now):
        if not self.ha.connected:
            return
        if self.on:
            preview, rooms = self.app.preview, self.app.current()["rooms"]       # zones that are off are lived in: hands off
            if self.app.config["settings"]["module_lamps"]:
                self._lamps(preview, [l["entity_id"] for r in rooms for l in r["lamps"]], now)
            if self.app.shutters.on:
                self._covers(preview, [c for r in rooms for c in r["covers"]])
            if self.app.music.on:
                self._speakers(preview, now, {r["speaker"] for r in rooms})
        elif self.app.check.running:
            self.app.check.check(now)
        elif self.ending is not None:
            self._put_back(now)

    # ------------------------------------------------------------- follow the preview
    def _lamps(self, preview, lamps, now):
        waiting = []
        for entity in lamps:
            actual, (command, at) = self.app.lamps.on(entity), self.sent.get(entity, (None, 0))
            if actual is None or now - at < PAUSE:
                continue
            want = preview.lamps.get(entity)
            if want != (command if now - at < REPEAT else actual):
                waiting.append((at, entity, want, actual))
        for _, entity, want, actual in sorted(waiting)[:AT_ONCE]:       # those that have waited longest
            self._touch(entity, actual)
            self._lamp(entity, want, now, dim=True)

    def _covers(self, preview, covers):
        for entity in covers:
            want, real = preview.shutters.covers.get(entity), self.app.covers.get(entity)
            if want != self.shown.setdefault(entity, want) and real is not None:
                self._touch(entity, real)
                self.app.covers.set(entity, want)
            self.shown[entity] = want

    def _speakers(self, preview, now, own):
        wanted, speakers = preview.music.speakers.wanted, self.app.speakers
        settings, clock = self.app.config["settings"], datetime.fromtimestamp(now, self.app.tz)
        silent = quiet(clock, settings)               # it may be afternoon in the preview, but the neighbours are asleep
        for entity, playing in list(self.playing.items()):
            want = wanted.get(entity, (0, None))[1]
            if want and want != playing and (want[0], want[2]) == (playing[0], playing[2]):       # only louder or softer
                speakers.volume(entity, want[1])
                playing = self.playing[entity] = want
            if silent or entity not in own or wanted.get(entity, (0, None))[1] != playing:
                del self.playing[entity]
                speakers.stop(entity)
        for entity, (since, what) in wanted.items():
            if not silent and entity in own and entity not in self.playing and now - since >= LISTEN and speakers.play(entity, *what):
                self.playing[entity] = what

    # ------------------------------------------------------------- everything as it was
    def _put_back(self, now):
        if not self.ending:
            self.ending = now
            for entity, position in self.before.items():
                if entity.startswith("cover.") and self.app.covers.get(entity) is not None and abs(self.app.covers.target(entity) - position) > CLOSE_ENOUGH:
                    exact = position in (OPEN, CLOSED) or self.app.covers.adjustable(entity)
                    self.app.covers.set(entity, position if exact else CLOSED if position > 50 else OPEN)
        lamps = {e: on for e, on in self.before.items() if not e.startswith("cover.")}
        wrong = [e for e, on in lamps.items() if self.app.lamps.on(e) is not on]        # also those that are not available: they may come back
        late = now - self.ending > GIVE_UP
        for entity in [e for e in wrong if self.ha.on(e) is not None and now - self.sent.get(e, (0, 0))[1] > REPEAT][:AT_ONCE]:
            self._lamp(entity, lamps[entity], now)
        if late or not wrong and now - self.ending > REPEAT:          # a last command of the test may still have been on its way
            if wrong:
                LOG.warning("Not as before: %s", ", ".join(wrong))
            self.ending, self.before, self.sent = None, {}, {}
            self.app.lamps.owned |= {e for e in self.app.state.pop("was_owned", ()) if self.app.lamps.on(e) is not False}
            for entity in [e for e in wrong if lamps[e] is False and self.ha.on(e) is None]:
                self.app.lamps.owned.add(entity)          # may still be on: goes off as soon as it is back
                self.app.lamps.set(entity, False)
            self.app.state.pop("live_before", None)
            self.app.save_state()

    async def shut_down(self):
        """The app is stopped: at least the lamps at once. The rest follows at the next start."""
        if self.on:
            self.end()
        self.app.check.phase = None
        for entity, on in self.before.items():
            if self.ha.connected and not entity.startswith("cover.") and self.app.lamps.on(entity) not in (None, on):
                await self.app.lamps.call(entity, on)
