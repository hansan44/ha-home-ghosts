# Changelog

## 0.27.4

- **Learn from everyday life**: the documentation and the result now say that the brightness of lamps is only known from the installation on, and that it is worth learning once more after two to four weeks

## 0.27.3

- **Switch on dimmed**: the range is set with one slider that has two handles

## 0.27.2

- To write down how bright lamps are, the app only looks every 30 seconds instead of every second

## 0.27.1

- **Learn from everyday life** could never suggest a range of brightness: Home Assistant does not keep in its history how bright a lamp was. The app now writes it down itself while the simulation is off, starting with this version. The result tells of which lamps too little is known yet. The app only keeps how long a lamp was how bright on each day, for half a year at most; **Delete the record** in the same window removes it

## 0.27.0

- New: **Switch on dimmed**. For each lamp that can be dimmed you can set a range, e.g. 40 to 70 %, and whenever a ghost switches it on, it gets a random brightness within it. With the role *Television light* the range is for the time when it does not flicker
- **Learn from everyday life** suggests these ranges as well, from how bright your lamps really were

## 0.26.0

- New: **Tease** the ghosts. While the simulation or a preview is running, tap a room and switch its lamps, shutters and music yourself. If a ghost is awake in the room, it gets the blame; otherwise it counts as forgotten and somebody comes later to put it right, if need be out of bed

## 0.25.4

- **Music**: speakers that report *paused* after the app has stopped them, e.g. Sonos after a radio station, were taken to be used by somebody and got no new music for half an hour

## 0.25.3

- A message in Home Assistant, e.g. that a lamp is unavailable, stayed there forever if the app was restarted or updated before the problem was over

## 0.25.2

- **Lamp check**: a sensor that only reported how well it is received was still taken for one that had measured the lamp
- Lamps with poor radio reception: if such a lamp reports *off* although it shines (see 0.24.1) and becomes unavailable right after it was switched off, it is told again as soon as it is back, five times at most

## 0.25.1

Fixed two false alarms with power sensors that take minutes or hours to report:

- **Check whether lamps react**: a lamp whose sensor is slow, as many are with a small load, could be reported by mistake during the first days, because the app went by the faster sensors of other lamps
- **Lamp check**: the same sensors made it say *on, but uses no power* although the lamp was fine, or *all right* because of a value from before. Now only what the sensor reports during the check counts; otherwise the result is *on, consumption cannot be measured*

Also fixed: very long names without a space were cut off in the panel.

## 0.25.0

**Public holidays and days off.** Single days can count as another weekday, for example a public holiday as a Sunday: people then get up later, do not leave for work and use the rooms as on a Sunday, and the hours for lamps and shutters follow as well. *Edit → Options → Public holidays and days off* lists the next days, 14 by default and up to 60. Without **Edit**, the page tells if today is such a day. Days that are over disappear by themselves.

## 0.24.3

Fixed: with **Lamps may be on only at certain hours**, the hours of a day also counted on the day after. Lamps could then be on for too long, or on a day that is not ticked. This only shows if the days have different hours.

## 0.24.2

Fixed: a lamp that became unavailable during the lamp check or a preview with real lamps, for example because of poor radio reception, stayed on if it was away for more than 40 seconds. Now it is switched off as soon as it is back. The lamp check also has a result of its own for such lamps, *unavailable* instead of *does not switch*.

## 0.24.1

Fixed: some lamps, for example on Homematic IP switches, report *off* a moment after they were switched on, although they shine. The app believed that and left them on, sometimes for hours. Now it still counts them as on and switches them off when the ghost leaves. The lamp check no longer says that such a lamp cannot be switched on, and it switches it off again afterwards. The same goes for the preview with real lamps.

## 0.24.0

**The page now opens for looking only.** It shows the floor plan with the ghosts, who is where, which lamps are on and what has happened. Nothing can be moved or changed by accident. **Edit** brings back all tools and settings, **Done** hides them again. The switch **Ghost** works in both. While the floor plan is still empty, the page starts with editing.

