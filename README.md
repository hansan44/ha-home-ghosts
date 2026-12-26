# Home Ghosts

A Home Assistant app (add-on) that makes your home look lived in while you are away.
Imaginary people walk through your rooms and use the lights the way real people do.

**Instructions:** [Getting started](#getting-started) · [Full guide in English](home_ghosts/DOCS.md) · [Anleitung auf Deutsch](home_ghosts/DOCS.md#deutsch)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/overview-dark.png">
  <img src="docs/images/overview-light.png" alt="Floor plan of a made-up house in the preview: three ghosts cook, watch TV and paint, and somebody forgot the light in the hallway">
</picture>

*All screenshots show a made-up house.*

- Floor plan with freely arranged room tiles; pick the lamps and switches for each room
- Room types with suggested average stay and variation
- Connections between rooms define the possible walking routes; rooms can arrange themselves by them
- Several floors side by side, connected by stairs
- Zones for houses with several apartments, each with its own switch, people and conditions
- One or more people with their own daily rhythm
- A light is only switched while someone is in the room. Sometimes it is forgotten, and somebody has to come back for it
- Learns from the past: suggests all values from how your lamps were really used in a period you choose
- Preview that plays a whole day in fast motion without touching a real lamp, or as a live test with your real devices
- Goes by the sun or a light sensor, and on request lamps are only used at certain hours
- Evening light until a set time, night lights, and a television light that flickers
- Dimmable lamps come on at a random brightness within a range you set for each of them
- Optional shutter module: opens and closes shutters like residents would, waits for open doors, and saves the light behind closed ones
- Optional music module: speakers play what you chose while somebody is in the room
- Rates how likely your automations are to interfere, pauses the ones you choose, and starts them again afterwards
- Little animated ghosts that cook, read, watch TV and sleep
- Tease them: switch lamps, shutters and music yourself, and a ghost gets the blame or has to come back for it
- Can switch itself on and off by conditions you combine, e.g. when everybody is out
- Real people take precedence: rooms where a motion sensor sees somebody are left alone
- Checks with power sensors whether lamps really react, and tells you when something does not work
- Keeps setups under a name, exports them as files and imports them
- Creates its switches and sensors by itself for dashboards and automations; no helpers to set up, no MQTT needed
- English, German, French, Spanish, Italian and Dutch

## Installation

[![Add this repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fhansan44%2Fha-home-ghosts)

Click the button and install **Home Ghosts** from the app store, or by hand:

1. In Home Assistant open **Settings → Apps → Install app → ⋮ → Repositories** (older versions: Add-ons → Add-on store).
2. Add `https://github.com/hansan44/ha-home-ghosts`.
3. Install **Home Ghosts**, start it and open it from the sidebar.

Requires Home Assistant OS or a supervised installation (amd64 or aarch64).

Updates appear in Home Assistant like those of any other app.

## Getting started

1. **Draw your home.** Open **Home Ghosts** from the sidebar. Once there are rooms, the page opens for looking only; **Edit** shows the tools and settings. **Import areas** turns your Home Assistant areas into tiles with their lamps, **+ Room** adds more. Drag the tiles so they resemble your home.
2. **Connect the rooms.** Press **Connect rooms** and tap two neighbouring rooms. People only walk along these connections. For another floor use **+ Stairs**.
3. **Check the lamps.** Tap a room to choose its type and lamps, how often each lamp is used, and special roles such as night light or television light.
4. **Set the routine.** **Types** holds curves for how often and how long rooms are used. **Learn from everyday life** can work them out from your history instead. How bright your dimmable lamps usually are is not in that history; the app notes it from now on, so learn once more after a few weeks.
5. **Add the people** with the times they get up, go to bed and are out.
6. **Try it.** **Start preview** plays a day in fast motion. No real device is switched unless you tick **Live**.
7. **Switch it on** with **Ghost** at the top right when you leave, or let it happen automatically (see below).

| Lamps of a room | Use in the course of the day | People |
| --- | --- | --- |
| <img src="docs/images/room.png" width="270" alt="Room panel: lamps with how often each is used"> | <img src="docs/images/types.png" width="270" alt="Types panel: curve of how often a living room is used during the day"> | <img src="docs/images/people.png" width="270" alt="People panel: times to get up and go to bed for each weekday"> |

### Automatic start and other automations

Under **Options → Switch Ghost automatically** you combine conditions, for example everybody is out and holiday mode is on. The marks show what is met right now.

**Options → Automations** rates how likely your own automations are to interfere, such as "everything off at 11 pm". Those you choose are paused while the simulation runs and start again afterwards.

| Conditions | Automations that interfere |
| --- | --- |
| <img src="docs/images/conditions.png" width="300" alt="Conditions that switch the simulation on, combined with AND and OR"> | <img src="docs/images/automations.png" width="300" alt="List of automations with a score from 0 to 100 and the reasons"> |

### Several apartments

Under **Options → Zones** you divide a house into parts that are simulated independently, each with its own rooms, people, switch and conditions. Shared rooms such as a stairwell belong to several zones. The stripe on top of a tile shows its zone.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/zones-dark.png">
  <img src="docs/images/zones-light.png" alt="Made-up house with two apartments as zones: coloured stripes on the tiles, a shared stairwell, and the settings of one zone">
</picture>

Shutters, music, night lights, entities and everything else are explained in the [full guide](home_ghosts/DOCS.md).

## Translations

All texts of a language are in one file in [`home_ghosts/app/static/lang`](home_ghosts/app/static/lang). To add a language, copy `en.json` to e.g. `pl.json`, translate the values, keep words in curly brackets such as `{room}`, and run `python3 tests/test_texts.py`. The app finds the file by itself. Corrections are welcome too.

## Development

```sh
python3 tests/test_engine.py            # simulation, standard library only
python3 tests/test_shutters.py          # shutters
python3 tests/test_music.py             # music
python3 tests/test_areas.py             # assigning entities to areas
python3 tests/test_texts.py             # translations are complete
python3 tests/test_power.py             # noticing lamps that do not react
python3 tests/test_analyze.py           # score of automations
python3 tests/test_learn.py             # learning from made-up homes with a known routine, takes 2 minutes
pip install aiohttp
python3 tests/test_follow.py            # following other entities
python3 tests/test_app.py               # server against a fake Home Assistant
pip install playwright
python3 tests/test_ui.py                # interface in a real browser (Chromium), against a fake Home Assistant

# try the interface without a real Home Assistant:
python3 tests/fake_ha.py 8123 &
DEV=1 DATA_DIR=/tmp HA_WS_URL=http://127.0.0.1:8123/api/websocket python3 home_ghosts/app/main.py
# → http://127.0.0.1:8099
```
