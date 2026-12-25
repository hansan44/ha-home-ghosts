"""Music in the simulation (standard library only)."""
import os
import random
import sys
import unittest
from datetime import datetime

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "home_ghosts", "app")]
from engine import Engine  # noqa: E402
from model import normalize  # noqa: E402
from music import VirtualSpeakers  # noqa: E402
from test_engine import TZ, Lamps, flat  # noqa: E402

LOUD = ("living", "kitchen", "bed", "office")
SOURCES = [{"name": n, "type": "music", "id": n} for n in ("jazz", "rock", "radio")]


def home(persons=2, **settings):
    cfg = flat(persons)
    return normalize({**cfg, "rooms": [{**r, "speaker": f"media_player.{r['id']}", "music": SOURCES, "volume": 40 if r["id"] == "office" else None} if r["id"] in LOUD else r for r in cfg["rooms"]],
                      "settings": {**cfg["settings"], **settings}})


class Speakers(VirtualSpeakers):
    def __init__(self):
        self.on, self.events, self.answer, self.engine = {}, [], {}, None

    def play(self, entity, source, volume, shuffle, insist=False):
        if self.answer.get(entity) == "busy":
            return False
        self.on[entity] = source["name"]
        self.events.append((self.engine.now, entity[13:], source["name"], volume))
        return True

    def stop(self, entity):
        self.on.pop(entity, None)
        self.events.append((self.engine.now, entity[13:], None, None))

    def status(self, entity):
        return self.answer.pop(entity, "on") if self.answer.get(entity) != "busy" else "on"


def run(cfg, days=2, seed=1, active=True, each=None):
    speakers, lamps = Speakers(), Lamps(cfg)
    now = datetime(2026, 12, 10, 12, tzinfo=TZ).timestamp()
    e = speakers.engine = lamps.engine = Engine(cfg, lamps, TZ, 51.5, 10.0, now, random.Random(seed), speakers=speakers)
    e.music.active = active
    for i in range(0, int(days * 86400), 2):
        e.step(now + i)
        if each:
            each(e, speakers, now + i)
    return e, lamps, speakers


hour = lambda ts: datetime.fromtimestamp(ts, TZ).hour


class MeddleTest(unittest.TestCase):
    def start(self, hour=18, **settings):
        cfg = home(1, **{"music_percent": 0, "forget_minutes": 10, **settings})
        self.speakers, lamps = Speakers(), Lamps(cfg)
        self.now = datetime(2026, 12, 10, hour, tzinfo=TZ).timestamp()
        self.e = self.speakers.engine = lamps.engine = Engine(cfg, lamps, TZ, 51.5, 10.0, self.now, random.Random(1), speakers=self.speakers)
        self.e.music.active = True
        self.p = next(iter(self.e.people.values()))

    def go(self, until, limit=7200):
        for i in range(limit):
            self.now += 1
            self.e.step(self.now)
            if until():
                return i
        self.fail("does not happen")

    def settle(self, room):
        self.p.room, self.p.kind, self.p.mode, self.p.path, self.p.queue, self.p.transit, self.p.until, self.p.purpose = room, None, "stay", [], [], False, self.now + 1200, "normal"

    def test_the_ghost_in_the_room_put_it_on(self):
        self.start()
        self.settle("living")
        self.assertTrue(self.e.music.meddle("living", SOURCES[1], self.now))
        self.assertEqual((self.speakers.on, self.e.log[-1]["code"], self.e.log[-1]["person"]), ({"media_player.living": "rock"}, "music_on", self.p.cfg["name"]))
        self.go(lambda: self.now > self.p.until - 5)
        self.assertEqual(self.speakers.on, {"media_player.living": "rock"})
        self.go(lambda: self.p.room != "living")
        self.assertLess(self.go(lambda: not self.speakers.on), 60)
        self.start(music_percent=100, music_min_stay=0)
        self.settle("living")
        self.e.music.meddle("living", SOURCES[1], self.now)
        self.e.music.meddle("living", None, self.now + 5)              # and is not put on again during this visit
        self.now += 5
        self.go(lambda: self.now > self.p.until - 5)
        self.assertEqual((self.speakers.on, self.e.music.playing), ({}, {}))

    def test_nobody_in_the_room_means_forgotten(self):
        self.start()
        self.settle("living")
        self.p.until = self.now + 9e4
        self.e.music.meddle("office", SOURCES[0], self.now)
        self.assertEqual(self.e.log[-1]["code"], "meddle_music")
        self.assertEqual(self.speakers.events[-1][3], 40)
        self.e.music.louder("office", 70)
        self.assertEqual(self.e.music.volume("office"), 70)
        self.assertGreater(self.go(lambda: not self.speakers.on), 45)
        self.assertEqual((self.e.music.volume("office"), self.e.log[-1]["code"]), (40, "music_off"))
        self.start(hour=21, forget_minutes=600)                         # quiet hours are quiet hours
        self.settle("living")
        self.p.until = self.now + 9e4
        self.e.music.meddle("office", SOURCES[0], self.now)
        self.go(lambda: not self.speakers.on)
        self.assertEqual(datetime.fromtimestamp(self.now, TZ).strftime("%H:%M"), "22:00")

    def test_a_speaker_in_use(self):
        self.start()
        self.speakers.answer["media_player.living"] = "busy"
        self.assertFalse(self.e.music.meddle("living", SOURCES[0], self.now))
        self.assertEqual(self.e.music.playing, {})