Better translations. If your language still has a text that sounds odd, please open an issue:

- **French**: what Home Assistant calls *Pièces* is now called that here, too. It was *zones* before, which are something else in this app
- **Spanish**: the path to the areas in the settings of Home Assistant is right, and some mistakes are gone
- **Spanish, Italian, Dutch**: one word each for rooms and lamps instead of two
- **French, Spanish, Italian**: zones and Ghost are always *activated* and *deactivated*, not switched on like a lamp
- **Dutch**: clearer texts for the preview and for saved setups

Fixed: a room with a very long name no longer makes the page wider than the screen of a phone.

## 0.23.5

More bug fixes:

- **Paused automations**: one that could not be switched on again when the app stopped, for example because Home Assistant was shutting down as well, is no longer forgotten. The next start makes up for it
- **Follow other entities**: conditions always show what their entities say now, and entities added to Home Assistant meanwhile can be chosen without loading the page again
- **Real people**: a ghost goes to sleep even if somebody is in the same room, and no ghost starts in a room somebody is in
- **Zones without residents**, such as a cellar: visitors see to light they forgot there. Before, it stayed on until the next visit
- Switches of zones and lamps with special letters in their name, such as *Küche*, are found again instead of being created twice
- **Music** goes on after a piece even if the volume or something else changed while it was playing
- Lamps taken over from areas have all their settings at once. The time for evening light was empty until the page was loaded again
- Bedtime and coming home after midnight are no longer an hour off on the Sundays when the clocks change

## 0.23.4

Smaller bug fixes:

- A lamp that does not go off is left alone for **five minutes** before it is tried again. Before, it got new commands without end
- **Ghosts who get up shortly after midnight** no longer sleep through the day when the variation of their time falls on the evening before
- **Light goes off in rooms you cut off** from the rest while editing. Nobody could get there any more, so it stayed on
- The switch of a zone you remove is deleted later if Home Assistant cannot be reached at that moment
- A new switch for a lamp that is not always there is no longer deleted when another change is saved at the same time
- A browser that has stopped responding no longer holds up the simulation, and connects again by itself afterwards
- Preview, lamp check, learning and trying music wait until your last change has been saved. Before, they could start with the setup before it. Switching off and stopping the preview never wait
- With the keyboard you can move to rooms outside the visible part without shifting the floor plan out of place
- Labels of the curves are no longer cut off on devices with a wide system font
- A file with a huge number no longer ends in an error

## 0.23.3

- iPhone and iPad: time fields no longer overlap and stick out of the tables. **All days** shows *…* while the days differ, instead of nothing

## 0.23.2

More bug fixes:

- **Nothing you change gets lost**: neither when you leave the page right after it, nor while the page is loading again after a short interruption. After a conflict with another browser the page goes on saving
- A change in Home Assistant during the connection is no longer overwritten by an older state
- **Lamps switched on by hand** are recognised from the first time on. One that went off while the app was away no longer counts as in use, which kept the room dark
- **Check automatically when switched on** no longer switches real lamps while people at home pause the simulation, nor when a zone is created while it is running
- **Shutters** that stay open 1 to 5 percent count as closed: no wrong message that they do not move, and their room counts as covered
- The power sensor of another device is no longer taken for that of a lamp because of a similar name. If a sensor is no longer found by itself, choose it in the panel of the room
- **Automations**: a trigger such as air pressure or an espresso machine is no longer taken for a wall switch. One that you switch on by hand while it is paused stays on, also after a restart of the app. A single automation the app cannot read no longer prevents the others from being paused
- Two lamps with the same name each get their own switch for *not always there*

## 0.23.1

Bug fixes:

