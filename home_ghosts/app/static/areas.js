"use strict";
/* Dialog that turns the areas of Home Assistant into rooms. Shares the helpers of app.js. */
/** Switches that are obviously lamps by their name, such as a relay behind a wall switch. */
const LAMP_NAME = /licht(?![\p{L}])|lampe|leuchte|(?<![\p{L}])(lights?|lamps?|luminaire|lumière|luz)(?![\p{L}])/iu, NO_LAMP = /automat|adaptiv|modus|mode|sensor|motion|beweg/i;

function areaContent(area) {
  const here = D.entities.filter(e => e.area_id === area.id), lights = here.filter(e => e.entity_id.startsWith("light.")), single = lights.filter(e => !e.group);
  const switches = here.filter(e => e.entity_id.startsWith("switch.")), named = switches.filter(e => LAMP_NAME.test(e.name) && !NO_LAMP.test(e.name));
  return { lamps: [...(single.length ? single : lights), ...named], others: switches.length - named.length };
}

async function openAreas() {
  const box = $("areas-dialog"), body = el("div"), chosen = new Set();
  const head = el("div", { className: "learn-head" }, el("h2", { textContent: t("import_areas") }), el("button", { textContent: t("learn_cancel"), onclick: () => box.close() }));
  const say = text => body.replaceChildren(el("p", { textContent: text }));
  box.replaceChildren(head, body);
  say(t("areas_loading"));
  if (!box.open) box.showModal();
  try {
    const { entities, covers, speakers, areas, error } = await api("GET", "bootstrap");       // as it is now, not when the page was opened
    if (error) throw new Error(error);
    Object.assign(D, { entities, covers, speakers, areas, error });
  } catch (e) { say(t("failed", { e: e.message })); return; }
  if (!D.areas.length) { say(t("areas_none")); return; }
  const have = new Set(C.rooms.map(r => r.area_id)), open = D.areas.filter(a => !have.has(a.id)).map(a => ({ ...a, ...areaContent(a) }));
  if (!open.length) { say(t("areas_all")); return; }
  const lit = open.filter(a => a.lamps.length);
  for (const a of lit.length ? lit : open) chosen.add(a.id);
  const go = el("button", { className: "primary", onclick: () => { box.close(); importAreas(open.filter(a => chosen.has(a.id))); } });
  const count = () => { go.textContent = t(chosen.size === 1 ? "areas_go_1" : "areas_go", { n: chosen.size }); go.disabled = !chosen.size; };
  const about = a => [a.lamps.length ? a.lamps.length === 1 ? t("n_lamp") : t("n_lamps", { n: a.lamps.length }) : t("n_none"), a.others && t(a.others === 1 ? "areas_switch" : "areas_switches", { n: a.others })].filter(Boolean).join(" · ");
  const lost = D.entities.filter(e => e.entity_id.startsWith("light.") && !D.areas.some(a => a.id === e.area_id)).length;
  body.replaceChildren(
    el("p", { className: "hint", textContent: t(lit.length ? "areas_h" : "areas_dark") }),
    el("div", { className: "areas" }, ...open.sort((a, b) => !a.lamps.length - !b.lamps.length || a.name.localeCompare(b.name)).map(a => el("label", { className: "check" },
      el("input", { type: "checkbox", checked: chosen.has(a.id), onchange: e => { if (e.target.checked) chosen.add(a.id); else chosen.delete(a.id); count(); } }),
      el("span", {}, a.name, el("span", { className: "hint", textContent: about(a) }))))),
    lost ? el("p", { className: "hint", textContent: t(lost === 1 ? "areas_lost_1" : "areas_lost", { n: lost }) }) : "",
    el("p", {}, go));
  count();
}

function importAreas(areas) {
  const used = new Set(C.rooms.flatMap(r => r.lamps.map(l => l.entity_id)));
  for (const a of areas) makeRoom(a.name, TYPE_HINTS.find(([, re]) => re.test(a.name))?.[0] ?? "other",
    { area_id: a.id, lamps: a.lamps.filter(e => !used.has(e.entity_id)).map(e => ({ entity_id: e.entity_id, chance: 80 })) });
  toast(t("imported", { n: areas.length }));
  changed(); render(); fit();
}
$("import").onclick = () => { setConnecting(false); openAreas(); };