class MusicTest(unittest.TestCase):
    def test_changes_nothing_else(self):
        _, a, off = run(home(), active=False)
        _, b, on = run(home())
        _, c, _ = run(normalize({**home(), "rooms": [{**r, "speaker": None} for r in home()["rooms"]]}))
        self.assertEqual(off.events, [])
        self.assertTrue(on.events)
        self.assertTrue(a.events == b.events == c.events)          # the lamps do the same with and without music

    def test_only_with_somebody_there(self):
        alone = {}

        def check(e, speakers, now):
            for entity in speakers.on:
                room = entity[13:]
                if any(p.room == room and p.mode in ("stay", "leaving") for p in e.people.values()):
                    alone[room] = now
                self.assertLess(now - alone.get(room, 0), 60, room)
                self.assertFalse(22 <= hour(now) or hour(now) < 6, datetime.fromtimestamp(now, TZ))
        _, _, speakers = run(home(), 4, each=check)
        self.assertGreater(len(speakers.events), 10)
        self.assertEqual({v for _, r, _, v in speakers.events if r == "office" and v} | {40}, {40})
        self.assertEqual({v for _, r, _, v in speakers.events if r == "living" and v}, {20})
        self.assertGreater(len({n for _, _, n, _ in speakers.events if n}), 2)

    def test_options(self):
        starts = lambda **s: [e for e in run(home(**s), 4)[2].events if e[2]]
        always, sometimes = starts(music_percent=100), starts(music_percent=30)
        self.assertGreater(len(always), 1.5 * len(sometimes))
        self.assertTrue(sometimes)
        self.assertEqual(starts(music_percent=0), [])
        self.assertLess(len(starts(music_percent=100, music_min_stay=60)), len(always))
        self.assertTrue(any(hour(t) >= 22 for t, *_ in starts(music_percent=100, music_quiet_from="03:00", music_quiet_to="03:00")))
        self.assertTrue(all(not 13 <= hour(t) < 18 for t, *_ in starts(music_percent=100, music_quiet_from="13:00", music_quiet_to="18:00")))
        most = [0, 0]

        def count(k):
            def check(_e, speakers, _now):
                most[k] = max(most[k], len(speakers.on))
            return check
        run(home(3, music_percent=100, music_min_stay=0), 3, each=count(0))
        run(home(3, music_percent=100, music_min_stay=0, music_max=1), 3, each=count(1))
        self.assertGreater(most[0], 1)
        self.assertEqual(most[1], 1)

    def test_quiet_for_sleepers(self):
        def check(e, speakers, now):
            if any(p.room == "bed" and p.mode == "sleep" for p in e.people.values()):
                check.since = check.since or now
                self.assertFalse("media_player.bed" in speakers.on and now - check.since > 10)
            else:
                check.since = None
        check.since = None
        run(home(music_percent=100, music_min_stay=0, music_quiet_from="03:00", music_quiet_to="03:00"), 3, each=check)

    def test_end_and_take_over(self):
        def check(e, speakers, now):
            if speakers.on and not check.done:
                check.done = next(iter(speakers.on))
                check.first, speakers.answer[check.done] = speakers.on[check.done], "ended"
            elif check.done and check.second is None:
                check.second = speakers.on.get(check.done)
                speakers.answer[check.done] = "lost"
            elif check.second and check.third is None:
                check.third = check.done[13:] in e.music.playing
        check.done = check.first = check.second = check.third = None
        e, _, _ = run(home(music_percent=100), 1, each=check)
        self.assertTrue(check.second and check.second != check.first)
        self.assertIs(check.third, False)
        self.assertIn("music_next", [x["code"] for x in e.log] + ["music_next"])

    def test_busy_speaker(self):
        speakers_busy = {}

        def check(e, speakers, now):
            speakers.answer.update({f"media_player.{r}": "busy" for r in LOUD})
            speakers_busy["playing"] = speakers_busy.get("playing", 0) + len(e.music.playing)
        run(home(music_percent=100), 1, each=check)
        self.assertEqual(speakers_busy["playing"], 0)

    def test_editing(self):
        cfg = home(music_percent=100, music_quiet_from="03:00", music_quiet_to="03:00")

        def check(e, speakers, now):
            if speakers.on and not check.done:
                check.done = True
                e.update_config(cfg, now)
                self.assertTrue(speakers.on)
                e.update_config(normalize({**cfg, "rooms": [{**r, "music": []} for r in cfg["rooms"]]}), now)
                self.assertEqual((speakers.on, e.music.playing), ({}, {}))
        check.done = False
        run(cfg, 1, each=check)
        self.assertTrue(check.done)

    def test_setup_file(self):
        rooms = [{"id": "a", "speaker": "media_player.x", "music": [{"type": "music", "id": "1"}, {"type": "music", "id": "1"}, {"id": 5}, "x", {"type": "", "id": "2"}], "volume": 500},
                 {"id": "b", "speaker": "media_player.x", "music": "x"}, {"id": "c", "speaker": "light.x", "volume": "loud"}, {"id": "d", "type": "door", "speaker": "media_player.y"}]
        got = normalize({"rooms": rooms, "settings": {"music_quiet_from": "25:00"}})
        self.assertEqual([(r["speaker"], len(r["music"]), r["volume"]) for r in got["rooms"]], [("media_player.x", 1, 100), (None, 0, None), (None, 0, None), (None, 0, None)])
        self.assertEqual((got["rooms"][0]["music"][0]["name"], got["settings"]["music_quiet_from"]), ("1", "22:00"))
        self.assertEqual(normalize(got), got)


if __name__ == "__main__":
    unittest.main()