- **Music** no longer plays on when the simulation is switched off together with the lamps, or while Home Assistant is restarting
- **Shutters**: if the door is opened right after a shutter was sent down, it is stopped even if it has not reported yet that it is moving, or never does
- Lamps the simulation had switched on are switched off again after a live test. A lamp that was unavailable for a moment at the end of a test is put back as well
- The app connects again if Home Assistant closes the connection while logging in. Before, it ended itself and paused automations stayed off
- After a start of Home Assistant, lamps that appear later are switched on by whoever is in the room
- Times can be typed into the tables. Before, the fields jumped back to the hours after the first digit
- While the simulation is running, the app no longer writes to the disk every second

## 0.23.0

- **A television light can be an ordinary lamp as well**: how often is set with the slider, as for a night light. At 0 % it is only on while somebody watches TV, which suits the plug of a television
- After flickering, a television light gets its own brightness and colour back

## 0.22.1

- The field *Check with* of a lamp is only shown while *Check whether lamps react* is on. A choice is kept, and the lamp check goes on using it

## 0.22.0

- **Save setups under a name** (*Options → Save setups*): keep the whole setup, e.g. for holiday and everyday life, load it again, download it as a file and import one. An imported file only joins the list until you load it. What was there before loading is kept as well
- The roles of a lamp, such as evening light and television light, are explained briefly in the panel of the room: above the list for all of them, and at each lamp for the chosen one

## 0.21.0

- **Zones** for homes with several apartments, or a part that stays lived in (*Options → Zones*). Each zone has its own rooms, people and switch, its own conditions to follow, and uses lamps, shutters and music or not. Rooms in several zones, such as a stairwell, are shared. Who may visit another zone is set for each person. A zone that is off is not touched. Without zones everything is as before
- **Lamps that are not always there**, such as a floor lamp on a smart plug: a lamp can take part only while an entity is on. The app creates a switch for it if you like. Or choose a label of Home Assistant under *Options → Lamps*; then only lamps with this label are used
- Nobody goes into a room any more whose lamps are all missing or unavailable. An unavailable lamp gets no commands until it is back
- **Lamp check** (*Options → Do the lamps work?*): switches all lamps on together for half a minute, tells which ones do not switch or use no power, and puts everything back. For the whole home or one zone, by button, by the event `home_ghosts_check_lamps`, or on request whenever the simulation is switched on. The result is also in `binary_sensor.home_ghosts_lamp_check`
- The check of the consumption also notices when a burning lamp goes dark, e.g. because its plug was pulled. A lamp can have several power sensors, and the minimum consumption can be set, as relays need a little themselves
- **Real people take precedence**: choose motion or presence sensors for a room, and while somebody is there no ghost enters it or touches its lamps and shutters. The whole simulation or a zone can pause while certain people are at home. On request, lamps that somebody switches on by hand stay on (*Options → Real people*)
- **Darkness by a sensor** instead of the position of the sun, e.g. a light sensor with a threshold, and **hours for lamps** for each weekday, outside of which all of them stay off. For the whole home, or different ones for a zone
- **Shutters wait for open doors and windows**: choose their contacts in the panel of the room. A tilted window can allow part of the way. A shutter can also be left to your own automation, which is told by an event, a helper or a script what is wanted
- Shutters close at the earliest at a time set for each weekday, and on request only after it has been dark for some minutes
- **Evening light and television light**, two new roles for a lamp next to the night light. The first is on every evening until a set time, whether somebody is there or not. The second is on while somebody watches TV in the room, and flickers a little if the lamp can be dimmed
- **Messages when something does not work**, e.g. an unavailable lamp or sensor, or a shutter that does not move: as a notification in Home Assistant, by a `notify` service, or not at all (*Options → Messages*). The same problem is reported at most every six hours. For automations there is always the event `home_ghosts_problem`

## 0.20.1

- The power sensor of a lamp is also found by its name, e.g. `sensor.desk_power` for `switch.desk`, if both are not assigned to a device
- The app learns how fast the sensor of each lamp reports. Slow ones, which only send small loads after up to an hour, no longer lead to false alarms

## 0.20.0

