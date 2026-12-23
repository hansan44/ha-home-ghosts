# Home Ghosts

[Deutsch](#deutsch)

## Setup

1. Open **Home Ghosts** from the sidebar.
2. **Import areas** creates a tile for every Home Assistant area with lamps, or add rooms with **+ Room**.
3. Drag the tiles so they resemble your home. The corner at the bottom right changes the size.
4. **Connect rooms**: tap two neighbouring rooms. People only walk along these connections. To remove one, tap it in the gap between the tiles or use the list in the room panel.
5. Tap a room to check its type and choose lamps. Ceiling lights behind a wall switch are often `switch` entities; the search finds them.
6. Set up **People** with their usual times.
7. Optional: add the **front door**, place and connect it, and let people go out (work, errands) under **People**.
8. Start the **preview** to see the result in fast motion. It never switches a real lamp.

Changes are saved automatically.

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
- Without trackers the app cannot know who is who. If there are several people, the one who goes to bed first in your setup also does so in the result.
- **Restore values from before** in the same window undoes it. Rooms and lamps that you changed since then stay.

## Switching it on

The switch at the top is the entity `input_boolean.home_ghosts`. The app creates it on its first start. Example:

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

## How people behave

- They pick rooms by the **frequency curves**. How long they stay follows the curve for the **length of stay** at the time they come in, ± variation. **Types** holds these values for all rooms of a type; a room can have **own values** instead.
- A curve shows, for each weekday, how often a room is used in the course of the day. Only the comparison with other rooms counts: if all curves are high, nothing changes. Twice the height means about four times as many visits. The line below the curve tells which share of moves leads to the room.
- Bedrooms, bathrooms, toilets, hallways and stairs have no curve. Hallways and stairs are used on the way to other rooms. Sleeping follows the times of the people, and they visit the bathroom after getting up, before bed and sometimes at night. A simple table sets how often they go there in between.
- **Copy to other days** transfers frequency and stay of one weekday to others.
- The countdown next to a ghost runs until it moves on, gets up or comes home. It can change, e.g. when the setup is edited.
- Times to get up, go to bed and go out are set for each weekday. A bedtime belongs to the evening of its day, even after midnight.
- Whoever goes out walks to the front door and is away until the time to come back; times vary like the others. The last one to leave checks the lights. While everyone is out, no lamp is switched.
- Lamps are only used when it is dark outside. Rooms marked **No/small windows** use them all day.
- In hallways and on stairs the light goes on when passing through. Other rooms are crossed in the dark.
- When the last person leaves a room, the light goes off, unless they forget it. How often is set under **Settings**, or for a single room in its panel. Later somebody comes by to switch it off. The last one to go to bed checks all lights.
- A lamp in the setup that is already on, or is switched on by someone else, counts as forgotten and **is switched off** too.
- If a lamp does not react, the command is repeated twice.

Lamps come on with the brightness and colour they had last.
Existing automations (motion sensors, "everything off") keep running and may interfere.

## Troubleshooting

- *Nobody goes into a room*: it is not connected, or its usage is set to "never".
- *The switch entity is missing*: the app needs the `input_boolean` integration, part of `default_config`. Details are in the app log.
- *Removing the app*: delete the helper under Settings → Devices & services → Helpers.

---

# Deutsch

## Einrichten

1. **Home Ghosts** in der Seitenleiste öffnen.
2. **Bereiche übernehmen** legt für jeden Home-Assistant-Bereich mit Lampen eine Kachel an. Weitere Räume mit **+ Raum**.
3. Kacheln so ziehen, dass sie deiner Wohnung ähneln. Die Ecke unten rechts ändert die Größe.
4. **Räume verbinden**: zwei benachbarte Räume antippen. Personen laufen nur entlang dieser Verbindungen. Zum Entfernen die Verbindung im Spalt zwischen den Kacheln antippen oder die Liste im Raum-Panel nutzen.
5. Raum antippen, Typ prüfen und Lampen auswählen. Deckenlichter hinter einem Wandschalter sind oft `switch`-Entitäten; die Suche findet sie.
6. Unter **Personen** die üblichen Zeiten einstellen.
7. Optional: die **Haustür** anlegen, platzieren und verbinden und Personen unter **Personen** rausgehen lassen (Arbeit, spontane Wege).
8. Mit der **Vorschau** das Ergebnis im Zeitraffer ansehen. Sie schaltet nie eine echte Lampe.

Änderungen werden automatisch gespeichert.

## Aus dem Alltag lernen

Der Knopf unter **Typen** und **Personen** erzeugt die Werte aus der Vergangenheit, statt sie zu schätzen.

1. Zuerst Räume, Verbindungen, Lampen und Personen einrichten. Sie legen fest, welche Lampe wohin gehört und welche Wege möglich sind.
2. Einen Zeitraum mit normalem Alltag wählen. Wer mag, ordnet jeder Person eine `person`-Entität zu; dann werden auch Abwesenheiten erkannt.
3. Ergebnis ansehen: Je Raum wird das echte Licht mit der Simulation verglichen. Auswählen, was übernommen wird.

So funktioniert es: Licht brennt auch in leeren Räumen, und tagsüber braucht es niemand. Deshalb zählt die App nicht einfach Lampen. Sie ermittelt für jede Minute die wahrscheinlichsten Wege der Personen durch eure Räume und leitet daraus die Werte ab. Danach vergleicht sie das Licht mit der Simulation und passt an, wie oft es anbleibt. Alles bleibt auf deinem System.

- **Wie weit zurück?** Home Assistant behält standardmäßig 10 Tage. Mehr geht über `recorder: purge_keep_days` in der `configuration.yaml` (Beispiel im englischen Teil) und braucht mehr Speicher. Zwei bis vier Wochen sind eine gute Grundlage.
- Lampen, die an vielen Tagen zur gleichen Zeit schalten (Uhr oder Sonne), gelten als Zeitschaltung, mehrere Räume innerhalb von Sekunden als Szene. Beides zählt nicht als Anwesenheit. Tage, an denen niemand da war, und Zeiten mit laufender Simulation werden übersprungen.
- Der Winter verrät mehr als der Sommer. Wo Lampen nichts aussagen, tagsüber oder in Räumen ohne Lampen, bleiben die bisherigen Werte.
- Wer wer ist, kann die App ohne `person`-Entität nicht wissen. Bei mehreren Personen geht im Ergebnis zuerst ins Bett, wer es auch in deiner Einrichtung tut.
- **Werte von vorher wiederherstellen** im selben Fenster macht es rückgängig. Räume und Lampen, die du seitdem geändert hast, bleiben.

## Einschalten

Der Schalter oben ist die Entität `input_boolean.home_ghosts`. Die App legt sie beim ersten Start an; ein Automationsbeispiel steht oben im englischen Teil.
Beim Ausschalten gehen alle Lampen aus, die die Simulation eingeschaltet hatte. Andere Lampen bleiben unberührt.

## So verhalten sich die Personen

- Sie wählen Räume nach den **Häufigkeitskurven**. Wie lange sie bleiben, folgt der Kurve für die **Aufenthaltsdauer** zur Uhrzeit des Hereinkommens, ± Schwankung. Unter **Typen** stehen diese Werte für alle Räume eines Typs; ein Raum kann stattdessen **eigene Werte** haben.
- Eine Kurve zeigt je Wochentag, wie oft ein Raum im Tagesverlauf genutzt wird. Es zählt nur der Vergleich mit anderen Räumen: Sind alle Kurven hoch, ändert sich nichts. Doppelte Höhe heißt etwa viermal so viele Besuche. Die Zeile unter der Kurve nennt den Anteil der Raumwechsel, die hierher führen.
- Schlafzimmer, Bad, WC, Flure und Treppen haben keine Kurve. Flure und Treppen werden auf dem Weg in andere Räume benutzt. Geschlafen wird nach den Zeiten der Personen; ins Bad geht es nach dem Aufstehen, vor dem Schlafengehen und manchmal nachts. Eine einfache Tabelle legt fest, wie oft sie zwischendurch genutzt werden.
- **Auf andere Tage kopieren** überträgt Häufigkeit und Aufenthalt eines Wochentags auf andere.
- Der Countdown neben einem Geist läuft, bis er weitergeht, aufsteht oder nach Hause kommt. Er kann sich ändern, z. B. wenn die Einrichtung bearbeitet wird.
- Aufstehen, Bettzeit und Außer-Haus-Zeiten gelten je Wochentag. Die Bettzeit gehört zum Abend ihres Tages, auch nach Mitternacht.
- Wer rausgeht, läuft zur Haustür und ist bis zur Rückkehr weg; die Zeiten schwanken wie die übrigen. Wer zuletzt geht, kontrolliert die Lichter. Solange alle weg sind, wird keine Lampe geschaltet.
- Lampen werden nur benutzt, wenn es draußen dunkel ist. Räume mit **Keine/kleine Fenster** nutzen sie ganztags.
- In Flur und Treppe geht das Licht beim Durchgehen an. Andere Räume werden im Dunkeln durchquert.
- Verlässt die letzte Person einen Raum, geht das Licht aus, außer sie vergisst es. Wie oft, steht unter **Optionen** oder für einzelne Räume im Raum-Panel. Später kommt jemand vorbei und macht es aus. Wer zuletzt ins Bett geht, kontrolliert alle Lichter.
- Eine ausgewählte Lampe, die schon brennt oder von jemand anderem eingeschaltet wird, gilt als vergessen und **wird ebenfalls ausgeschaltet**.
- Reagiert eine Lampe nicht, wird der Befehl zweimal wiederholt.

Lampen gehen mit der zuletzt benutzten Helligkeit und Farbe an.
Vorhandene Automationen (Bewegungsmelder, „Alles aus“) laufen weiter und können dazwischenfunken.

## Wenn etwas nicht klappt

- *Niemand geht in einen Raum*: Er ist nicht verbunden, oder die Nutzung steht auf „nie“.
- *Die Schalter-Entität fehlt*: Die App braucht die Integration `input_boolean`, die in `default_config` enthalten ist. Einzelheiten stehen im Protokoll der App.
- *App entfernen*: Den Helfer unter Einstellungen → Geräte & Dienste → Helfer löschen.
