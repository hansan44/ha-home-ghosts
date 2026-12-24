"use strict";
/* The main switch, or that of a zone, follows other entities of Home Assistant. Shares the helpers of app.js. */
let allEntities = null, adding = null;       // adding: the group that gets a new condition
let entitiesAt = 0, entitiesLoading = null;

const stateName = s => L.states[s] ?? s;
const followSettings = () => [el("h3", { textContent: t("follow") }), el("p", { className: "hint", textContent: t("follow_h") }), ...followEditor(C.follow, "")];
/** f: { on, rule } of the main switch or, with its id, of a zone. */
function followEditor(f, zone) {
  const box = el("div", { className: "follow" });
  box.dataset.zone = zone;
  const redraw = () => {
    box.replaceChildren(
      el("label", { className: "check" }, el("input", { type: "checkbox", checked: f.on, onchange: e => { f.on = e.target.checked; changed(); liveFollow(); } }),
        el("span", {}, t("follow_on"), el("span", { className: "hint", textContent: t("follow_on_h") }))),
      ruleGroup(f.rule, "", null, redraw), el("p", { className: "follow-result" }));
    liveFollow();
  };
  redraw();
  if (!allEntities) loadEntities().then(() => { if (box.isConnected) redraw(); });
  return [box];
}
/** Everything there is in Home Assistant, with the states to choose from. A list that is a few seconds old will do, unless something has just been created. */
async function loadEntities(anew = false) {
  if (anew) await entitiesLoading;
  else if (allEntities && Date.now() - entitiesAt < 10000) return;
  await (entitiesLoading ??= (async () => {
    try { allEntities = await api("GET", "entities"); entitiesAt = Date.now(); } catch (e) { toast(t("failed", { e: e.message })); }
    entitiesLoading = null;
  })());
}
/** An entity of a condition and what it says now. The list is only as new as when it was loaded; the entities in use come with every live message. */
function entityNow(id) {
  const known = allEntities?.find(e => e.entity_id === id), state = live.states?.[id] === undefined ? known?.state : live.states[id];
  if (state != null) return `${id} · ${t("rule_now", { state: stateName(state) })}${known?.unit ? " " + known.unit : ""}`;
  return allEntities || live.states?.[id] === null ? `${id} (${t("missing")})` : id;
}
const entityName = id => [...allEntities ?? [], ...live.entities].find(e => e.entity_id === id)?.name ?? id;
const mark = position => { const m = el("span", { className: "met" }); m.dataset.part = position; return m; };

