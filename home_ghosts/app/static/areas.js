"use strict";
/* Dialog that turns the areas of Home Assistant into rooms. Shares the helpers of app.js. */
/** Lights, and the switches that may be lamps. In an area without any lamp such switches are likely to be the lights. */
function areaContent(area) {
  const here = D.entities.filter(e => e.area_id === area.id), lights = here.filter(e => e.entity_id.startsWith("light.")), single = lights.filter(e => !e.group);
  const switches = here.filter(e => e.entity_id.startsWith("switch.") && e.lamp), none = !lights.length && !switches.some(e => e.lamp === 2);
  return { lights: single.length ? single : lights, switches, picked: new Set(switches.filter(e => e.lamp === 2 || none)) };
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
  const lamps = a => [...a.lights, ...a.picked], lit = open.filter(a => lamps(a).length);
  for (const a of lit.length ? lit : open) chosen.add(a.id);
  const go = el("button", { className: "primary", onclick: () => { box.close(); importAreas(open.filter(a => chosen.has(a.id)).map(a => ({ ...a, lamps: lamps(a) }))); } });
  const count = () => { go.textContent = t(chosen.size === 1 ? "areas_go_1" : "areas_go", { n: chosen.size }); go.disabled = !chosen.size; };
  const about = a => lampCount({ lamps: lamps(a) });
  const lost = D.entities.filter(e => e.lamp === 2 && !D.areas.some(a => a.id === e.area_id)).length;
  body.replaceChildren(
    el("p", { className: "hint", textContent: t(lit.length ? "areas_h" : "areas_dark") }),
    el("div", { className: "areas" }, ...open.sort((a, b) => !lamps(a).length - !lamps(b).length || a.name.localeCompare(b.name)).map(a => {
      const info = el("span", { className: "hint", textContent: about(a) });
      const box = el("input", { type: "checkbox", checked: chosen.has(a.id), onchange: e => { if (e.target.checked) chosen.add(a.id); else chosen.delete(a.id); count(); } });
      return el("div", {}, el("label", { className: "check" }, box, el("span", {}, a.name, info)),
        ...a.switches.map(s => el("label", { className: "check switch-lamp" }, el("input", { type: "checkbox", checked: a.picked.has(s), onchange: e => {
          if (e.target.checked) { a.picked.add(s); chosen.add(a.id); box.checked = true; } else a.picked.delete(s);
          info.textContent = about(a); count();
        } }), el("span", { textContent: shortLamp(s.name, a.name) }))));
    })),
    open.some(a => a.switches.length) ? el("p", { className: "hint", textContent: t("areas_switches") }) : "",
    lost ? el("p", { className: "hint", textContent: t(lost === 1 ? "areas_lost_1" : "areas_lost", { n: lost }) }) : "",
    el("p", {}, go));
  count();
}

/** Types guessed from a name; several only if the name says so: "Kitchen / dining room", but not "Hallway bedroom". */
function typesFor(name) {
  if (/wohnk(ü|ue)che/i.test(name)) return ["living", "kitchen"];
  if (/essk(ü|ue)che/i.test(name)) return ["kitchen", "dining"];
  const guess = text => TYPE_HINTS.find(([, re]) => re.test(text))?.[0], some = name.split(/[/&+,]|\b(?:und|and|et|y|ed?|en)\b/i).map(guess).filter(Boolean);
  return some.length ? [...new Set(some)] : ["other"];
}
function importAreas(areas) {
  const used = new Set(C.rooms.flatMap(r => r.lamps.map(l => l.entity_id)));
  // Every floor of Home Assistant becomes a sketch of its own.
  const floors = [...new Set(areas.map(a => a.floor ?? null))].sort((a, b) => (a ?? 99) - (b ?? 99)), start = C.rooms.length ? Math.max(...C.rooms.map(r => r.x + r.w)) + FLOOR_GAP : 0;
  const place = areas.map(a => {
    const same = areas.filter(o => (o.floor ?? null) === (a.floor ?? null)), i = same.indexOf(a), columns = Math.max(1, Math.round(Math.sqrt(same.length)));
    return { x: i % columns * 200, y: Math.floor(i / columns) * 140, columns };
  });
  const offsets = new Map();
  floors.reduce((x, f) => { offsets.set(f, x); return x + Math.max(...place.filter((_, i) => (areas[i].floor ?? null) === f).map(p => p.columns)) * 200 + FLOOR_GAP; }, snap(start));
  for (const [i, a] of areas.entries()) {
    const [type, ...also] = typesFor(a.name), spot = floors.length > 1 ? { x: place[i].x + offsets.get(a.floor ?? null), y: place[i].y } : {};
    makeRoom(a.name, type, { also: also.map(k => ({ type: k, days: null })), area_id: a.id, floor: a.floor ?? null, ...spot, lamps: a.lamps.filter(e => !used.has(e.entity_id)).map(e => ({ entity_id: e.entity_id, chance: 80, night: null, enabled: null, power: null })) });
  }
  toast(t("imported", { n: areas.length }));
  changed(); render(); fit();
}
$("import").onclick = () => { setConnecting(false); openAreas(); };
