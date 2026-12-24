"use strict";
/* Where problems are reported. Shares the helpers of app.js. */
function problemSettings() {
  const s = C.settings, known = D.notify.some(n => n.id === s.notify), more = el("div");
  const show = () => { more.hidden = s.notify === "off"; };
  const label = n => n.name === n.id ? n.id : `${n.name} (${n.id})`;
  more.append(field(t("notify_level"), select(["warning", "info"].map(k => [k, t("notify_level_" + k)]), s.notify_level, v => { s.notify_level = v; changed(); }), t("notify_level_h")),
    field(t("notify_hours"), number(s, "notify_hours", 1, 168)),
    el("p", {}, el("button", { textContent: t("notify_test"), onclick: async () => {
      try { await settled(); await api("POST", "notify_test", {}); toast(t("notify_sent")); } catch (e) { toast(t("failed", { e: e.message })); }
    } })));
  show();
  return [el("h3", { textContent: t("problems") }),
    field(t("notify"), select([["persistent", t("notify_persistent")], ...D.notify.map(n => [n.id, label(n)]), ...(!known && s.notify.includes(".") ? [[s.notify, `${s.notify} (${t("missing")})`]] : []), ["off", t("notify_off")]], s.notify, v => { s.notify = v; changed(); show(); }), t("notify_h")), more];
}