/** A group of conditions, with groups inside. */
function ruleGroup(node, position, parent, redraw) {
  const edit = () => { changed(); redraw(); }, depth = position ? position.split(".").length : 0;
  const kind = select([["and", t("rule_and")], ["or", t("rule_or")], ["not", t("rule_not")]], node.type, v => { node.type = v; edit(); });
  kind.setAttribute("aria-label", t("rule_kind"));
  const people = (allEntities ?? []).filter(e => e.entity_id.startsWith("person."));
  return el("div", { className: "rule" },
    el("div", { className: "rule-head" }, parent && mark(position), kind, parent && el("button", { className: "danger", textContent: "×", "aria-label": t("rule_remove_group"), onclick: () => { parent.items.splice(parent.items.indexOf(node), 1); edit(); } })),
    ...node.items.flatMap((item, i) => {
      const at = position ? `${position}.${i}` : `${i}`;
      return [i ? el("div", { className: "rule-link", textContent: t(node.type === "and" ? "rule_word_and" : "rule_word_or") }) : null, item.items ? ruleGroup(item, at, node, redraw) : ruleCondition(item, at, node, redraw)];
    }).filter(Boolean),
    adding === node ? entityPicker(e => {
      adding = null;
      const value = e.options.includes("home") ? "home" : e.options.includes("on") ? "on" : e.state;
      node.items.push({ entity: e.entity_id, op: e.unit && Number.isFinite(+e.state) ? "above" : "is", value, minutes: 0 }); edit();
    }, () => { adding = null; redraw(); }) : el("div", { className: "chips uses" },
      el("button", { textContent: t("rule_add"), disabled: !allEntities || node.items.length >= 30, onclick: () => { adding = node; redraw(); $("entity-search")?.focus(); } }),
      depth < 3 ? el("button", { textContent: t("rule_add_group"), onclick: () => { const next = { type: node.type === "and" ? "or" : "and", items: [] }; node.items.push(next); edit(); } }) : null,
      !parent && !node.items.length && people.length ? el("button", { textContent: t("rule_nobody"), onclick: () => { node.type = "and"; node.items = people.map(p => ({ entity: p.entity_id, op: "not", value: "home", minutes: 10 })); edit(); } }) : null));
}
/** parent: the group it is in, null for a condition on its own, which cannot be removed and has no minimum time. */
function ruleCondition(c, position, parent, redraw) {
  const known = allEntities?.find(e => e.entity_id === c.entity), numeric = c.op === "above" || c.op === "below", edit = () => { changed(); redraw(); };
  const op = select([["is", t("op_is")], ["not", t("op_not")], ["above", t("op_above")], ["below", t("op_below")]], c.op, v => {
    const number = v === "above" || v === "below";
    if (number && !Number.isFinite(parseFloat(c.value))) c.value = Number.isFinite(parseFloat(known?.state)) ? known.state : "0";
    c.op = v; edit();
  });
  op.setAttribute("aria-label", t("rule_compare"));
  const free = () => {
    const input = el("input", numeric ? { type: "number", step: "any", value: c.value } : { type: "text", maxLength: 255, value: c.value });
    input.onchange = () => { if (input.value.trim()) { c.value = input.value.trim(); changed(); liveFollow(); } else input.value = c.value; };
    return input;
  };
  const options = known ? [...new Set([...known.options, c.value])] : [c.value];
  const value = numeric || !known?.options.length ? free() : select([...options.map(o => [o, stateName(o)]), ["\u0000", t("rule_other")]], c.value, v => {
    if (v === "\u0000") { const input = free(); input.value = ""; value.replaceWith(input); input.focus(); } else { c.value = v; changed(); liveFollow(); }
  });
  value.setAttribute("aria-label", t("rule_value"));
  const now = el("span", { className: "hint", textContent: entityNow(c.entity) });
  now.dataset.now = c.entity;
  return el("div", { className: "condition" },
    el("div", { className: "rule-head" }, parent && mark(position), el("span", {}, known?.name ?? c.entity, now),
      parent && el("button", { className: "danger", textContent: "×", "aria-label": `${t("remove")}: ${known?.name ?? c.entity}`, onclick: () => { parent.items.splice(parent.items.indexOf(c), 1); edit(); } })),
    el("div", { className: "row" }, op, value),
    parent && el("label", { className: "rule-for" }, t("rule_for"), number(c, "minutes", 0, 10080), t("rule_minutes")));
}
/** wanted(e): what is offered before anything is typed. */
function entityPicker(done, cancel, wanted = e => ["person", "group", "input_boolean", "alarm_control_panel"].includes(e.entity_id.split(".")[0])) {
  const list = el("div", { className: "entity-hits" }), search = el("input", { type: "search", id: "entity-search", placeholder: t("rule_search"), "aria-label": t("rule_search") });
  const fill = () => {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    const hits = allEntities.filter(e => words.length ? words.every(w => `${e.name} ${e.entity_id}`.toLowerCase().includes(w)) : wanted(e));
    list.replaceChildren(...hits.slice(0, 40).map(e => el("button", { onclick: () => done(e) }, el("span", {}, e.name, el("span", { className: "hint", textContent: `${e.entity_id} · ${stateName(e.state)}` })))),
      hits.length ? "" : el("p", { className: "hint", textContent: t("no_match") }), hits.length > 40 ? el("p", { className: "hint", textContent: t("more_lamps", { n: hits.length - 40 }) }) : "");
  };
  search.oninput = fill; fill();
  loadEntities().then(() => { if (list.isConnected) fill(); });          // something may have been added since the last time
  search.onkeydown = e => { if (e.key === "Escape") cancel(); };
  return el("div", { className: "picker" }, el("div", { className: "rule-head" }, search, el("button", { textContent: t("learn_cancel"), onclick: cancel })), list);
}
/** Called with every live message: what is met at the moment. */
function liveFollow() {
  for (const hint of document.querySelectorAll("[data-now]")) {
    const text = entityNow(hint.dataset.now);
    if (hint.textContent !== text) hint.textContent = text;
  }
  for (const box of document.querySelectorAll(".follow")) showFollow(box, box.dataset.zone ? zoneOf(box.dataset.zone)?.follow : C.follow, box.dataset.zone ? live.zones[box.dataset.zone]?.follow : live.follow);
}
function showFollow(box, setup, now) {
  if (!setup || !now) return;
  const line = box.querySelector(".follow-result");
  box.querySelectorAll(".met").forEach(m => {
    const met = now.parts[m.dataset.part] ?? null, about = t(met === null ? "met_unknown" : met ? "met_yes" : "met_no");
    m.className = `met ${met === null ? "unknown" : met ? "yes" : "no"}`; m.textContent = met === null ? "?" : met ? "✓" : "–";
    if (m.title !== about) { m.title = about; m.setAttribute("aria-label", about); }
  });
  const result = now.result;
  line.textContent = setup.rule.items.length ? t((box.dataset.zone ? "zone_" : "") + (result === null ? "follow_unknown" : setup.on ? result ? "follow_yes" : "follow_no" : result ? "follow_would_yes" : "follow_would_no")) : "";
}
