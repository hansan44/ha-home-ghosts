"use strict";
/* Shutters and paused automations. Shares the helpers of app.js. */
const hasCovers = () => C.rooms.some(r => r.covers?.length);
let automations = null, coverQuery = "";

const flag = (key, after) => el("label", { className: "check" }, el("input", { type: "checkbox", checked: C.settings[key], onchange: e => { C.settings[key] = e.target.checked; changed(); after?.(); } }),
  el("span", {}, t(key), el("span", { className: "hint", textContent: t(key + "_h") })));

/** Shutters of a room in the side panel. */
function coverPanel(r, update) {
  r.covers ??= [];
  const known = new Map(D.covers.map(c => [c.entity_id, c])), body = el("div");
  const fill = () => {
    const elsewhere = new Map(C.rooms.filter(x => x !== r).flatMap(x => (x.covers ?? []).map(c => [c, x]))), mine = new Set(r.covers), words = coverQuery.toLowerCase().split(/\s+/).filter(Boolean);
    const all = [...D.covers, ...r.covers.filter(c => !known.has(c)).map(c => ({ entity_id: c, name: c, lost: true }))];
    const rank = c => mine.has(c.entity_id) ? 0 : r.area_id && c.area_id === r.area_id ? 1 : 2;
    const hits = all.filter(c => words.every(w => `${c.name} ${c.entity_id}`.toLowerCase().includes(w))).sort((a, b) => rank(a) - rank(b));
    list.replaceChildren(...hits.slice(0, 30).map(c => {
      const other = elsewhere.get(c.entity_id), notes = [c.entity_id, c.group && t("group"), other && t("used_in", { room: other.name }), c.lost && t("missing")].filter(Boolean);
      return el("div", { className: "lamp" }, el("label", {}, el("input", { type: "checkbox", checked: mine.has(c.entity_id), onchange: () => {
        if (mine.has(c.entity_id)) r.covers = r.covers.filter(x => x !== c.entity_id);
        else {
          if (other) other.covers = other.covers.filter(x => x !== c.entity_id);
          if (!r.covers.length) r.blackout = c.kind !== "curtain" && c.kind !== "shade";
          r.covers.push(c.entity_id);
        }
        changed(); fill(); update();
      } }), el("span", {}, c.name, el("span", { className: "hint", textContent: notes.join(" · ") }))));
    }), hits.length ? "" : el("p", { className: "hint", textContent: t("no_match") }));
    options.replaceChildren(...(r.covers.length ? [el("label", { className: "check" }, el("input", { type: "checkbox", checked: r.blackout !== false, onchange: e => { r.blackout = e.target.checked; changed(); } }),
      el("span", {}, t("blackout"), el("span", { className: "hint", textContent: t("blackout_h") }))), el("p", { className: "hint", textContent: t(live.shutters.on ? "covers_on" : "covers_off") })] : []));
  };
  const list = el("div"), options = el("div", { className: "cover-options" }), search = el("input", { type: "search", placeholder: t("cover_search"), "aria-label": t("cover_search"), value: coverQuery, style: "width:100%", oninput: e => { coverQuery = e.target.value; fill(); } });
  if (!D.covers.length && !r.covers.length) return [];
  fill();
  body.append(...(D.covers.length > 6 ? [search] : []), list, options);
  return [el("h3", { textContent: t("covers") }), body];
}