- **Checks whether lamps react**: if the device of a lamp also measures power, the consumption has to change after switching. If not, the command is repeated, then the lamp is reported in the app and by `binary_sensor.home_ghosts_no_reaction`. The sensor is found by itself and can be changed for each lamp

## 0.19.1

- Clearer explanation of the option from when no light is left on at night

## 0.19.0

- **French, Spanish, Italian and Dutch**, next to English and German. The app follows the language of Home Assistant, or the one chosen under *Options → Appearance*. *Import areas* recognises rooms and lamps in these languages as well
- **No light left on while sleeping** can apply as soon as one person is asleep, or only when everybody at home is
- After reinstalling the app, or moving to another repository, it takes over its existing switches instead of creating new ones

## 0.18.0

- **Ghost can follow other entities** of Home Assistant, e.g. people, a group, an alarm system or a helper (*Options → Switch Ghost automatically*). Conditions are combined with AND, OR and NOT, also in groups, and can require a minimum time. An automation of your own is no longer needed
- **Regularly out**: a chance for each weekday, e.g. 60 % on Fridays. Learning from everyday life suggests it as well
- **Night lights**: a lamp can be on while people are asleep, in addition to its normal use or only then. Other lamps may be left on while sleeping, as an exception to *No light left on while sleeping*. Set for each lamp in the panel of its room
- The random shift of the times is explained with the times of the person

## 0.17.0

- **Choosing music works like the media browser of Home Assistant**: tiles with covers, folders to open, a path to go back, and a search in everything the speaker offers
- **No light left on while sleeping** (*Options → Lamps*, on by default): as long as somebody is asleep, nobody forgets a light, also not on the way to the toilet. If one is on all the same, somebody gets up and switches it off
- **Undo** takes back every change of the floor plan, step by step, until the page is reloaded; also with Ctrl+Z

## 0.16.0

- **Live test**: with *Live* ticked, your real devices follow the preview at the chosen speed. Afterwards everything is put back as it was before
- **One main switch** at the top. Lamps, shutters and music are switched on and off under *Options → Modules*
  - The entity `input_boolean.home_ghosts` is the main switch now. Those of the shutters and the music only have an effect while it is on. If only shutters or music were running before the update, they go on

## 0.15.0

- **Several floors**: stairs have the number of their floor and lead to the next one without a drawn line, so that each floor is a sketch of its own. *+ Stairs* adds the next floor; drag its title to move it as a whole
- **Arrange** puts connected rooms next to each other by itself, with *Undo*
- *Import areas* uses the floors of Home Assistant and places each floor separately
- *+ Room* places the new room next to the selected one

## 0.14.0

- **Rooms can have several types**, for example a living room with an open kitchen or a bedroom with a desk. People use the room in each of these ways, each with its own frequency and length of stay, and the ghosts show which one it is. Own values can be set for each type
- **Shutters and speakers are animated** in the floor plan: a window shows how far each shutter is down and glides to the new position, an arrow shows the direction. Speakers beat and send out notes while music is playing. Also in the preview
- Learning from everyday life and importing areas know rooms with several types, e.g. *Kitchen / dining room*

## 0.13.0

- **Import areas** recognises rooms whose lamps are `switch` entities, such as relays behind wall switches. The switches of each area are listed and can be ticked one by one; sockets, appliances and settings are left out
- The switch *Simulation* is now called *Ghost*

## 0.12.0

- **Import areas** opens a list of all areas, also those without lamps, and says why something is missing. Before, areas were silently skipped if Home Assistant had no `light` entity assigned to them
  - Switches whose name says that they are a lamp are included
  - Lamps without an area are assigned by the members of their group or by their name, e.g. *Ceiling light kitchen*
  - Changes made in Home Assistant count at once, without reloading the page
- The Delete key deletes the selected room, after a confirmation

## 0.11.1

- The tile of a room lists the lamps that are on, by name. Can be switched off under Settings → Appearance

## 0.11.0

