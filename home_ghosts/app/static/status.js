"use strict";
/* The page opens with what is going on right now and nothing to change by accident. "Edit" brings the tools and settings. Shares the helpers of app.js. */
function setEditing(on) {
  if (!on && $("content").contains(document.activeElement)) document.activeElement.blur();         // fields that take over what was typed when they are left
  settle(); gesture = null; pointers.clear();
  editing = on;
  meddling = false;
  connecting = false; connectFrom = selected = selectedLink = null;
  render();
  $("content").scrollTop = 0;
  if (!on) save();
}
function showMode() {
  document.body.classList.toggle("editing", editing);
  document.body.classList.toggle("meddling", meddling);
  $("edit").textContent = t(editing ? "done" : "edit");
  $("edit").classList.toggle("primary", editing);
}
const statusPanel = () => [el("p", { id: "day-hint", hidden: true }), el("div", { id: "now" }), el("h3", { textContent: t("tab_log") }), el("ul", { className: "log", id: "log" })];

/** Who is where, and which lamps are on. Called with every live message. */
function liveStatus() {
  const box = $("now");
  if (!box) return;
  const lines = (live.sim?.people ?? []).map(p => [p, C.persons.find(c => c.id === p.id)]).filter(x => x[1]).map(([p, c]) => ({ color: c.color, short: p.sleep ? "z" : shortName(c, 1),
    text: t(p.sleep ? "left_sleep" : p.out ? "left_out" : "left_stay", { person: c.name, time: countdown(p.until - live.sim.now) }), where: p.out ? "" : room(p.room)?.name ?? "" }));
  const on = new Set(live.on), lit = C.rooms.map(r => [r.name, r.lamps.filter(l => on.has(l.entity_id)).map(l => shortLamp(lampName(l.entity_id), r.name))]).filter(([, lamps]) => lamps.length);
  const key = JSON.stringify([lines, lit]);
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  const line = (first, text, more) => el("div", { className: "now-line" }, first, el("div", {}, el("span", { textContent: text }), more && el("span", { className: "hint", textContent: more })));
  box.replaceChildren(...(lines.length ? [el("h3", { textContent: t("tab_persons") }), ...lines.map(p => {
    const color = rgb(p.color) ?? [120, 120, 140], badge = el("span", { className: "ghost", textContent: p.short, "aria-hidden": "true" });
    badge.style.setProperty("--c", p.color);
    badge.style.setProperty("--name", contrast(color, [255, 255, 255]) >= 2.4 ? "#fff" : "rgb(35 32 46)");
    return line(badge, p.text, p.where);
  })] : []), el("h3", { textContent: L.home_assistant.lamps }), ...(lit.length ? lit.map(([name, lamps]) => line(null, name, lamps.join(", "))) : [el("p", { className: "hint", textContent: t("n_none") })]));
}
$("edit").onclick = () => setEditing(!editing);
