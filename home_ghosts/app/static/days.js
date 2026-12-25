"use strict";
/* Days that count as another weekday, e.g. a public holiday as a Sunday. Shares the helpers of app.js. */
/** Date where the home is, days from now or from a time in seconds, as in the setup: 2026-12-25. */
function dateAt(days = 0, from = Date.now() / 1000) {
  const today = new Date(from * 1000).toLocaleDateString("sv-SE", { timeZone: D.time_zone });
  return days ? new Date(Date.parse(today) + days * 864e5).toISOString().slice(0, 10) : today;
}
const ownWeekday = date => (new Date(date).getUTCDay() + 6) % 7;
function daySettings() {
  const box = el("div", { className: "special-days" });
  const row = (date, i) => {
    const own = ownWeekday(date), lang = document.documentElement.lang, name = el("span");
    if (i < 2) name.append(el("b", { textContent: new Intl.RelativeTimeFormat(lang, { numeric: "auto" }).format(i, "day") }), " · ");
    name.append(new Date(date).toLocaleDateString(lang, { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" }));
    const line = el("label", { className: "special-day" }, name, select([["", t("special_usual")], ...[0, 1, 2, 3, 4, 5, 6].filter(d => d !== own).map(d => [d, dayName(d, "long")])], C.day_as[date] ?? "", v => {
      if (v === "") delete C.day_as[date]; else C.day_as[date] = +v;
      line.classList.toggle("other", v !== "");
      changed(); liveDays();
    }));
    line.classList.toggle("other", date in C.day_as);
    return line;
  };
  const draw = () => {
    const dates = Array.from({ length: C.settings.days_ahead }, (_, i) => dateAt(i));
    box.dataset.from = dates[0];
    box.replaceChildren(...[...dates, ...Object.keys(C.day_as).filter(d => d > dates.at(-1)).sort()].map(row));       // later ones that are set stay visible
  };
  box.redraw = draw;
  draw();
  return [el("h3", { textContent: t("special_days") }), el("p", { className: "hint", textContent: t("special_days_h") }), box, field(t("days_ahead"), number(C.settings, "days_ahead", 1, 60, 1, draw))];
}
/** Called with every live message: today's entry while only looking, and the list after midnight. */
function liveDays() {
  const list = document.querySelector(".special-days"), hint = $("day-hint");
  if (list && list.dataset.from !== dateAt() && !list.contains(document.activeElement)) list.redraw();
  if (!hint) return;
  const as = C.day_as[dateAt(0, live.sim?.now)];
  hint.hidden = as === undefined;
  hint.textContent = as === undefined ? "" : t("special_today", { day: dayName(as, "long") });
}
