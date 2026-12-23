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
  ];
}
/** Closing only part of the way, so some light still shows. */
function partialSettings() {
  const s = C.settings, box = el("div"), chosen = C.rooms.flatMap(r => r.covers ?? []), fixed = D.covers.filter(c => chosen.includes(c.entity_id) && !c.adjustable).map(c => c.name);
  const fill = () => box.replaceChildren(...(s.shutter_full_percent < 100 ? [
    el("div", { className: "row" }, field(t("shutter_partial_from"), number(s, "shutter_partial_from", 10, 95)), field(t("shutter_partial_to"), number(s, "shutter_partial_to", 10, 95))),
    el("p", { className: "hint", textContent: t("shutter_partial_range_h") }),
    fixed.length ? el("p", { className: "hint", textContent: t("shutter_fixed", { covers: fixed.join(", ") }) }) : ""] : []));
  fill();
  return [field(t("shutter_full_percent"), number(s, "shutter_full_percent", 0, 100, 1, fill), t("shutter_full_percent_h")), box];
}

/* ---------- automations ---------- */
const lampName = e => [...D.entities, ...D.covers].find(x => x.entity_id === e)?.name ?? e;
const reason = r => t(r.n === 1 && L["a_" + r.code + "_1"] ? `a_${r.code}_1` : r.code === "ago" && r.n === 0 ? "a_today" : "a_" + r.code, r);
/** Off while the simulation is running, or back to normal. */
function setMode(a, mode) {
  C.automations ??= {};
  if (mode) C.automations[a.entity_id] = mode; else delete C.automations[a.entity_id];
  changed();
}
function automationSettings() {
  if (!automations && live.connected) loadAutomations();
  return [
    el("h3", { textContent: t("automations") }),
    el("p", { className: "hint", textContent: t("auto_h") }),
    flag("pause_automations", () => $("automations")?.replaceChildren(automationList())),
    el("div", { id: "automations" }, automationList()),
  ];
}
function automationRow(a) {
  const mode = C.automations?.[a.entity_id], level = a.score >= advised ? "high" : a.score >= 30 ? "mid" : "low", again = () => $("automations")?.replaceChildren(automationList());
  const now = a.paused ? t("auto_paused") : a.seen && a.seen !== "off" ? t("auto_" + a.seen) : "", why = [now, ...a.reasons.map(reason)].filter(Boolean).join(" · ");
  const input = el("input", { type: "checkbox", role: "switch", checked: mode === "always" && !a.locked, disabled: a.locked, onchange: e => { setMode(a, e.target.checked && "always"); again(); } });
  return el("div", { className: "automation" },
    el("label", { className: "switch" }, el("span", { textContent: a.name }), input, el("i")),
    a.entities.length || a.score ? el("div", { className: "score " + level, title: t("score_h") }, el("span", { className: "bar", "aria-hidden": "true" }, el("i", { style: `width:${a.score}%` })), el("strong", { textContent: a.score, "aria-label": `${t("score")} ${a.score}` }), el("span", { textContent: t("score_" + level) })) : "",
    why && el("p", { className: "hint", textContent: why }),
    a.entities.length ? el("p", { className: "hint", textContent: t("auto_lamps", { lamps: a.entities.slice(0, 5).map(lampName).join(", ") + (a.entities.length > 5 ? ` +${a.entities.length - 5}` : "") }) }) : "",
    C.settings.pause_automations && mode !== "always" && !a.locked && (a.entities.length || a.seen) ? el("label", { className: "check" }, el("input", { type: "checkbox", checked: mode === "never", onchange: e => setMode(a, e.target.checked && "never") }), el("span", { textContent: t("auto_m_never") })) : "");
}
function automationList() {
  if (!automations) return el("p", { className: "hint", textContent: t("auto_load") });
  const chosen = a => C.automations?.[a.entity_id] === "always", box = el("div");
  const main = automations.filter(a => a.entities.length || a.seen || a.paused || a.locked || a.score || C.automations?.[a.entity_id]), rest = automations.filter(a => !main.includes(a));
  const open = main.filter(a => a.score >= advised && !chosen(a) && !a.locked && a.on !== false && C.automations?.[a.entity_id] !== "never");
  if (open.length) box.append(el("button", { className: "primary", textContent: t(open.length === 1 ? "auto_take_1" : "auto_take", { n: open.length }), onclick: () => { open.forEach(a => setMode(a, "always")); $("automations").replaceChildren(automationList()); } }));
  box.append(...main.map(automationRow), main.length ? "" : el("p", { className: "hint", textContent: t("auto_none") }));
  if (rest.length) {
    const more = el("details", { className: "copy", open: restOpen, ontoggle: e => { restOpen = e.target.open; } }, el("summary", { textContent: t("auto_rest", { n: rest.length }) }), ...rest.map(automationRow));
    box.append(more);
  }
  box.append(el("button", { textContent: t("auto_refresh"), onclick: loadAutomations }));
  return box;
}
let loadingAutomations = false, advised = 60, restOpen = false;
async function loadAutomations() {
  if (loadingAutomations) return;
  loadingAutomations = true;
  try {
    await save();
    const found = await api("GET", "automations");
    automations = found.automations; advised = found.recommended;
    $("automations")?.replaceChildren(automationList());
  } catch (e) { toast(t("failed", { e: e.message })); }
  loadingAutomations = false;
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
