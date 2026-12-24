"use strict";
/* When lamps may be on: darkness and hours, for the whole home or different in a zone. Shares the helpers of app.js. */
/** A rule of owner (C or a zone). choices: [value, text, make]; "same" is only offered to zones. */
function ruleField(owner, key, label, choices, hint, body) {
  const box = el("div", { className: "rule-field" }), zone = owner === C ? "" : owner.id;
  const draw = () => {
    const own = key in owner.rules, value = owner.rules[key], now = !own ? "same" : value == null ? "none" : "own";
    const options = [...(zone ? [["same", t("rules_same")]] : []), ...choices];
    box.replaceChildren(field(label, select(options, now, v => {
      if (v === "same") delete owner.rules[key]; else if (v === "none") owner.rules[key] = null;
      if (v !== "own") { changed(); draw(); return; }
      body.start(owner, done => { if (done) { owner.rules[key] = done; changed(); } draw(); }, box);
    }), hint), ...(now === "own" ? body.edit(value, draw, zone) : []));
  };
  draw();
  return box;
}
const DARKNESS = {
  async start(owner, done, box) {
    if (!allEntities) await loadEntities();
    if (!allEntities) { done(); return; }
    box.append(entityPicker(e => {
      const numeric = e.unit && Number.isFinite(+e.state);
      done({ entity: e.entity_id, op: numeric ? "below" : "is", value: numeric ? e.kind === "illuminance" ? "50" : e.state : e.options.includes("below_horizon") ? "below_horizon" : e.kind === "light" ? "off" : e.options.includes("on") ? "on" : e.state });
    }, () => done(), e => e.kind === "illuminance" || e.kind === "light" || e.entity_id === "sun.sun"));
    box.querySelector(".picker input").focus();
  },
  edit(value, draw, zone) {
    if (!allEntities) loadEntities().then(() => { if (allEntities) draw(); });
    const now = el("p", { className: "hint darkness-now" });
    now.dataset.zone = zone;
    setTimeout(liveRules);
    return [ruleCondition(value, "", null, draw), now];
  },
};
const WINDOW = {
  start(owner, done) { done({ days: [0, 1, 2, 3, 4, 5, 6], from: week("16:30"), to: week("23:30") }); },
  edit(w) {
    return [dayTable(w, [[t("window_from"), "from", timeCell], [t("window_to"), "to", timeCell]], changed, { check: {
      get: d => d == null ? w.days.length === 7 : w.days.includes(d),
      set: (d, on) => { w.days = d == null ? (on ? [0, 1, 2, 3, 4, 5, 6] : []) : on ? [...w.days, d].sort() : w.days.filter(x => x !== d); },
    } }), el("p", { className: "hint", textContent: t("window_h") })];
  },
};
function lightRules(owner) {
  owner.rules ??= {};
  return [ruleField(owner, "darkness", t("darkness"), [["none", t("darkness_sun")], ["own", t("darkness_sensor")]], t("darkness_h"), DARKNESS),
    ruleField(owner, "window", t("window"), [["none", t("window_always")], ["own", t("window_hours")]], "", WINDOW), ...(owner !== C && hasCovers() ? [earliestRule(owner)] : [])];
}
/** Called with every live message. */
function liveRules() {
  for (const p of document.querySelectorAll(".darkness-now")) {
    const now = live.darkness[p.dataset.zone];
    p.textContent = now === undefined ? "" : t(now === null ? "darkness_unknown" : now ? "darkness_yes" : "darkness_no");
  }
}
