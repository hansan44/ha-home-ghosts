# Home Ghosts

A Home Assistant app (add-on) that makes your home look lived in while you are away.
Imaginary people walk through your rooms and use the lights the way real people do.

*Deutsche Anleitung: [DOCS.md](home_ghosts/DOCS.md#deutsch)*

- Floor plan with freely arranged room tiles; pick the lamps and switches for each room
- Room types with suggested average stay and variation
- Connections between rooms define the possible walking routes; rooms can arrange themselves by them
- Several floors side by side, connected by stairs
- Zones for houses with several apartments, each with its own switch, people and conditions
- One or more people with their own daily rhythm
- A light is only switched while someone is in the room. Sometimes it is forgotten, and somebody has to come back for it
- Learns from the past: suggests all values from how your lamps were really used in a period you choose
- Preview that plays a whole day in fast motion without touching a real lamp, or as a live test with your real devices
- Optional shutter module: opens and closes shutters like residents would, and saves the light behind closed ones
- Optional music module: speakers play what you chose while somebody is in the room
- Rates how likely your automations are to interfere, pauses the ones you choose, and starts them again afterwards
- Little animated ghosts that cook, read, watch TV and sleep
- Can switch itself on and off by conditions you combine, e.g. when everybody is out
- Checks with power sensors whether lamps really react, and reports those that do not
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

# try the interface without a real Home Assistant:
python3 tests/fake_ha.py 8123 &
DEV=1 DATA_DIR=/tmp HA_WS_URL=http://127.0.0.1:8123/api/websocket python3 home_ghosts/app/main.py
# → http://127.0.0.1:8099
```
