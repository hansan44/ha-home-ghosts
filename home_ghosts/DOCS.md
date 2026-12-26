# Home Ghosts

[Deutsch](#deutsch)

## Setup

1. Open **Home Ghosts** from the sidebar.
2. **Import areas** lists your Home Assistant areas; those you choose become tiles with their lamps. Switches are listed too, since they often operate the ceiling light; tick only those that switch a lamp. Add more rooms with **+ Room**. The Delete key or the button in its panel deletes the selected room.
3. Drag the tiles so they resemble your home. The corner at the bottom right changes the size.
4. **Connect rooms**: tap two neighbouring rooms. People only walk along these connections. To remove one, tap it in the gap between the tiles or use the list in the room panel.
5. Tap a room to check its type and choose lamps. An open or shared room can have several types, such as living room and kitchen. Ceiling lights behind a wall switch are often `switch` entities; the search finds them.
6. Set up **People** with their usual times.
7. Optional: add the **front door**, place and connect it, and let people go out (work, errands) under **People**.
8. Start the **preview** to see the result in fast motion. It switches nothing real, unless you tick **Live**.

Changes are saved automatically.

**Arrange** puts connected rooms next to each other by itself, and hallways become longer if necessary. **Undo** (or Ctrl+Z) takes back changes of the plan step by step: moved, resized, new and deleted rooms, connections and arranging. It reaches back to the last time the page was loaded. What you changed in the panel of a room, such as its lamps, stays.

### Looking and editing

Once there are rooms, the page opens for looking only: the floor plan with the ghosts, who is where, which lamps are on and what has happened. You can move and zoom the plan, but nothing can be changed by accident. Only the switch **Ghost** at the top still works.

**Edit** shows the tools, settings and preview, **Done** hides them again. This protects against slips, not against other people: whoever can open the page can also press **Edit**.

### Teasing the ghosts

**Tease**, next to **Edit**, lets you interfere while the simulation is running. Tap a room and switch its lamps, move its shutters or put on music, right now and with the real devices. The simulation takes it as part of the game:

- If a ghost is awake in the room, it gets the blame, as if it had done it itself. It sees to the light when it leaves, or forgets it, and the music ends when the last one has gone. Lamps you switch off stay off until somebody comes in again.
- If nobody is awake there, it counts as forgotten. Somebody comes later, switches off the light and puts the shutters right; music ends after a while. If everybody is asleep and *No light left on while sleeping* is on, somebody has to get up for a light, but not more than three times a night for the same room.

The rules for ghosts also apply to you: nothing happens in rooms where [real people](#real-people) are, a shutter is not closed in front of an open door, and there is no music in quiet hours. What you switched on goes off at the end of the simulation. While a preview is running, **Tease** only affects the preview (and the real devices in a [live test](#live-test)).

### Several floors

Every floor is a sketch of its own. **+ Stairs** adds the stairs of the next floor next to your plan; connect the rooms of that floor to them. Stairs are used like a hallway. People get from the stairs of one floor to the next without a drawn line, by the number of the floor (0 is the ground floor, −1 the basement). Drag the title of a floor to move it as a whole. With several staircases, give those that belong together the same name.

If your areas are assigned to floors in Home Assistant, **Import areas** places each floor separately and gives an area named *Stairs* its floor.

### Zones

For a house with several apartments, or if part of the home stays lived in, **Options → Zones → Divide into zones** splits the plan. Then choose the rooms of each zone, and under **People** where each person lives.

- Every zone has a switch of its own, `input_boolean.home_ghosts_<zone>`. The app creates it, and removes it together with the zone. The main switch stays above all: something only happens in a zone while both are on. A zone that is off is not touched at all.
- A room can belong to several zones, for example a stairwell or the front door. It is shared: its light goes off when the last person of all running zones has left. It takes part as soon as one of its zones is running.
- People stay in their zone and in shared rooms. Under **People → May visit** you can let a person go to other zones now and then, as long as these are being simulated as well.
- **Switch this zone automatically** offers the same conditions as for the main switch, but for this zone only. Example: the main switch is always on, and each apartment follows its own residents.
- The modules lamps, shutters and music can be left out for a zone.
- Whether everybody sleeps, or the last one leaves, is decided for each zone. Automations that only concern a zone that is off are not paused. A live test only moves devices of zones that are switched on.
- **Darkness and hours of this zone**: a zone goes by the same [light sensor and hours](#darkness-and-hours) as the whole home, or has its own.
- *Learn from everyday life* looks at one zone at a time.

## Learn from everyday life

The button under **Types** and **People** generates the values from the past instead of guessing them.

1. Set up rooms, connections, lamps and people first. They decide which lamp belongs where and which ways are possible.
2. Choose a period with normal everyday life. Optionally assign a `person` entity to each person; then absences are recognised too.
3. Look at the result: for each room it compares the real light with the simulation. Choose what to apply.

How it works: lights stay on in empty rooms, and by day nobody needs them, so the app does not simply count lamps. For every minute it works out the most likely ways of the people through your rooms and derives the values from them. Then it compares the light with the simulation and adjusts how often lights are left on. Everything stays on your system.

- **How far back?** Home Assistant keeps 10 days by default. For more, set it in `configuration.yaml` and wait (needs more storage). Two to four weeks are a good basis:

  ```yaml
  recorder:
    purge_keep_days: 30
  ```
- Lamps that switch at the same time on many days (clock or sun) are recognised as timers, and several rooms within seconds as a scene. Both do not count as somebody being there. Days without anyone at home and times with the simulation running are skipped.
- Winter tells more than summer. Where lamps say nothing, by day or in rooms without lamps, your current values stay.
- For lamps that can be dimmed it also suggests the range for **Switch on dimmed**: how bright they were most of the time, without the darkest and the brightest tenth. Home Assistant does not keep the brightness in its history, so the app writes it down itself, with a look every 30 seconds, while neither the simulation nor a test is running. So nothing is known of the time before you installed the app (or version 0.27.1) and added the lamp to your setup, however far back the rest can look. **Live with it for two to four weeks without the simulation, then learn once more**, and tick only *Brightness of lamps that can be dimmed* if everything else is to stay as it is. A lamp must have been on for at least an hour in all and three times. For each day and lamp it only keeps the seconds at each percent and how often it was switched on, no times of day: about 1 KB a day for ten lamps. After 183 days it disappears by itself; **Delete the record** at the end of the window removes it at once. A lamp that was always at about full brightness gets none, and one of which too little is known keeps what you have set.
- Without trackers the app cannot know who is who. If there are several people, the one who goes to bed first in your setup also does so in the result.
- **Restore values from before** in the same window undoes it. Rooms and lamps that you changed since then stay.

## Switching it on

The switch at the top is the entity `input_boolean.home_ghosts`. The app creates it on its first start.

### Automatically

Under **Options → Switch Ghost automatically** it follows other entities of Home Assistant. **Everybody is out** enters all your people as a start.

- Each condition compares the state of an entity: *is*, *is not*, *is above* or *is below*, on request only after it has been met for some minutes.
- A group combines its conditions: **all of them** (AND), **at least one** (OR) or **none of them** (NOT). Groups can contain further groups, for example: everybody is out AND (holiday helper is on OR alarm system is armed).
- The marks show what is met at the moment. So you can check everything before you tick **Follow these conditions**.
- Ghost is only switched when the result changes. If you switch by hand in between, that stays until then.
- If an entity is unavailable and the result depends on it, Ghost stays as it is.

### With an automation

If you prefer an automation of your own:

```yaml
triggers:
  - trigger: state
    entity_id: group.family
    to: not_home
    for: "12:00:00"
actions:
  - action: input_boolean.turn_on
    target:
      entity_id: input_boolean.home_ghosts
```

When you switch it off, all lamps that the simulation had switched on go off. Other lamps are left alone.

This is the main switch for everything. What takes part is chosen under **Options → Modules**: lamps, shutters and music.

## Live test

With **Live** ticked, your real devices follow the preview at its speed. It can also be ticked while the preview is running.

- Only the modules that are switched on take part. If the simulation is running, it pauses in the meantime.
- Afterwards lamps and shutters are put back the way they were before the test, also after a crash. The test ends with **Stop preview**, or one minute after the page was closed.
- At high speed a lamp switches every two seconds at most, so that bridges are not overloaded; very short visits may be left out. Shutters need their time, so choose a low speed for them. A speaker starts after three seconds.
- Music stays silent during the quiet hours, going by the real time and not by that of the preview.
- *Learn from everyday life* skips the times of live tests.

## Darkness and hours

- **When is it dark?** By default the position of the sun decides, with the angle below. You can choose a sensor instead: a light sensor with a threshold, a `binary_sensor`, or any other entity with the state that means dark. The sun is then ignored. A new value has to last for 5 minutes. While the sensor is unavailable, and in the preview, the sun decides after all.
- **Lamps may be on** always when it is dark, or **only at certain hours**, for example from 16:30 to 23:30, for each weekday. Outside these hours all lamps stay off, whoever is awake. What is still on at the end goes off one by one within about three minutes, forgotten lamps and night lights as well.
- Both are under **Options → Lamps**. Each [zone](#zones) can have its own. In a room shared by several zones lamps may be on as soon as one of them allows it.

## Shutters

A module of its own. Choose the shutters of a room in its panel, then switch the module on under **Options → Modules**; its switch is also available as `input_boolean.home_ghosts_shutters`. It works while the main switch is on, with or without the lamps.

- **Move the shutters**: in the morning people open them once they are up and it is light, in the evening they close them, each room at a random time. Somebody walks there for it. Whoever goes to bed closes the bedroom, even in daylight. Those who leave for work before sunrise open them before they go. Who goes to bed last closes what is still open.
- **No light behind closed shutters**: if all shutters of a room are down and **No light visible when closed** is set for the room, its lamps go off and stay off. This also works with *Move the shutters* turned off. If every room is covered in the evening, there is hardly any light to be seen; leave some rooms open (**Stays open in the evening**) or use the next option if you want light as well.
- **Closes completely**: how often a shutter is closed completely. Otherwise it stops at a random position in the range you set, for example 70 to 90 % closed. This is decided for each shutter on its own. If some light still shows, the lamps of the room stay in use. Next morning they open completely. The bedroom is closed completely at bedtime. This needs shutters that can be moved to a position; others are always closed completely.
- Garage doors, gates, doors, windows and awnings are never moved.
- **Close shutters at the earliest**: a time for each weekday before which nobody closes a shutter, not even at bedtime; also different for each [zone](#zones). **Close only after dark for this long** waits until it has really been dark for a while. If you use a [sensor for darkness](#darkness-and-hours), it can count for the shutters too.
- **Doors, windows and control**, in the panel of the room below each shutter:
  - *Stays open while this is open*: choose the contact of the terrace door or of a window. While it is open or unavailable the shutter is not closed. The log says so, and once it is closed somebody comes back and does it. If the door is opened while the app is closing the shutter, it stops. Opening always works. For a tilted window you can allow part of the way, e.g. up to 60 % closed; that needs a shutter that can be moved to a position. *Tilted* is recognised by the state or attribute `window_state` `tilted`, or by `on` of a contact that only knows on and off.
  - *Who moves it?* If an automation of yours already takes care of a shutter, the app can only tell it what is wanted and never sends a `cover` command itself, not in a live test either: by the event `home_ghosts_shutter_request`, by a toggle helper that is on while the shutter should be closed, or by a script. Event and script get `cover`, `target` (0 = closed, 100 = open) and `reason` (`morning`, `leaving`, `evening`, `bedtime`, `user` or `test`).
- The app knows nothing about storm or frost. Keep the protection of your shutters or automations running. It never closes a shutter because of heat.
- When the module is switched off, the shutters stay where they are. The preview shows the shutters even if the module is off.

## Music

A separate module. Choose a **speaker** in the panel of a room and what may be played there; then switch the module on under **Options → Modules**, also available as `input_boolean.home_ghosts_music`. It works while the main switch is on.

- **Choose music** opens a media browser like that of Home Assistant with everything your speaker offers. Tap a tile to open it and **+** to choose it: a whole playlist, an album, a single track or a radio station. Many speakers also have a search. Some, such as Alexa devices, offer no list; for these enter type and name by hand. **Listen** plays 15 seconds as a check, on the real speaker.
- When somebody comes in to stay, music starts in some of the visits, with one of the sources at random. It stops when the last person has left the room.
- **Options → Music** sets how often that happens, from which length of stay on, the volume, the quiet hours (10 pm to 7 am by default) and in how many rooms at once. Many streaming accounts only play in one place at a time.
- A speaker that is already playing something else is left alone. If you take over a speaker, change what it plays or stop it, the simulation lets go of it.
- Afterwards the volume and shuffle from before are restored. Some speakers do not tell their volume while idle; they stay at the volume of the simulation.
- One speaker per room. For several, choose their group.
- The preview shows the music but plays nothing, except in a live test.

## Automations that interfere

**Options → Automations** lists your automations with a score from 0 to 100: how likely each one is to spoil the simulation, for example "everything off at 11 pm". The reasons are shown below it.

- **Raises the score**: it switches lamps of your floor plan off, over or on, sets a scene or moves shutters or uses speakers you chose, starts by time or sun or by a lamp of the simulation, or was already seen interfering.
- **Lowers it**: it is started by a wall switch, by motion or by somebody coming home, only runs while somebody is there, has not run for a long time, or also operates a lock, alarm or the heating, which you would miss.
- From 60 on it should be off during the simulation. Nothing happens until you **switch it on in the list**, one by one or all recommended ones at once. While the simulation is running, these automations are switched off; when it ends or the app stops, they are switched on again. An automation that you had switched off yourself stays off.
- An automation that switches the simulation itself always stays on.
- **Also stop automations caught interfering** adds those that switch off a lamp the simulation needs, as soon as it happens. **Never pause this one** excludes one. Left alone are automations triggered by a wall switch or remote, since somebody is really there, and those that move shutters, since they may protect against storm.
- An automation that you switch on again yourself is left alone until the next start.
- The score is an estimate. It is read from what is stored for the automation, including groups, areas, labels, scenes, scripts and blueprints. With templates it can only guess, and automations outside of Home Assistant, for example in a Hue bridge or Node-RED, are unknown to it.
- Some lamps do not report who switched them. Then the app goes by the automation that ran a few seconds earlier and refers to this lamp.

## Real people

If somebody is there all the same, they take precedence over the ghosts.

- **In a room**: choose motion or presence sensors in its panel. While one of them reports somebody, no ghost enters the room, and its lamps, night lights and shutters are not touched. Ghosts cannot pass through it either. If a ghost happens to be inside, it leaves the light on. A few minutes after the last report (**Wait afterwards**) the room counts as free again; lamps that are still on are then switched off sooner or later like forgotten ones.
- **At home**: under **Options → Real people → Pause while at home** choose people or groups. While one of them is at home, nothing is simulated, although Ghost stays on. It is a safety net next to the conditions; zones have their own.
- **By hand**: with **Leave lamps alone that are switched on by hand** a lamp that somebody switches on during the simulation stays on until it is switched off again. The app recognises this by the change that comes neither from itself nor from an automation. Off by default.
- When the simulation ends, lamps in rooms with real people are not switched off.

The preview does not know about real people.

## Entities

The app creates everything by itself, you do not need any helpers. **Options → Entities in Home Assistant** lists them all.

| Entity | Meaning |
| --- | --- |
| `input_boolean.home_ghosts` | Main switch |
| `input_boolean.home_ghosts_shutters`, `input_boolean.home_ghosts_music` | Switches of the shutter and music modules, as soon as a room uses them |
| `input_boolean.home_ghosts_<zone>` | Switch of a [zone](#zones) |
| `binary_sensor.home_ghosts_running` | On while the simulation is running |
| `binary_sensor.home_ghosts_no_reaction` | On if a lamp does not react (see [below](#lamps-that-do-not-react)); attributes `lamps` and `names`. Only if at least one lamp has a power sensor |
| `binary_sensor.home_ghosts_lamp_check` | On if the last [lamp check](#lamp-check) found a problem |
| `sensor.home_ghosts_status` | Status as text; attribute `code`: `off`, `day`, `dark`, `window` (no lamps at this hour) or `home` (paused, somebody is at home); with zones also `zones` |
| `sensor.home_ghosts_lamps` | Number of lamps of the floor plan that are on; attributes with lamps and rooms |
| `sensor.home_ghosts_paused_automations` | Number of paused automations; attribute with their entity IDs |
| `sensor.home_ghosts_music` | What is playing where, if a room has music |
| `sensor.home_ghosts_<name>` | Room each person is in; attributes `activity` and `until` |

The sensors can be switched off there. They come from the app directly, without an integration. Therefore they cannot be renamed or assigned to an area in Home Assistant, and they are unavailable while the app is stopped.

## Lamps that do not react

Home Assistant often only knows what a lamp was told, not whether it shines. If the device of a lamp also measures **power in watts**, such as many smart plugs and relays, the app checks after switching whether the consumption rises or falls. If nothing happens, it repeats the command. If that does not help either, usually twice in a row, the lamp is listed below the floor plan, in the activity log and in `binary_sensor.home_ghosts_no_reaction`, which you can use for a notification. As soon as the lamp reacts again, the message disappears.

The sensor is found by itself, by the device or by the name. In the panel of the room you can choose another one, for example that of a plug the lamp is connected to, or switch the check off for a lamp. Sensors that only count energy in kWh are too slow for this. Some sensors report within a second, others only after an hour if the load is small. The app learns this for each lamp and waits accordingly; until it knows, it waits an hour before it reports anything. Switch it off for all lamps under **Options → Check whether lamps react**. The choice of the sensor in the panel is then hidden but kept, as the [lamp check](#lamp-check) uses it as well. Live tests are not checked.

- **Minimum consumption**: below this a lamp counts as dark, 1 W by default. Relays use about 0.4 W themselves, even if no lamp is connected. A lamp whose consumption is already known and lower is measured by its own.
- A burning lamp is watched as well: if its consumption drops, for example because somebody pulls the plug, it is reported too, after 45 seconds at the earliest.
- **Several sensors**: add more if a lamp may be connected here or there. The highest value counts.

### Lamp check

**Options → Do the lamps work? → Check lamps** switches all lamps on together, waits until they are on (25 seconds at most), measures their consumption for 5 to 10 seconds and puts everything back the way it was. This can be seen from outside. With zones each one can be checked on its own. The simulation pauses in the meantime.

| Result | Meaning |
| --- | --- |
| `ok` | On and uses power |
| `no_load` | On, but its sensor reports no power: no lamp connected, broken or switched off at the lamp |
| `does_not_switch` | Not on after 25 seconds |
| `unavailable` | Home Assistant cannot reach it. If it was switched on before, it goes off as soon as it is back |
| `not_measurable` | On; there is no power sensor, or it has not reported during the check. Not a problem |

The result is also in `binary_sensor.home_ghosts_lamp_check` (attributes `results`, `names` and `checked`). **Check automatically when switched on** runs it every time Ghost or a zone is switched on. While people at home pause the simulation, it waits until they have left. An automation or a dashboard starts it with an event, for one zone with its name in the data:

```yaml
actions:
  - event: home_ghosts_check_lamps
    event_data:
      zone: Ground floor
```

## Messages

If something does not work, the app tells you with a notification in Home Assistant. Under **Options → Messages** you can choose a `notify` service or entity instead, for example your phone or a group, or switch messages off. By default only warnings are reported; information can be added. What happens together comes in one message, and the same problem is not reported again within 6 hours; the time can be changed. A notification in Home Assistant disappears by itself once a lasting problem is over.

For your own automations there is always the event `home_ghosts_problem`, whatever is chosen, with `kind`, `severity`, `entity_id`, `name`, `room` and `message`:

| `kind` | Severity | Meaning |
| --- | --- | --- |
| `lamp_unavailable` | warning | A lamp has been unavailable for 10 minutes while the simulation is running |
| `no_reaction` | warning | A lamp [does not react](#lamps-that-do-not-react) according to its power sensor |
| `lamp_check` | warning | The [lamp check](#lamp-check) has found a problem |
| `shutter_stuck` | warning | A shutter does not move |
| `entity_unavailable` | warning | An entity the simulation depends on has been missing or unavailable for 10 minutes: conditions, sensors for darkness and presence, door contacts, … |
| `shutter_held` | info | A shutter has been waiting for half an hour because a door or window is open |
| `automation` | info | One of your automations has switched a lamp off or moved a shutter while the simulation is running |
| `stopped` | info | The app was stopped or updated while the main switch was on |

If the app itself crashes it cannot tell. *Watchdog* on its page in Home Assistant starts it again.

## Saving setups

**Options → Save setups** keeps the whole setup under a name: floor plan, people, zones and all options.

- **Load** replaces the present setup after a question. If that is not in the list yet, it is kept as *Before the last one was loaded*, so you can go back. While Ghost is on, the loaded setup counts at once. Zones that were not there before are switched on at first.
- **As a file** downloads a setup, for example before a bigger change or for another Home Assistant. The file contains the names and entities of your home, so think twice before you pass it on.
- **Import file** adds a setup to the list and changes nothing until you load it. Entities that do not exist in your home are shown as unavailable; choose others for them.
- The switches in Home Assistant, what the app has learned about power sensors, and the log are not part of a setup. The setups themselves are part of the backups of Home Assistant.

## Appearance

**Options → Appearance**: the app's own violet, a colour of your choice, or **from Home Assistant**. The latter follows the theme in the user profile of whoever is looking, including light and dark. Very pale or dark colours are strengthened as far as needed to stay readable.

**Language**: that of Home Assistant, or one of your choice: English, German, French, Spanish, Italian, Dutch. These instructions are only available in English and German.

**Animated ghosts** shows what the people are up to: cooking, reading, watching TV, sleeping. It is only for the eye and has no influence on the simulation.

The **window** in a tile shows how far each shutter of the room is down, an arrow the direction while it moves. The **speaker** beats while music is playing; point at it to see what.

**Show which lamps are on** lists their names in the tile of the room. The name of the room is left out of them. If there are more than fit, a number such as *+2* follows; make the tile larger to see all.

## How people behave

- They pick rooms by the **frequency curves**. How long they stay follows the curve for the **length of stay** at the time they come in, ± variation. **Types** holds these values for all rooms of a type; a room can have **own values** instead.
- A room with **several types** is used in each of these ways, as often and as long as its type says. Somebody may change from one to another without leaving the room. Learning cannot tell from the lamps what somebody does there; it adjusts the room as a whole and keeps the proportions.
- A curve shows, for each weekday, how often a room is used in the course of the day. Only the comparison with other rooms counts: if all curves are high, nothing changes. Twice the height means about four times as many visits. The line below the curve tells which share of moves leads to the room.
- Bedrooms, bathrooms, toilets, hallways and stairs have no curve. Hallways and stairs are used on the way to other rooms. Sleeping follows the times of the people, and they visit the bathroom after getting up, before bed and sometimes at night. A simple table sets how often they go there in between.
- **Copy to other days** transfers frequency and stay of one weekday to others.
- The countdown next to a ghost runs until it moves on, gets up or comes home. It can change, e.g. when the setup is edited.
- Times to get up, go to bed and go out are set for each weekday. A bedtime belongs to the evening of its day, even after midnight.
- **Public holidays and days off** (under **Options**): choose for each of the next days which weekday it counts as, for example Sunday for a public holiday. This applies to all people and zones, and to everything that is set for each weekday. The evening before stays as it is; if people should stay up later, change that day as well, for example to Saturday. You choose how many days the list shows. Learning always goes by the real weekday.
- Whoever goes out walks to the front door and is away until the time to come back; times vary like the others. The last one to leave checks the lights. While everyone is out, no lamp is switched.
- Lamps are only used when it is [dark outside](#darkness-and-hours). Rooms marked **No/small windows** use them all day.
- In hallways and on stairs the light goes on when passing through. Other rooms are crossed in the dark.
- When the last person leaves a room, the light goes off, unless they forget it. How often is set under **Options**, or for a single room in its panel. Later somebody comes by to switch it off. The last one to go to bed checks all lights. As long as somebody is asleep, no light is forgotten, unless you switch off **No light left on while sleeping**. There you also choose whether this applies as soon as one person is asleep or only when everybody at home is.
- Each lamp can have a **role**, set in the panel of its room. **Night light while somebody sleeps**: it goes on by itself as soon as somebody sleeps and off when nobody sleeps any more or it gets light outside. In a bedroom only those count who sleep there. Otherwise it is used like any other lamp; at 0 % it is only a night light. People still switch on the proper light when they get up at night. **May be left on while sleeping**: an exception to *No light left on while sleeping*. This lamp can be forgotten all night, as often as light is forgotten in this room, and nobody gets up for it.
- **Evening light** is another role: the lamp is on every evening from dusk until a time you set, whether somebody is there or not. It does not replace the light of the room.
- **Television light**: the lamp is on while somebody watches TV in this room. How often they do is set under **Options → Lamps**. A lamp that can be dimmed flickers a little, bluish if it has colours; how fast is set there too. Small values mean more load for the radio network. A lamp or plug that cannot be dimmed is simply on, for example the plug of the television itself; set it to 0 %. Besides, it is an ordinary lamp, used as often as the slider says; at 0 % it is only on for watching TV. Then it gets its own brightness and colour back, or, if it is off, as soon as it is switched on again.
- **Switch on dimmed**: for a lamp that can be dimmed, set a range in the panel of its room. Each time it is switched on, it gets a random brightness in between, and the colour it had last. For a television light the range only counts while it shines steadily; it flickers with a brightness of its own. After the simulation the lamp gets its old brightness back as soon as somebody switches it on, provided that it has been on without the simulation at least once since you set the range. Otherwise the app does not know what it was like, and it stays as it is.
- A lamp in the setup that is already on, or is switched on by someone else, counts as forgotten and **is switched off** too, unless you choose otherwise under [Real people](#real-people).
- If a lamp does not react, the command is repeated twice. If it does not go off even then, it is tried again after five minutes. An unavailable lamp gets no commands; once it is back, it is switched one more time if that is still needed.
- **Not always set up**: a lamp that is only there now and then, for example a floor lamp on a smart plug, can be left out *for the time being*, or take part only while an entity is on. **With a switch of its own** the app creates this switch, `input_boolean.home_ghosts_<lamp>`; it removes it when no lamp uses it any more. As an alternative choose a label under **Options → Only lamps with label**; lamps without it take no part.
- If none of the lamps of a room is there or available, nobody chooses this room as a destination. People spend their time in the others instead. Sleeping and passing through go on as usual.

Lamps without such a range come on with the brightness and colour they had last.
Existing automations (motion sensors, "everything off") keep running unless you switch them off for the simulation, see above.

## Troubleshooting

- *An area has no lamps in the list*: assign the lamp or its device to the area in Home Assistant, or choose it in the panel of the room.
- *Nobody goes into a room*: it is not connected, or its usage is set to "never".
- *The switch entity is missing*: the app needs the `input_boolean` integration, part of `default_config`. Details are in the app log.
- *Removing the app*: delete the `Home Ghosts` helpers under Settings → Devices & services → Helpers. The sensors are gone after the next restart of Home Assistant.

---

# Deutsch

## Einrichten

1. **Home Ghosts** in der Seitenleiste öffnen.
2. **Bereiche übernehmen** listet deine Home-Assistant-Bereiche auf; aus den gewählten werden Kacheln mit ihren Lampen. Auch Schalter stehen in der Liste, denn oft hängt das Deckenlicht daran; hake nur an, was eine Lampe schaltet. Weitere Räume mit **+ Raum**. Die Entf-Taste oder der Knopf im Raum-Panel löscht den ausgewählten Raum.
3. Kacheln so ziehen, dass sie deiner Wohnung ähneln. Die Ecke unten rechts ändert die Größe.
4. **Räume verbinden**: zwei benachbarte Räume antippen. Personen laufen nur entlang dieser Verbindungen. Zum Entfernen die Verbindung im Spalt zwischen den Kacheln antippen oder die Liste im Raum-Panel nutzen.
5. Raum antippen, Typ prüfen und Lampen auswählen. Ein offener oder doppelt genutzter Raum kann mehrere Typen haben, etwa Wohnzimmer und Küche. Deckenlichter hinter einem Wandschalter sind oft `switch`-Entitäten; die Suche findet sie.
6. Unter **Personen** die üblichen Zeiten einstellen.
7. Optional: die **Haustür** anlegen, platzieren und verbinden und Personen unter **Personen** rausgehen lassen (Arbeit, spontane Wege).
8. Mit der **Vorschau** das Ergebnis im Zeitraffer ansehen. Sie schaltet nichts Echtes, außer du setzt **Live**.

Änderungen werden automatisch gespeichert.

**Anordnen** legt verbundene Räume von selbst aneinander und macht Flure bei Bedarf länger. **Rückgängig** (oder Strg+Z) nimmt Änderungen am Grundriss Schritt für Schritt zurück: verschobene, vergrößerte, neue und gelöschte Räume, Verbindungen und das Anordnen. Das reicht zurück bis zum letzten Laden der Seite. Was du im Panel eines Raums geändert hast, etwa seine Lampen, bleibt.

### Ansehen und bearbeiten

Sobald es Räume gibt, öffnet sich die Seite nur zum Ansehen: der Grundriss mit den Geistern, wer wo ist, welche Lampen an sind und was passiert ist. Verschieben und zoomen lässt sich der Grundriss, aber nichts kann aus Versehen geändert werden. Nur der Schalter **Ghost** oben geht weiterhin.

**Bearbeiten** zeigt Werkzeuge, Einstellungen und Vorschau, **Fertig** blendet sie wieder aus. Das schützt vor Versehen, nicht vor anderen Leuten: Wer die Seite öffnen kann, kann auch auf **Bearbeiten** tippen.

### Geister ärgern

Mit **Manipulieren** neben **Bearbeiten** greifst du in die laufende Simulation ein. Tippe einen Raum an und schalte seine Lampen, fahre seine Rollläden oder mach Musik an, sofort und mit den echten Geräten. Die Simulation spielt mit:

- Ist ein Geist im Raum wach, bekommt er die Schuld, als hätte er es selbst getan. Er kümmert sich beim Gehen um das Licht oder vergisst es, und die Musik endet, wenn der Letzte gegangen ist. Lampen, die du ausmachst, bleiben aus, bis wieder jemand hereinkommt.
- Ist dort niemand wach, gilt es als vergessen. Später kommt jemand, macht das Licht aus und bringt die Rollläden in Ordnung; Musik endet nach einer Weile. Schlafen alle und *Beim Schlafen kein Licht vergessen* ist an, muss für ein Licht jemand aufstehen, für denselben Raum aber höchstens dreimal pro Nacht.

Die Regeln der Geister gelten auch für dich: In Räumen mit [echten Personen](#echte-personen) passiert nichts, vor einer offenen Tür fährt kein Rollladen zu, und in der Ruhezeit gibt es keine Musik. Was du eingeschaltet hast, geht am Ende der Simulation aus. Läuft eine Vorschau, wirkt **Manipulieren** nur dort (und im [Live-Test](#live-test-1) auf die echten Geräte).

### Mehrere Stockwerke

Jedes Stockwerk ist eine eigene Skizze. **+ Treppe** legt die Treppe des nächsten Stockwerks neben deinen Plan; verbinde die Räume dieses Stockwerks mit ihr. Treppen werden wie ein Flur benutzt. Von der Treppe eines Stockwerks zur nächsten kommen Personen ohne gezeichnete Linie, allein über die Nummer des Stockwerks (0 ist das Erdgeschoss, −1 der Keller). Am Titel ziehst du ein ganzes Stockwerk. Bei mehreren Treppenhäusern gib den Treppen, die zusammengehören, denselben Namen.

Sind deine Bereiche in Home Assistant Stockwerken zugeordnet, legt **Bereiche übernehmen** jedes Stockwerk für sich an und gibt einem Bereich namens *Treppe* sein Stockwerk.

### Zonen

Für ein Haus mit mehreren Wohnungen, oder wenn ein Teil bewohnt bleibt, teilt **Optionen → Zonen → In Zonen aufteilen** den Grundriss auf. Wähle danach die Räume jeder Zone und unter **Personen**, wo jede Person wohnt.

- Jede Zone hat einen eigenen Schalter, `input_boolean.home_ghosts_<zone>`. Die App legt ihn an und entfernt ihn zusammen mit der Zone. Der Hauptschalter bleibt über allem: In einer Zone passiert nur etwas, solange beide an sind. Eine ausgeschaltete Zone wird überhaupt nicht angerührt.
- Ein Raum kann zu mehreren Zonen gehören, zum Beispiel Treppenhaus oder Haustür. Er wird gemeinsam genutzt: Sein Licht geht aus, wenn die letzte Person aller laufenden Zonen gegangen ist. Er macht mit, sobald eine seiner Zonen läuft.
- Personen bleiben in ihrer Zone und in gemeinsamen Räumen. Unter **Personen → Darf besuchen** kannst du jemanden ab und zu in andere Zonen gehen lassen, solange diese auch simuliert werden.
- **Zone automatisch schalten** bietet dieselben Bedingungen wie der Hauptschalter, aber nur für diese Zone. Beispiel: Der Hauptschalter ist immer an, und jede Wohnung richtet sich nach ihren eigenen Bewohnern.
- Lampen, Rollläden und Musik lassen sich je Zone weglassen.
- Ob alle schlafen oder der Letzte geht, wird je Zone entschieden. Automationen, die nur eine ausgeschaltete Zone betreffen, werden nicht pausiert. Ein Live-Test bewegt nur Geräte eingeschalteter Zonen.
- **Dunkelheit und Zeiten dieser Zone**: Eine Zone richtet sich nach demselben [Helligkeitssensor und denselben Zeiten](#dunkelheit-und-zeiten) wie das ganze Zuhause oder hat eigene.
- *Aus dem Alltag lernen* betrachtet eine Zone nach der anderen.

## Aus dem Alltag lernen

Der Knopf unter **Typen** und **Personen** erzeugt die Werte aus der Vergangenheit, statt sie zu schätzen.

1. Zuerst Räume, Verbindungen, Lampen und Personen einrichten. Sie legen fest, welche Lampe wohin gehört und welche Wege möglich sind.
2. Einen Zeitraum mit normalem Alltag wählen. Wer mag, ordnet jeder Person eine `person`-Entität zu; dann werden auch Abwesenheiten erkannt.
3. Ergebnis ansehen: Je Raum wird das echte Licht mit der Simulation verglichen. Auswählen, was übernommen wird.

So funktioniert es: Licht brennt auch in leeren Räumen, und tagsüber braucht es niemand. Deshalb zählt die App nicht einfach Lampen. Sie ermittelt für jede Minute die wahrscheinlichsten Wege der Personen durch eure Räume und leitet daraus die Werte ab. Danach vergleicht sie das Licht mit der Simulation und passt an, wie oft es anbleibt. Alles bleibt auf deinem System.

- **Wie weit zurück?** Home Assistant behält standardmäßig 10 Tage. Mehr geht über `recorder: purge_keep_days` in der `configuration.yaml` (Beispiel im englischen Teil) und braucht mehr Speicher. Zwei bis vier Wochen sind eine gute Grundlage.
- Lampen, die an vielen Tagen zur gleichen Zeit schalten (Uhr oder Sonne), gelten als Zeitschaltung, mehrere Räume innerhalb von Sekunden als Szene. Beides zählt nicht als Anwesenheit. Tage, an denen niemand da war, und Zeiten mit laufender Simulation werden übersprungen.
- Der Winter verrät mehr als der Sommer. Wo Lampen nichts aussagen, tagsüber oder in Räumen ohne Lampen, bleiben die bisherigen Werte.
- Für dimmbare Lampen schlägt die App auch den Bereich für **Gedimmt einschalten** vor: wie hell sie die meiste Zeit waren, ohne das dunkelste und das hellste Zehntel. Home Assistant merkt sich die Helligkeit nicht im Verlauf, deshalb schreibt die App sie selbst mit, mit einem Blick alle 30 Sekunden, solange weder Simulation noch Test läuft. Über die Zeit, bevor du die App (oder Version 0.27.1) installiert und die Lampe eingerichtet hast, ist deshalb nichts bekannt, egal wie weit der übrige Verlauf zurückreicht. **Warte zwei bis vier Wochen Alltag ohne Simulation ab und lerne dann noch einmal**; soll alles andere bleiben, kreuze dabei nur *Helligkeit dimmbarer Lampen* an. Eine Lampe muss insgesamt mindestens eine Stunde und dreimal an gewesen sein. Gespeichert werden je Tag und Lampe nur die Sekunden je Prozentwert und wie oft sie eingeschaltet wurde, keine Uhrzeiten: bei zehn Lampen etwa 1 KB am Tag. Nach 183 Tagen verschwindet es von selbst; **Aufzeichnung löschen** unten im Fenster entfernt es sofort. Eine Lampe, die immer etwa voll leuchtete, bekommt keinen, und eine, über die noch zu wenig bekannt ist, behält deine Einstellung.
- Wer wer ist, kann die App ohne `person`-Entität nicht wissen. Bei mehreren Personen geht im Ergebnis zuerst ins Bett, wer es auch in deiner Einrichtung tut.
- **Werte von vorher wiederherstellen** im selben Fenster macht es rückgängig. Räume und Lampen, die du seitdem geändert hast, bleiben.

## Einschalten

Der Schalter oben ist die Entität `input_boolean.home_ghosts`. Die App legt sie beim ersten Start an.

**Von selbst**: Unter **Optionen → Ghost automatisch schalten** folgt der Schalter anderen Entitäten aus Home Assistant. **Alle sind weg** trägt für den Anfang alle deine Personen ein.

- Jede Bedingung vergleicht den Zustand einer Entität: *ist*, *ist nicht*, *ist über* oder *ist unter*, auf Wunsch erst, wenn sie einige Minuten erfüllt ist.
- Eine Gruppe verknüpft ihre Bedingungen: **alle** (UND), **mindestens eine** (ODER) oder **keine davon** (NICHT). Gruppen können weitere Gruppen enthalten, zum Beispiel: alle sind weg UND (Urlaubs-Helfer ist an ODER Alarmanlage ist scharf).
- Die Haken zeigen, was gerade erfüllt ist. So kannst du alles prüfen, bevor du **Diesen Bedingungen folgen** ankreuzt.
- Ghost wird nur geschaltet, wenn sich das Ergebnis ändert. Schaltest du zwischendurch von Hand, gilt das bis dahin.
- Ist eine Entität nicht verfügbar und das Ergebnis hängt davon ab, bleibt Ghost, wie er ist.

**Mit eigener Automation**: Ein Beispiel steht oben im englischen Teil.

Beim Ausschalten gehen alle Lampen aus, die die Simulation eingeschaltet hatte. Andere Lampen bleiben unberührt.

Das ist der Hauptschalter für alles. Was mitmacht, wählst du unter **Optionen → Module**: Lampen, Rollläden und Musik.

## Live-Test

Ist **Live** gesetzt, folgen deine echten Geräte der Vorschau in ihrem Tempo. Das geht auch, während die Vorschau schon läuft.

- Es machen nur die eingeschalteten Module mit. Läuft die Simulation, pausiert sie so lange.
- Danach werden Lampen und Rollläden so zurückgestellt, wie sie vor dem Test waren, auch nach einem Absturz. Der Test endet mit **Vorschau beenden** oder eine Minute, nachdem die Seite geschlossen wurde.
- Bei hohem Tempo schaltet eine Lampe höchstens alle zwei Sekunden, damit Bridges nicht überlastet werden; sehr kurze Besuche können dadurch ausfallen. Rollläden brauchen ihre Zeit, wähle für sie ein niedriges Tempo. Ein Lautsprecher startet nach drei Sekunden.
- Musik bleibt in der Ruhezeit still. Dafür zählt die echte Uhrzeit, nicht die der Vorschau.
- *Aus dem Alltag lernen* überspringt die Zeiten von Live-Tests.

## Dunkelheit und Zeiten

- **Wann ist es dunkel?** Normalerweise entscheidet der Stand der Sonne, mit dem Winkel darunter. Du kannst stattdessen einen Sensor wählen: einen Helligkeitssensor mit Grenzwert, einen `binary_sensor` oder jede andere Entität mit dem Zustand, der dunkel bedeutet. Der Sonnenstand zählt dann nicht. Ein neuer Wert muss 5 Minuten anhalten. Solange der Sensor nicht verfügbar ist, und in der Vorschau, entscheidet doch die Sonne.
- **Lampen dürfen an sein**, immer wenn es dunkel ist, oder **nur zu bestimmten Zeiten**, zum Beispiel von 16:30 bis 23:30 Uhr, je Wochentag. Außerhalb bleiben alle Lampen aus, egal wer wach ist. Was am Ende noch brennt, geht in etwa drei Minuten nach und nach aus, auch vergessene Lampen und Nachtlichter.
- Beides steht unter **Optionen → Lampen**. Jede [Zone](#zonen) kann eigene Werte haben. In einem Raum mehrerer Zonen dürfen Lampen an sein, sobald eine davon es erlaubt.

## Rollläden

Ein eigenes Modul. Wähle im Raum-Panel die Rollläden eines Raums aus und schalte das Modul dann unter **Optionen → Module** ein; sein Schalter ist auch `input_boolean.home_ghosts_shutters`. Es arbeitet, solange der Hauptschalter an ist, mit oder ohne Lampen.

- **Rollläden fahren**: Morgens öffnen Personen sie, sobald sie auf sind und es hell ist, abends schließen sie sie, jeder Raum zu einem zufälligen Zeitpunkt. Dafür läuft jemand hin. Wer ins Bett geht, schließt das Schlafzimmer auch bei Tageslicht. Wer vor Sonnenaufgang zur Arbeit geht, öffnet sie vorher. Wer zuletzt ins Bett geht, schließt, was noch offen ist.
- **Kein Licht hinter geschlossenen Rollläden**: Sind alle Rollläden eines Raums unten und ist im Raum **Geschlossen dringt kein Licht nach außen** gesetzt, gehen seine Lampen aus und bleiben aus. Das geht auch ohne *Rollläden fahren*. Sind abends alle Räume abgedunkelt, sieht man kaum noch Licht; soll beides zu sehen sein, lass einige Räume offen (**Bleibt abends offen**) oder nutze die nächste Option.
- **Fährt ganz zu**: So oft fährt ein Rollladen ganz zu. Sonst hält er an einer zufälligen Position im eingestellten Bereich an, zum Beispiel 70 bis 90 % geschlossen. Das wird für jeden Rollladen einzeln entschieden. Ist noch etwas Licht zu sehen, werden die Lampen des Raums weiter benutzt. Am nächsten Morgen öffnen sie ganz. Das Schlafzimmer wird zur Schlafenszeit ganz geschlossen. Dafür müssen die Rollläden eine Position anfahren können; andere schließen immer ganz.
- Garagentore, Tore, Türen, Fenster und Markisen werden nie bewegt.
- **Rollläden frühestens schließen**: eine Uhrzeit je Wochentag, vor der niemand einen Rollladen schließt, auch nicht zur Schlafenszeit; je [Zone](#zonen) auch verschieden. **Erst schließen, wenn es so lange dunkel ist** wartet, bis es wirklich eine Weile dunkel war. Nutzt du einen [Sensor für Dunkelheit](#dunkelheit-und-zeiten), kann er auch für die Rollläden gelten.
- **Türen, Fenster und Steuerung**, im Raum-Panel unter jedem Rollladen:
  - *Bleibt offen, solange offen ist*: Wähle den Kontakt der Terrassentür oder eines Fensters. Ist er offen oder nicht verfügbar, wird der Rollladen nicht geschlossen. Das steht im Verlauf, und sobald zu ist, kommt jemand zurück und holt es nach. Geht die Tür auf, während die App den Rollladen schließt, hält er an. Öffnen geht immer. Für ein gekipptes Fenster kannst du einen Teil des Wegs erlauben, z. B. bis 60 % geschlossen; dafür muss der Rollladen eine Position anfahren können. *Gekippt* erkennt die App am Zustand oder Attribut `window_state` `tilted` oder am `on` eines Kontakts, der nur an und aus kennt.
  - *Wer bewegt ihn?* Kümmert sich schon eine Automation von dir um einen Rollladen, kann die App ihr nur sagen, was gewünscht ist, und schickt selbst nie einen `cover`-Befehl, auch nicht im Live-Test: über das Ereignis `home_ghosts_shutter_request`, über einen Schalter-Helfer, der an ist, solange der Rollladen zu sein soll, oder über ein Skript. Ereignis und Skript bekommen `cover`, `target` (0 = zu, 100 = offen) und `reason` (`morning`, `leaving`, `evening`, `bedtime`, `user` oder `test`).
- Von Sturm oder Frost weiß die App nichts. Lass den Schutz deiner Rollläden oder Automationen laufen. Wegen Hitze schließt sie nie einen Rollladen.
- Beim Ausschalten bleiben die Rollläden, wie sie sind. Die Vorschau zeigt sie auch bei ausgeschaltetem Modul.

## Musik

Ein eigenes Modul. Wähle im Raum-Panel einen **Lautsprecher** und was dort laufen darf; schalte das Modul dann unter **Optionen → Module** ein, auch als `input_boolean.home_ghosts_music`. Es arbeitet, solange der Hauptschalter an ist.

- **Musik auswählen** öffnet einen Medienbrowser wie in Home Assistant mit allem, was dein Lautsprecher anbietet. Ein Tipp auf eine Kachel öffnet sie, **+** wählt sie aus: eine ganze Playlist, ein Album, einen einzelnen Titel oder einen Radiosender. Viele Lautsprecher haben auch eine Suche. Manche, etwa Alexa-Geräte, bieten keine Liste; dort Art und Name von Hand eingeben. **Anhören** spielt zur Probe 15 Sekunden auf dem echten Lautsprecher.
- Kommt jemand herein, um zu bleiben, läuft bei einem Teil der Besuche Musik, zufällig aus den Quellen gewählt. Sie endet, wenn die letzte Person den Raum verlassen hat.
- **Optionen → Musik** legt fest, wie oft das passiert, ab welcher Aufenthaltsdauer, wie laut, wann Ruhe ist (standardmäßig 22 bis 7 Uhr) und in wie vielen Räumen gleichzeitig. Viele Streaming-Konten spielen nur an einem Ort zur selben Zeit.
- Ein Lautsprecher, auf dem schon etwas anderes läuft, bleibt in Ruhe. Übernimmst du einen Lautsprecher, wechselst die Musik oder stoppst sie, lässt die Simulation ihn los.
- Danach werden Lautstärke und Zufallswiedergabe von vorher wiederhergestellt. Manche Lautsprecher nennen ihre Lautstärke im Ruhezustand nicht; sie bleiben auf der Lautstärke der Simulation.
- Ein Lautsprecher je Raum. Für mehrere wähle deren Gruppe.
- Die Vorschau zeigt die Musik, spielt aber nichts ab, außer im Live-Test.

## Störende Automationen

**Optionen → Automationen** zeigt deine Automationen mit einem Score von 0 bis 100: wie wahrscheinlich jede die Simulation stört, zum Beispiel „Alles aus um 23 Uhr“. Darunter stehen die Gründe.

- **Erhöht den Score**: Sie schaltet Lampen deines Grundrisses aus, um oder ein, stellt eine Szene, fährt ausgewählte Rollläden oder benutzt ausgewählte Lautsprecher, startet nach Uhrzeit, Sonne oder durch eine Lampe der Simulation, oder sie hat schon einmal gestört.
- **Senkt ihn**: Sie wird per Wandschalter, durch Bewegung oder Ankunft ausgelöst, läuft nur, wenn jemand da ist, lief lange nicht oder bedient auch Schloss, Alarm oder Heizung, was dir dann fehlen würde.
- Ab 60 sollte sie während der Simulation aus sein. Es passiert nichts, bis du sie **in der Liste einschaltest**, einzeln oder alle empfohlenen auf einmal. Während die Simulation läuft, sind diese Automationen ausgeschaltet; endet sie oder stoppt die App, werden sie wieder eingeschaltet. Was du selbst ausgeschaltet hattest, bleibt aus.
- Eine Automation, die die Simulation selbst schaltet, bleibt immer an.
- **Auch auf frischer Tat ertappte unterbinden** nimmt solche dazu, die eine benötigte Lampe ausschalten, sobald das passiert. **Diese nie pausieren** nimmt eine aus. In Ruhe bleiben vom Wandschalter oder einer Fernbedienung ausgelöste, denn dann ist wirklich jemand da, und solche, die Rollläden fahren, denn sie könnten vor Sturm schützen.
- Schaltest du eine pausierte Automation selbst wieder ein, bleibt sie bis zum nächsten Start in Ruhe.
- Der Score ist eine Schätzung. Er stammt aus dem, was für die Automation gespeichert ist, einschließlich Gruppen, Bereichen, Labels, Szenen, Skripten und Blueprints. Bei Templates kann er nur raten, und Automationen außerhalb von Home Assistant, etwa in der Hue-Bridge oder Node-RED, kennt er nicht.
- Manche Lampen melden nicht, wer sie geschaltet hat. Dann richtet sich die App nach der Automation, die wenige Sekunden vorher lief und diese Lampe benutzt.

## Echte Personen

Ist doch jemand da, geht das den Ghosts vor.

- **In einem Raum**: Wähle im Raum-Panel Bewegungs- oder Präsenzmelder. Solange einer davon jemanden meldet, betritt kein Ghost den Raum, und seine Lampen, Nachtlichter und Rollläden werden nicht angefasst. Ghosts können dann auch nicht hindurchgehen. Ist gerade ein Ghost darin, lässt er das Licht an. Einige Minuten nach der letzten Meldung (**Danach noch warten**) gilt der Raum wieder als frei; brennende Lampen gehen dann früher oder später aus wie vergessene.
- **Zu Hause**: Unter **Optionen → Echte Personen → Pausieren, solange zu Hause** wählst du Personen oder Gruppen. Solange eine davon zu Hause ist, wird nichts simuliert, obwohl Ghost eingeschaltet bleibt. Das ist eine Absicherung neben den Bedingungen; Zonen haben ihre eigene.
- **Von Hand**: Mit **Von Hand eingeschaltete Lampen in Ruhe lassen** bleibt eine Lampe, die jemand während der Simulation einschaltet, an, bis sie wieder ausgeschaltet wird. Die App erkennt das daran, dass die Änderung weder von ihr selbst noch von einer Automation kommt. Standardmäßig aus.
- Endet die Simulation, werden Lampen in Räumen mit echten Personen nicht ausgeschaltet.

Die Vorschau weiß nichts von echten Personen.

## Entitäten

Die App legt alles selbst an, du brauchst keine Helfer zu erstellen. **Optionen → Entitäten in Home Assistant** führt alle auf.

| Entität | Bedeutung |
| --- | --- |
| `input_boolean.home_ghosts` | Hauptschalter |
| `input_boolean.home_ghosts_shutters`, `input_boolean.home_ghosts_music` | Schalter der Module Rollläden und Musik, sobald ein Raum sie nutzt |
| `input_boolean.home_ghosts_<zone>` | Schalter einer [Zone](#zonen) |
| `binary_sensor.home_ghosts_running` | An, solange die Simulation läuft |
| `binary_sensor.home_ghosts_no_reaction` | An, wenn eine Lampe nicht reagiert (siehe [unten](#lampen-die-nicht-reagieren)); Attribute `lamps` und `names`. Nur, wenn mindestens eine Lampe einen Leistungssensor hat |
| `binary_sensor.home_ghosts_lamp_check` | An, wenn der letzte [Lampentest](#lampentest) ein Problem gefunden hat |
| `sensor.home_ghosts_status` | Status als Text; Attribut `code`: `off`, `day`, `dark`, `window` (Lampen haben gerade Pause) oder `home` (pausiert, jemand ist zu Hause); mit Zonen auch `zones` |
| `sensor.home_ghosts_lamps` | Anzahl brennender Lampen aus dem Grundriss; Lampen und Räume als Attribute |
| `sensor.home_ghosts_paused_automations` | Anzahl pausierter Automationen; Entitäts-IDs als Attribut |
| `sensor.home_ghosts_music` | Was wo läuft, falls ein Raum Musik hat |
| `sensor.home_ghosts_<name>` | Raum, in dem die Person gerade ist; Attribute `activity` und `until` |

Die Sensoren lassen sich dort abschalten. Sie kommen direkt von der App, ohne Integration. Deshalb kannst du sie in Home Assistant nicht umbenennen oder einem Bereich zuordnen, und bei gestoppter App sind sie nicht verfügbar.

## Lampen, die nicht reagieren

Home Assistant weiß oft nur, was einer Lampe befohlen wurde, nicht, ob sie leuchtet. Misst das Gerät einer Lampe auch die **Leistung in Watt**, wie viele Zwischenstecker und Relais, prüft die App nach dem Schalten, ob der Verbrauch steigt oder fällt. Tut sich nichts, wiederholt sie den Befehl. Hilft auch das meist zweimal hintereinander nicht, steht die Lampe unter dem Grundriss, im Verlauf und in `binary_sensor.home_ghosts_no_reaction`, das du für eine Benachrichtigung nutzen kannst. Sobald die Lampe wieder reagiert, verschwindet die Meldung.

Der Sensor wird von selbst gefunden, über das Gerät oder den Namen. Im Raum-Panel kannst du einen anderen wählen, zum Beispiel den eines Zwischensteckers, an dem die Lampe hängt, oder die Prüfung für eine Lampe abschalten. Sensoren, die nur Energie in kWh zählen, sind dafür zu träge. Manche Sensoren melden sich innerhalb einer Sekunde, andere bei kleiner Last erst nach einer Stunde. Die App lernt das je Lampe und wartet entsprechend; bis sie es weiß, wartet sie eine Stunde, bevor sie etwas meldet. Für alle Lampen abschalten kannst du es unter **Optionen → Prüfen, ob Lampen reagieren**. Die Auswahl des Sensors im Raum-Panel ist dann ausgeblendet, bleibt aber gespeichert, weil auch der [Lampentest](#lampentest) sie nutzt. Beim Live-Test wird nicht geprüft.

- **Mindestverbrauch**: Darunter gilt eine Lampe als dunkel, standardmäßig 1 W. Relais brauchen selbst etwa 0,4 W, auch wenn gar keine Lampe daran hängt. Eine Lampe, deren Verbrauch schon bekannt und kleiner ist, wird an ihrem eigenen gemessen.
- Auch eine brennende Lampe wird beobachtet: Sinkt ihr Verbrauch, etwa weil jemand den Stecker zieht, wird sie ebenfalls gemeldet, frühestens nach 45 Sekunden.
- **Mehrere Sensoren**: Füge weitere hinzu, wenn eine Lampe mal hier und mal dort angeschlossen ist. Es zählt der höchste Wert.

### Lampentest

**Optionen → Funktionieren die Lampen? → Lampen testen** schaltet alle Lampen gemeinsam ein, wartet, bis sie an sind (höchstens 25 Sekunden), misst 5 bis 10 Sekunden ihren Verbrauch und stellt alles wieder so her, wie es war. Das ist von außen zu sehen. Mit Zonen lässt sich jede für sich testen. Die Simulation pausiert so lange.

| Ergebnis | Bedeutung |
| --- | --- |
| `ok` | An und verbraucht Strom |
| `no_load` | An, aber ihr Sensor meldet keinen Verbrauch: keine Lampe angeschlossen, defekt oder an der Lampe ausgeschaltet |
| `does_not_switch` | Nach 25 Sekunden nicht an |
| `unavailable` | Home Assistant erreicht sie nicht. War sie schon eingeschaltet, geht sie aus, sobald sie wieder da ist |
| `not_measurable` | An; es gibt keinen Leistungssensor, oder er hat sich während des Tests nicht gemeldet. Kein Problem |

Das Ergebnis steht auch in `binary_sensor.home_ghosts_lamp_check` (Attribute `results`, `names` und `checked`). **Beim Einschalten automatisch testen** startet ihn jedes Mal, wenn Ghost oder eine Zone eingeschaltet wird. Solange Personen zu Hause die Simulation pausieren, wartet er, bis sie weg sind. Eine Automation oder ein Dashboard startet ihn mit dem Ereignis `home_ghosts_check_lamps`, für eine einzelne Zone mit `zone: <Name>` in den Daten (Beispiel im englischen Teil).

## Meldungen

Klappt etwas nicht, sagt es dir die App mit einer Benachrichtigung in Home Assistant. Unter **Optionen → Meldungen** kannst du stattdessen einen `notify`-Dienst oder eine `notify`-Entität wählen, zum Beispiel dein Handy oder eine Gruppe, oder Meldungen abschalten. Normalerweise werden nur Warnungen gemeldet, Hinweise lassen sich dazunehmen. Was zusammen auftritt, kommt in einer Meldung, und dasselbe Problem wird 6 Stunden lang nicht noch einmal gemeldet; die Zeit ist einstellbar. Eine Benachrichtigung in Home Assistant verschwindet von selbst, sobald ein anhaltendes Problem vorbei ist.

Für eigene Automationen gibt es, egal was gewählt ist, immer das Ereignis `home_ghosts_problem` mit `kind`, `severity`, `entity_id`, `name`, `room` und `message`:

| `kind` | Stufe | Bedeutung |
| --- | --- | --- |
| `lamp_unavailable` | warning | Eine Lampe ist seit 10 Minuten nicht erreichbar, während die Simulation läuft |
| `no_reaction` | warning | Eine Lampe [reagiert nicht](#lampen-die-nicht-reagieren), sagt ihr Leistungssensor |
| `lamp_check` | warning | Der [Lampentest](#lampentest) hat ein Problem gefunden |
| `shutter_stuck` | warning | Ein Rollladen bewegt sich nicht |
| `entity_unavailable` | warning | Eine Entität, von der die Simulation abhängt, fehlt seit 10 Minuten oder ist nicht verfügbar: Bedingungen, Sensoren für Dunkelheit und Anwesenheit, Türkontakte … |
| `shutter_held` | info | Ein Rollladen wartet seit einer halben Stunde, weil eine Tür oder ein Fenster offen ist |
| `automation` | info | Eine deiner Automationen hat bei laufender Simulation eine Lampe ausgeschaltet oder einen Rollladen bewegt |
| `stopped` | info | Die App wurde bei eingeschaltetem Hauptschalter gestoppt oder aktualisiert |

Stürzt die App selbst ab, kann sie nichts melden. *Watchdog* auf ihrer Seite in Home Assistant startet sie wieder.

## Einrichtungen sichern

**Optionen → Einrichtungen sichern** hebt die ganze Einrichtung unter einem Namen auf: Grundriss, Personen, Zonen und alle Optionen.

- **Laden** ersetzt nach einer Rückfrage die jetzige Einrichtung. Steht diese noch nicht in der Liste, bleibt sie als *Stand vor dem letzten Laden* erhalten, damit du zurück kannst. Ist Ghost an, gilt die geladene Einrichtung sofort. Zonen, die es vorher nicht gab, sind zunächst eingeschaltet.
- **Als Datei** lädt eine Einrichtung herunter, zum Beispiel vor einem größeren Umbau oder für ein anderes Home Assistant. Die Datei enthält Namen und Entitäten deines Zuhauses, überlege also, wem du sie gibst.
- **Datei importieren** legt eine Einrichtung in die Liste und ändert nichts, bis du sie lädst. Entitäten, die es bei dir nicht gibt, erscheinen als nicht verfügbar; wähle dafür andere.
- Die Schalter in Home Assistant, Gelerntes über Leistungssensoren und der Verlauf gehören nicht dazu. Die Einrichtungen selbst sind in den Backups von Home Assistant enthalten.

## Darstellung

**Optionen → Darstellung**: das Violett der App, eine eigene Farbe oder **aus Home Assistant**. Letzteres folgt dem Theme im Benutzerprofil dessen, der gerade schaut, auch hell und dunkel. Sehr blasse oder dunkle Farben werden so weit verstärkt, dass alles lesbar bleibt.

**Sprache**: die von Home Assistant oder eine deiner Wahl: Deutsch, Englisch, Französisch, Spanisch, Italienisch, Niederländisch. Diese Anleitung gibt es nur auf Deutsch und Englisch.

**Animierte Geister** zeigt, was die Personen gerade tun: kochen, lesen, fernsehen, schlafen. Das ist nur fürs Auge und hat keinen Einfluss auf die Simulation.

Das **Fenster** in einer Kachel zeigt, wie weit jeder Rollladen des Raums unten ist, ein Pfeil die Richtung während der Fahrt. Der **Lautsprecher** wippt, solange Musik läuft; zeig darauf, um zu sehen, welche.

**Brennende Lampen anzeigen** listet ihre Namen in der Kachel des Raums auf. Der Raumname wird dabei weggelassen. Passen nicht alle hinein, folgt eine Zahl wie *+2*; zieh die Kachel größer, um alle zu sehen.

## So verhalten sich die Personen

- Sie wählen Räume nach den **Häufigkeitskurven**. Wie lange sie bleiben, folgt der Kurve für die **Aufenthaltsdauer** zur Uhrzeit des Hereinkommens, ± Schwankung. Unter **Typen** stehen diese Werte für alle Räume eines Typs; ein Raum kann stattdessen **eigene Werte** haben.
- Ein Raum mit **mehreren Typen** wird auf jede dieser Arten genutzt, so oft und so lange, wie es der Typ vorgibt. Man kann auch von einer zur anderen wechseln, ohne den Raum zu verlassen. Was jemand dort tut, verraten die Lampen beim Lernen nicht; angepasst wird der Raum als Ganzes, die Anteile bleiben.
- Eine Kurve zeigt je Wochentag, wie oft ein Raum im Tagesverlauf genutzt wird. Es zählt nur der Vergleich mit anderen Räumen: Sind alle Kurven hoch, ändert sich nichts. Doppelte Höhe heißt etwa viermal so viele Besuche. Die Zeile unter der Kurve nennt den Anteil der Raumwechsel, die hierher führen.
- Schlafzimmer, Bad, WC, Flure und Treppen haben keine Kurve. Flure und Treppen werden auf dem Weg in andere Räume benutzt. Geschlafen wird nach den Zeiten der Personen; ins Bad geht es nach dem Aufstehen, vor dem Schlafengehen und manchmal nachts. Eine einfache Tabelle legt fest, wie oft sie zwischendurch genutzt werden.
- **Auf andere Tage kopieren** überträgt Häufigkeit und Aufenthalt eines Wochentags auf andere.
- Der Countdown neben einem Geist läuft, bis er weitergeht, aufsteht oder nach Hause kommt. Er kann sich ändern, z. B. wenn die Einrichtung bearbeitet wird.
- Aufstehen, Bettzeit und Außer-Haus-Zeiten gelten je Wochentag. Die Bettzeit gehört zum Abend ihres Tages, auch nach Mitternacht.
- **Feiertage und freie Tage** (unter **Optionen**): Wähle für jeden der nächsten Tage, als welcher Wochentag er zählt, zum Beispiel ein Feiertag als Sonntag. Das gilt für alle Personen und Zonen und für alles, was je Wochentag eingestellt ist. Der Abend davor bleibt, wie er ist; soll es dann später werden, stelle auch diesen Tag um, zum Beispiel auf Samstag. Wie viele Tage die Liste zeigt, bestimmst du. Das Lernen richtet sich immer nach dem echten Wochentag.
- Wer rausgeht, läuft zur Haustür und ist bis zur Rückkehr weg; die Zeiten schwanken wie die übrigen. Wer zuletzt geht, kontrolliert die Lichter. Solange alle weg sind, wird keine Lampe geschaltet.
- Lampen werden nur benutzt, wenn es [draußen dunkel](#dunkelheit-und-zeiten) ist. Räume mit **Keine/kleine Fenster** nutzen sie ganztags.
- In Flur und Treppe geht das Licht beim Durchgehen an. Andere Räume werden im Dunkeln durchquert.
- Verlässt die letzte Person einen Raum, geht das Licht aus, außer sie vergisst es. Wie oft, steht unter **Optionen** oder für einzelne Räume im Raum-Panel. Später kommt jemand vorbei und macht es aus. Wer zuletzt ins Bett geht, kontrolliert alle Lichter. Solange jemand schläft, wird kein Licht vergessen, außer du schaltest **Beim Schlafen kein Licht vergessen** aus. Dort wählst du auch, ob das gilt, sobald einer schläft, oder erst, wenn alle schlafen, die zu Hause sind.
- Jede Lampe kann eine **Aufgabe** haben, einstellbar im Raum-Panel. **Nachtlicht, solange jemand schläft**: Sie geht von selbst an, sobald jemand schläft, und aus, wenn niemand mehr schläft oder es draußen hell wird. Im Schlafzimmer zählen nur die Personen, die dort schlafen. Sonst wird sie benutzt wie jede andere Lampe; bei 0 % ist sie nur Nachtlicht. Wer nachts aufsteht, macht trotzdem das normale Licht an. **Darf beim Schlafen anbleiben**: eine Ausnahme von *Beim Schlafen kein Licht vergessen*. Diese Lampe kann die ganze Nacht vergessen werden, so oft wie in diesem Raum Licht vergessen wird, und niemand steht dafür auf.
- **Dauerlicht am Abend** ist eine weitere Aufgabe: Die Lampe brennt jeden Abend, sobald es dunkel ist, bis zu einer eingestellten Zeit, egal ob jemand da ist. Das Licht des Raums ersetzt sie nicht.
- **Fernsehlicht**: Die Lampe ist an, solange jemand in diesem Raum fernsieht. Wie oft das passiert, steht unter **Optionen → Lampen**. Eine dimmbare Lampe flackert dabei leicht, bläulich, wenn sie Farben kann; wie schnell, steht ebenfalls dort. Kleine Werte belasten das Funknetz stärker. Eine Lampe oder Steckdose, die sich nicht dimmen lässt, ist einfach an, zum Beispiel die Steckdose des Fernsehers selbst; stell sie auf 0 %. Daneben ist sie eine normale Lampe, so oft genutzt, wie der Schieberegler angibt; bei 0 % leuchtet sie nur beim Fernsehen. Nach dem Flackern bekommt sie ihre eigene Helligkeit und Farbe zurück, oder, falls sie aus ist, sobald sie wieder angeht.
- **Gedimmt einschalten**: Für eine dimmbare Lampe stellst du im Raum-Panel einen Bereich ein. Bei jedem Einschalten bekommt sie eine zufällige Helligkeit dazwischen, in der zuletzt benutzten Farbe. Bei einem Fernsehlicht gilt der Bereich nur, solange es ruhig leuchtet; beim Flackern hat es eine eigene Helligkeit. Nach der Simulation bekommt die Lampe ihre alte Helligkeit zurück, sobald sie jemand einschaltet, sofern sie seit dem Einstellen des Bereichs mindestens einmal ohne Simulation an war. Sonst weiß die App nicht, wie sie vorher war, und sie bleibt, wie sie ist.
- Eine ausgewählte Lampe, die schon brennt oder von jemand anderem eingeschaltet wird, gilt als vergessen und **wird ebenfalls ausgeschaltet**, außer du stellst es unter [Echte Personen](#echte-personen) anders ein.
- Reagiert eine Lampe nicht, wird der Befehl zweimal wiederholt. Geht sie auch dann nicht aus, versucht die App es nach fünf Minuten erneut. Eine nicht verfügbare Lampe bekommt keine Befehle; ist sie wieder da, wird sie noch einmal geschaltet, falls das dann noch nötig ist.
- **Steht nicht immer da**: Eine Lampe, die es nur zeitweise gibt, zum Beispiel eine Stehlampe an einem Zwischenstecker, kann *zurzeit nicht* mitmachen oder nur, solange eine Entität an ist. **Mit eigenem Schalter** legt die App diesen Schalter an, `input_boolean.home_ghosts_<lampe>`, und entfernt ihn, wenn keine Lampe ihn mehr nutzt. Alternativ wählst du unter **Optionen → Nur Lampen mit Label** ein Label; Lampen ohne es machen nicht mit.
- Ist von den Lampen eines Raums keine da oder verfügbar, sucht sich niemand diesen Raum als Ziel aus. Die Personen verbringen ihre Zeit dann in den anderen. Schlafen und Durchgehen bleiben wie gewohnt.

Lampen ohne einen solchen Bereich gehen mit der zuletzt benutzten Helligkeit und Farbe an.
Vorhandene Automationen (Bewegungsmelder, „Alles aus“) laufen weiter, außer du schaltest sie für die Simulation aus, siehe oben.

## Wenn etwas nicht klappt

- *Ein Bereich hat in der Liste keine Lampen*: Ordne die Lampe oder ihr Gerät in Home Assistant dem Bereich zu oder wähle sie im Raum-Panel aus.
- *Niemand geht in einen Raum*: Er ist nicht verbunden, oder die Nutzung steht auf „nie“.
- *Die Schalter-Entität fehlt*: Die App braucht die Integration `input_boolean`, die in `default_config` enthalten ist. Einzelheiten stehen im Protokoll der App.
- *App entfernen*: Die Helfer `Home Ghosts` unter Einstellungen → Geräte & Dienste → Helfer löschen. Die Sensoren sind nach dem nächsten Neustart von Home Assistant weg.
