"use strict";
/* Do the lamps work? The lamp check, and watching their consumption. Shares the helpers of app.js. */
const CHECK_CODES = ["ok", "no_load", "does_not_switch", "unavailable", "not_measurable"];

async function startCheck(zone) {
  if (!confirm(t("check_q"))) return;
  try { await settled(); await api("POST", "check", { zone }); } catch (e) { toast(e.status === 409 ? t("check_busy") : t("failed", { e: e.message })); }
}
const checkButton = zone => el("button", { className: "check-start", textContent: t(zone ? "check_zone" : "check_start"), onclick: () => startCheck(zone ?? null) });

/** Section in the settings tab. */
function checkSettings() {
  const s = C.settings, more = el("div", { className: "sub" }), show = () => { more.hidden = !s.check_power; renderNotes(); };
  more.append(field(t("min_power"), number(s, "min_power", 0.1, 100, "any"), t("min_power_h")), field(t("power_wait"), number(s, "power_wait", 10, 3600), t("power_wait_h")));
  const box = [el("h3", { textContent: t("check") }), flag("check_power", show), more,
    el("p", { className: "hint", textContent: t("check_h") }), el("p", {}, checkButton()), el("div", { id: "check-result" }), flag("check_at_start")];
  more.hidden = !s.check_power;
  return box;
}
/** Called with every live message. */
function liveCheck() {
  document.querySelectorAll(".check-start").forEach(b => { b.disabled = !live.connected || !!live.check.phase || live.live || !C.rooms.some(r => r.lamps.length); });
  const box = $("check-result"), { phase, result } = live.check, key = JSON.stringify(live.check);
  if (!box || box.dataset.key === key) return;
  box.dataset.key = key;
  if (phase) { box.replaceChildren(el("p", { role: "status", textContent: t("check_" + phase) })); return; }
  if (!result) { box.replaceChildren(); return; }
  const of = code => Object.entries(result.lamps).filter(([, r]) => r === code).map(([e]) => lampName(e)), when = new Date(result.time);
  box.replaceChildren(el("p", { textContent: t("check_done", { when: when.toLocaleString(document.documentElement.lang, { dateStyle: "short", timeStyle: "short", timeZone: D.time_zone }) }) + (result.zones?.length ? ` · ${result.zones.join(", ")}` : "") }),
    el("ul", { className: "check-list" }, ...CHECK_CODES.map(code => [code, of(code)]).filter(([, lamps]) => lamps.length).map(([code, lamps]) => el("li", { className: code },
      el("b", { textContent: `${lamps.length} × ${t("check_" + code)}` }), el("span", { className: "hint", textContent: lamps.join(", ") })))));
}
