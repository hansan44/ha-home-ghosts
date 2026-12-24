"use strict";
/* Real people take precedence over the ghosts. Shares the helpers of app.js. */
/** Entities somebody has chosen, with a button for more. list: { get(), set(entities) }, wanted(e): what is offered first. */
function entityList({ get, set, wanted, add, row = () => null }) {
  const box = el("div", { className: "entity-list" });
  const draw = () => {
    box.replaceChildren(...get().map(item => {
      const id = item.entity ?? item, more = row(item, draw);
      return el("div", {}, el("div", { className: "linked" }, el("span", {}, entityName(id), el("span", { className: "hint", textContent: allEntities && !allEntities.some(e => e.entity_id === id) ? `${id} (${t("missing")})` : id })),
        el("button", { className: "danger", textContent: "×", "aria-label": `${t("remove")}: ${entityName(id)}`, onclick: () => { set(get().filter(x => x !== item)); changed(); draw(); } })), more);
    }), el("button", { textContent: add, onclick: async () => {
      if (!allEntities) await loadEntities();
      if (!allEntities) return;
      box.lastChild.replaceWith(entityPicker(e => { if (!get().some(x => (x.entity ?? x) === e.entity_id)) { set([...get(), e.entity_id]); changed(); } draw(); }, draw, wanted));
      box.querySelector(".picker input").focus();
    } }));
  };
  draw();
  if (get().length && !allEntities) loadEntities().then(() => { if (box.isConnected && allEntities) draw(); });
  return box;
}
const PRESENCE = ["motion", "occupancy", "presence", "moving"];
/** Sensors of a room, those whose name fits first. */
function presencePanel(r) {
  r.presence ??= [];
  return [el("h3", { textContent: t("presence") }), entityList({ get: () => r.presence, set: v => { r.presence = v; }, add: t("presence_add"),
    wanted: e => PRESENCE.includes(e.kind) }), el("p", { className: "hint", textContent: t("presence_h") })];
}
const homeList = owner => { owner.home ??= []; return entityList({ get: () => owner.home, set: v => { owner.home = v; }, add: t("home_add"), wanted: e => /^(person|group|device_tracker)\./.test(e.entity_id) }); };
function presenceSettings() {
  return [el("h3", { textContent: t("real_people") }), el("div", { className: "field" }, el("span", { textContent: t("home_pause") }), homeList(C), el("em", { textContent: t("home_pause_h") })),
    field(t("presence_hold"), number(C.settings, "presence_hold", 0, 240), t("presence_hold_h")), flag("respect_hand")];
}