/** Sections in the settings tab. */
function shutterSettings() {
  const s = C.settings, f = (key, min, max) => field(t(key), number(s, key, min, max), t(key + "_h"));
  return [
    el("h3", { textContent: t("covers") }),
    ...(hasCovers() ? [
      el("p", { className: "hint", textContent: t("shutters_h") }),
      flag("shutter_light"), flag("shutter_drive", renderPanel),
      ...(s.shutter_drive ? [f("shutter_sun", -18, 20), f("shutter_delay", 0, 240), f("shutter_skip_percent", 0, 100), ...partialSettings()] : []),
      el("div", { className: "field" }, el("span", { textContent: t("entity") }), el("code", { id: "shutter-entity", textContent: live.shutters.helper || t("entity_none") })),
    ] : [el("p", { className: "hint", textContent: t(D.covers.length ? "shutters_choose" : "shutters_none") })]),
    el("h3", { textContent: t("automations") }),
    flag("pause_automations"),
    el("div", { id: "automations" }, automationList()),
  ];
}
/** Closing only part of the way, so some light still shows. */
function partialSettings() {
  const s = C.settings, box = el("div"), chosen = C.rooms.flatMap(r => r.covers ?? []), fixed = D.covers.filter(c => chosen.includes(c.entity_id) && !c.adjustable).map(c => c.name);
  const fill = () => box.replaceChildren(...(s.shutter_partial_percent > 0 ? [
    el("div", { className: "row" }, field(t("shutter_partial_from"), number(s, "shutter_partial_from", 10, 95)), field(t("shutter_partial_to"), number(s, "shutter_partial_to", 10, 95))),
    el("p", { className: "hint", textContent: t("shutter_partial_range_h") }),
    fixed.length ? el("p", { className: "hint", textContent: t("shutter_fixed", { covers: fixed.join(", ") }) }) : ""] : []));
  fill();
  return [field(t("shutter_partial_percent"), number(s, "shutter_partial_percent", 0, 100, 1, fill), t("shutter_partial_percent_h")), box];
}
function automationList() {
  if (!automations) return el("button", { textContent: t("auto_show"), onclick: loadAutomations });
  const box = el("div");
  box.append(el("p", { className: "hint", textContent: t("auto_h") }), ...automations.map(a => {
    const names = a.entities.map(e => [...D.entities, ...D.covers].find(x => x.entity_id === e)?.name ?? e).join(", ");
    const state = a.paused ? t("auto_paused") : a.seen ? t("auto_" + a.seen) : a.on === false ? t("auto_disabled") : "";
    return el("div", { className: "automation" }, field(a.name, select(["auto", "never", "always"].map(m => [m, t("auto_m_" + m)]), C.automations?.[a.entity_id] ?? "auto", v => {
      C.automations ??= {};
      if (v === "auto") delete C.automations[a.entity_id]; else C.automations[a.entity_id] = v;
      changed();
    }), [state, names].filter(Boolean).join(" · ")));
  }), automations.length ? "" : el("p", { className: "hint", textContent: t("auto_none") }), el("button", { textContent: t("auto_refresh"), onclick: loadAutomations }));
  return box;
}
async function loadAutomations() {
  try { await save(); automations = (await api("GET", "automations")).automations; $("automations")?.replaceChildren(automationList()); }
  catch (e) { toast(t("failed", { e: e.message })); }
}

/** Called with every live message. */
function liveShutters() {
  const show = hasCovers();
  $("shutters-label").hidden = !show;
  $("lights-label").textContent = t(show ? "lights" : "simulation");
  $("shutters").checked = live.shutters.on;
  $("shutters").disabled = !live.connected;
  const entity = $("shutter-entity");
  if (entity) entity.textContent = live.shutters.helper || t("entity_none");
  for (const r of C.rooms) {
    const badge = roomNode(r.id)?.querySelector(".cover"), states = (r.covers ?? []).map(c => live.closed[c]);
    if (!badge) continue;
    const state = !states.length ? "" : states.every(s => s === 100) ? "closed" : states.every(s => s == null) ? "unknown" : states.some(s => s > 10) ? "partly" : "open";
    const about = state === "partly" ? `${t("cover_partly")}: ${states.map(s => s == null ? "–" : `${s} %`).join(", ")}` : state ? t("cover_" + state) : "";
    badge.title = about;
    if (badge.dataset.state === state) continue;
    badge.dataset.state = state;
    badge.replaceChildren(...(state ? [svg("svg", { viewBox: "0 0 24 24", role: "img", "aria-label": t("cover_" + state) },
      svg("rect", { x: 3, y: 3, width: 18, height: 18, rx: 2, class: "frame" }), ...(state === "closed" ? [7, 11, 15, 19] : state === "partly" ? [7, 11] : [7]).map(y => svg("line", { x1: 3, x2: 21, y1: y, y2: y })))] : []));
  }
  const paused = live.paused.length;
  $("paused").textContent = paused ? t("n_paused", { n: paused }) : "";
}
$("shutters").onchange = async e => {
  try { await save(); await api("POST", "switch", { on: e.target.checked, part: "shutters" }); }
  catch (err) { e.target.checked = live.shutters.on; toast(t("failed", { e: err.message })); }
};