- **Music**, a new module with its own switch: rooms can have a speaker that plays the playlists or radio stations you chose while somebody is there. Share of visits, volume, quiet hours and more under Settings
  - Speakers that are already in use are never touched; afterwards volume and shuffle are put back
  - The preview shows the music without playing anything
- **All entities are created by the app**: besides the switches there are now sensors for the status, each person, lamps that are on, paused automations and music. Can be switched off under Settings
- The score of automations also considers those that use the speakers of the simulation

## 0.10.1

- The ghosts are drawn flatter: plain areas without shine and outlines

## 0.10.0

- **The ghosts have come to life**: they float, blink, cook, watch TV, read, work, shower, do the laundry or sleep, depending on the room and time of day. Can be switched off; if your device is set to reduce motion, they hold still
- **Colours**: choose your own, or take over the theme from your Home Assistant user profile, including light and dark
- **Automations**: the app analyses all automations and gives each a score that shows how likely it is to interfere with the simulation, with reasons. You decide with a switch which ones are off while the simulation is running; afterwards they run again by themselves
  - It follows groups, areas, labels, scenes, scripts, templates and blueprints
  - An automation that switches the simulation itself is never paused
  - Those you chose are now paused even if automations caught interfering are not

## 0.9.1

- You now set how often a shutter closes completely. Otherwise it stops at a random position in the range you choose. This is decided for each shutter on its own, no longer once per room. Your setting is converted

## 0.9.0

- Shutters can sometimes be closed only partly, to a random position in a range you choose, so some light still shows
- Rooms left open in the evening are no longer closed when the setup is edited
- Switching on while the switch entity is still being created or Home Assistant is not connected is no longer lost

## 0.8.0

- **Shutters** as a separate module with a switch of its own, `input_boolean.home_ghosts_shutters`. It works with or without the lamps and is off until you switch it on
  - People open the shutters in the morning and close them in the evening, room by room at varying times
  - No light in rooms that are completely covered
- **Stop automations that interfere** (off by default): an automation that switches off a lamp of the simulation is paused and runs again afterwards. There is a list with exceptions

## 0.7.0

- **Learn from everyday life**: choose a period from the past, and the app suggests curves, lengths of stay, times of the people, absences and more from how your lamps were really used. It uses your floor plan with its connections and lamps, shows how well the result matches reality, and changes nothing until you apply it. Can be undone
- Timers, scenes, short outages and times with the simulation running are recognised and do not count
- How often someone forgets to switch off can be set for each room

## 0.6.0

- The length of stay is a curve over the time of day too, with the same editor (for the room types that have a frequency curve)
- For these types the variation is a percentage, shown as a band around the curve
- Changed values are kept as a level curve; room types that were never changed get new suggestions, e.g. longer evenings in the living room

## 0.5.0

- Every ghost shows a countdown to its next move
- Copy the room settings of one weekday to other days

## 0.4.0

- Usage of rooms is a curve over the time of day, for each room type and weekday, with an editor to drag points or the whole curve
- Bedrooms, bathrooms, toilets, hallways and stairs work as before and have no curve
- Edit single days or several at once, with undo
- The built-in time-of-day weighting is now visible as suggested curves; existing usage settings are converted
- For rooms with a curve a day now ends at midnight instead of 5 am

## 0.3.0

- Front door as a tile on the floor plan
- People can go out: regularly on chosen days, and for spontaneous errands (both off by default)
- Every weekday can be set separately: usage and stay of rooms, times of people
- Usage and stay are set per room type and apply to all its rooms; a room can have its own values
- "No daylight" is now called "No/small windows"
- The last one to leave checks the lights; an unresponsive lamp no longer keeps anyone from going to bed

## 0.2.0

- Weekend differs from weekdays: separate times to get up and go to bed, room usage by room type and per room
- Preview can start on any day of the week
- Connections are drawn behind the tiles; they are also listed in the room panel
- Existing setups get suggested weekend times (up 1:30 h later, to bed 45 min later)

## 0.1.0

- First version
