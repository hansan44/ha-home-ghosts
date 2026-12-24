"use strict";
/* Zones: parts of the home, e.g. apartments, that are simulated independently. Shares the helpers of app.js. */
const zoneOf = id => C.zones.find(z => z.id === id);
const zoneNames = r => r.zones.map(z => zoneOf(z)?.name).filter(Boolean).join(" + ");
const openZones = new Set();                // cards whose conditions are shown

/** Two at once: a single zone would be the same as none. */
function addZones() {
  const make = () => { const n = C.zones.length; const z = { id: newId(), name: `${t("zone")} ${n + 1}`, color: D.colors[n % D.colors.length], lamps: true, shutters: true, music: true, home: [], rules: {}, follow: { on: false, rule: { type: "and", items: [] } } }; C.zones.push(z); return z; };
  if (!C.zones.length) {
    const first = make();
    for (const r of C.rooms) r.zones = [first.id];
    for (const p of C.persons) { p.zone = first.id; p.visits = []; }
  }
  make();
  changed(); render();
}
function removeZone(z) {
  if (!confirm(t("zone_del_q", { zone: z.name }))) return;
  C.zones = C.zones.filter(x => x !== z);
  const rest = C.zones[0]?.id;
  for (const r of C.rooms) { r.zones = r.zones.filter(x => x !== z.id); if (!r.zones.length && rest) r.zones = [rest]; }
  for (const p of C.persons) { if (p.zone === z.id) p.zone = rest ?? null; p.visits = (p.visits ?? []).filter(x => x !== z.id && x !== p.zone); }
  changed(); render();
}
/** Buttons that can be pressed for each entry of a list. */
const toggles = (label, entries, has, toggle) => el("div", { className: "chips uses", role: "group", "aria-label": label }, ...entries.map(e => {
  const button = el("button", { textContent: e.name, "aria-pressed": has(e), onclick: () => { toggle(e); button.setAttribute("aria-pressed", has(e)); } });
  return button;
}));
/** A room belongs to at least one zone. */
function toggleZone(r, z) {
  if (!r.zones.includes(z.id)) r.zones = C.zones.map(x => x.id).filter(x => x === z.id || r.zones.includes(x));
  else if (r.zones.length > 1) r.zones = r.zones.filter(x => x !== z.id);
  else { toast(t("zone_last", { room: r.name })); return; }
  changed(); renderPlan(); renderLive();
}
function zoneCard(z) {
  const module = key => el("label", {}, el("input", { type: "checkbox", checked: z[key], onchange: e => { z[key] = e.target.checked; changed(); } }), t({ lamps: "lights", shutters: "covers", music: "music" }[key]));
  const on = el("input", { type: "checkbox", role: "switch", id: `zone-${z.id}`, checked: live.zones[z.id]?.on ?? true, onchange: async e => {
    const want = e.target.checked;
    try { await mostly(); await api("POST", "switch", { on: want, part: `zone:${z.id}` }); }
    catch (err) { e.target.checked = live.zones[z.id]?.on ?? true; toast(t("failed", { e: err.message })); }
  } });
  const people = C.persons.filter(p => p.zone === z.id).map(p => p.name).join(", ");
  const follow = el("details", { className: "copy", open: openZones.has(z.id), ontoggle: e => { if (e.target.open) openZones.add(z.id); else openZones.delete(z.id); } },
    el("summary", { textContent: t("zone_follow") }), ...followEditor(z.follow, z.id));
  const rules = el("details", { className: "copy", open: openZones.has(z.id + " rules"), ontoggle: e => { if (e.target.open) openZones.add(z.id + " rules"); else openZones.delete(z.id + " rules"); } },
    el("summary", { textContent: t("zone_rules") }), ...lightRules(z));
  return el("div", { className: "zone", style: `--zone:${z.color}` },
    el("div", { className: "head" },
      el("input", { type: "color", value: z.color, "aria-label": t("color_source"), oninput: e => { z.color = e.target.value; e.target.closest(".zone").style.setProperty("--zone", z.color); changed(); renderZones(); } }),
      Object.assign(text(z, "name", renderZones), { ariaLabel: t("name") }),
      el("button", { className: "danger", textContent: t("remove"), onclick: () => removeZone(z) })),
    el("label", { className: "switch" }, el("span", { textContent: t("zone_on") }), on, el("i")),
    el("p", { className: "hint", id: `zone-state-${z.id}` }),
    el("div", { className: "chips" }, module("lamps"), module("shutters"), module("music")),
    el("b", { className: "label", textContent: t("zone_rooms") }), toggles(t("zone_rooms"), C.rooms, r => r.zones.includes(z.id), r => toggleZone(r, z)),
    el("div", { className: "field" }, el("span", { textContent: t("home_pause") }), homeList(z)),
    el("p", { className: "hint", textContent: people ? t("zone_people", { people }) : t("zone_nobody") }), checkButton(z.id), follow, rules);
}
function zoneSettings() {
  return [el("h3", { textContent: t("zones") }), el("p", { className: "hint", textContent: t(C.zones.length ? "zones_on_h" : "zones_h") }), ...C.zones.map(zoneCard),
    el("p", {}, el("button", { textContent: t(C.zones.length ? "zone_add" : "zones_start"), disabled: C.zones.length >= 12, onclick: addZones }))];
}
/** Called with every live message. */
function liveZones() {
  for (const z of C.zones) {
    const now = live.zones[z.id], box = $(`zone-${z.id}`);
    if (!box || !now) continue;
    box.checked = now.on; box.disabled = !live.connected;
    $(`zone-state-${z.id}`).textContent = t(now.running ? "zone_runs" : now.on && live.enabled && now.home ? "zone_home" : now.on ? "zone_waits" : "zone_off");
  }
  for (const r of C.rooms) roomNode(r.id)?.classList.toggle("resting", C.zones.length > 0 && live.enabled && !live.preview && r.zones.every(z => live.zones[z] && !live.zones[z].running));
}
/** The zones of a room, in its panel. */
const zonePanel = r => !C.zones.length ? [] : [el("div", { className: "field" }, el("span", { textContent: t("zones") }), toggles(t("zones"), C.zones, z => r.zones.includes(z.id), z => toggleZone(r, z)), el("em", { textContent: t("zone_room_h") }))];
/** Where a person lives and whom they visit. */
function zoneOfPerson(p) {
  if (!C.zones.length) return [];
  const others = C.zones.filter(z => z.id !== p.zone);
  p.visits ??= []; p.visit_percent ??= 15;
  const often = field(t("visit_percent"), number(p, "visit_percent", 0, 100), t("visit_percent_h"));
  often.hidden = !p.visits.length;
  return [el("h3", { textContent: t("zones") }), field(t("lives_in"), select(C.zones.map(z => [z.id, z.name]), p.zone, v => { p.zone = v; p.visits = p.visits.filter(x => x !== v); changed(); renderPanel(); renderNotes(); })),
    others.length ? el("div", { className: "field" }, el("span", { textContent: t("visits") }), toggles(t("visits"), others, z => p.visits.includes(z.id), z => {
      p.visits = p.visits.includes(z.id) ? p.visits.filter(x => x !== z.id) : [...p.visits, z.id]; changed(); often.hidden = !p.visits.length;
    }), el("em", { textContent: t("visits_h") })) : null, often].filter(Boolean);
}
/** A stripe in the colour of each zone on top of the tile. */
function drawZones(node, r) {
  const colors = r.zones.map(z => zoneOf(z)?.color).filter(Boolean), part = 100 / colors.length;
  node.style.setProperty("--zones", colors.length ? `linear-gradient(90deg, ${colors.map((c, i) => `${c} ${i * part}% ${(i + 1) * part}%`).join(", ")})` : "none");
}
function renderZones() {
  for (const r of C.rooms) { const node = roomNode(r.id); if (node) { drawZones(node, r); node.title = zoneNames(r); } }
}
/** Rooms of a zone that cannot be reached from the others, and zones where nothing can happen. */
function zoneNotes() {
  return C.zones.flatMap(z => {
    const rooms = C.rooms.filter(r => r.zones.includes(z.id)), ids = new Set(rooms.map(r => r.id)), people = C.persons.filter(p => p.zone === z.id);
    const apart = groupsOfRooms([...C.links, ...stairLinks()].filter(l => ids.has(l.a) && ids.has(l.b)), rooms).slice(1).flat();
    return [!rooms.length && t("warn_zone_rooms", { zone: z.name }), rooms.length && !people.length && t("warn_zone_people", { zone: z.name }),
      apart.length && t("warn_zone_isolated", { zone: z.name, rooms: apart.map(i => room(i).name).join(", ") }),
      rooms.length && people.some(p => p.out || p.errand_percent) && !rooms.some(r => r.type === "door") && t("warn_zone_door", { zone: z.name })].filter(Boolean);
  });
}
