"use strict";
/* Dialog that generates curves and values from the lamp history. Shares the helpers of app.js. */
const LEARN_PARTS = ["usage", "stay", "times", "out", "forget", "lamps", "dim"];
let learnInfo = null, learnForm = null, learnShown = null, learnParts = null;

const learnButton = () => el("p", { className: "learn-open" }, el("button", { className: "primary", textContent: t("learn_open"), onclick: openLearn }), el("span", { className: "hint", textContent: t("learn_open_h") }));
const isoDay = (day, shift = 0) => { const d = new Date(day + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + shift); return d.toISOString().slice(0, 10); };
const dayText = day => new Date(day + "T12:00:00Z").toLocaleDateString(document.documentElement.lang, { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

async function openLearn() {
  const box = $("learn");
  if (!box.open) box.showModal();
  learnShown = null;
  box.replaceChildren(learnHead(), el("p", { textContent: t("learn_checking") }));
  try { await settled(); await refreshLearn(); } catch (e) { box.replaceChildren(learnHead(), el("p", { textContent: t("failed", { e: e.message }) })); }
}
async function refreshLearn() {
  learnInfo = await api("GET", "learn");
  learnShown = learnInfo.state;
  drawLearn();
}
/** Called with every live message. */
function liveLearn() {
  const box = $("learn"), now = live.learn;
  if (!box.open || !learnShown || !now) return;
  const busy = s => s === "load" || s === "run";
  if (busy(now.state) && busy(learnShown)) {
    box.querySelector("progress").value = now.progress;
    box.querySelector(".learn-step").textContent = t("learn_" + now.state);
  } else if (now.state !== learnShown) { learnShown = null; refreshLearn().catch(e => toast(t("failed", { e: e.message }))); }
}
const learnHead = () => el("div", { className: "learn-head" }, el("h2", { textContent: t("learn_title") }), el("button", { textContent: "✕", "aria-label": t("close"), onclick: () => $("learn").close() }));
function drawLearn() {
  const body = { load: learnBusy, run: learnBusy, done: learnResult }[learnInfo.state] ?? learnSetup;
  $("learn").replaceChildren(learnHead(), ...body());
  $("learn").scrollTop = 0;
}

/* ---------- period and people ---------- */
function learnSetup() {
  const { oldest, today, trackers } = learnInfo;
  if (!learnForm || learnForm.today !== today) {
    learnForm = { today, zone: C.zones[0]?.id ?? null, from: [oldest ?? isoDay(today, -9), isoDay(today, -27)].sort().at(-1), to: today, per_day: false, people: {} };
    for (const p of C.persons) {        // the same first name or a short form of it is a good guess
      const first = s => s.trim().toLowerCase().split(/\s+/)[0];
      const short = (a, b) => a.length > 2 && b.startsWith(a), mine = first(p.name);
      learnForm.people[p.id] = (trackers.find(x => first(x.name) === mine) ?? trackers.find(x => short(mine, first(x.name)) || short(first(x.name), mine)))?.entity_id ?? "";
    }
  }
  if (!C.zones.some(z => z.id === learnForm.zone)) learnForm.zone = C.zones[0]?.id ?? null;
  const f = learnForm, here = C.persons.filter(p => p.zone === f.zone || !C.zones.length), days = () => Math.round((new Date(f.to) - new Date(f.from)) / 864e5) + 1;
  const date = key => el("input", { type: "date", value: f[key], max: today, onchange: e => { if (e.target.value) { f[key] = e.target.value; if (f.from > f.to) f[key === "from" ? "to" : "from"] = f[key]; } drawLearn(); } });
  const quick = [[7, "learn_1w"], [14, "learn_2w"], [28, "learn_4w"]].filter(([n]) => !oldest || isoDay(today, 1 - n) > oldest).map(([n, key]) => [isoDay(today, 1 - n), key]);
  if (oldest) quick.push([[oldest, isoDay(today, -182)].sort().at(-1), "learn_all"]);
  const hints = [];
  if (learnInfo.error) hints.push(el("p", { className: "learn-error", role: "alert", textContent: L["learn_e_" + learnInfo.error] ?? t("failed", { e: learnInfo.error }) }));
  const known = oldest ? t("learn_oldest", { day: dayText(oldest) }) : learnInfo.history_error ? t("failed", { e: learnInfo.history_error }) : t("learn_no_history");
  return [
    ...hints,
    el("p", { textContent: t("learn_intro") }),
    C.zones.length ? field(t("learn_zone"), select(C.zones.map(z => [z.id, z.name]), f.zone, v => { f.zone = v; drawLearn(); }), t("learn_zone_h")) : null,
    el("h3", { textContent: t("learn_period") }),
    el("div", { className: "row" }, field(t("learn_from"), date("from")), field(t("learn_to"), date("to"))),
    el("div", { className: "chips" }, ...quick.map(([from, key]) => el("button", { textContent: t(key), "aria-pressed": f.from === from && f.to === today, onclick: () => { f.from = from; f.to = today; drawLearn(); } }))),
    el("p", { className: "hint", textContent: `${known} ${oldest && isoDay(today, -20) < oldest ? t("learn_keep") : ""}` }),
    el("p", { className: "hint", textContent: t("learn_which") }),
    trackers.length && here.length ? el("h3", { textContent: t("learn_people") }) : null,
    trackers.length ? el("p", { className: "hint", textContent: t("learn_people_h") }) : null,
    ...(trackers.length ? here.map(p => field(p.name, select([["", t("learn_nobody")], ...trackers.map(x => [x.entity_id, x.name])], f.people[p.id] ?? "", v => { f.people[p.id] = v; }))) : []),
    el("label", { className: "check" }, el("input", { type: "checkbox", checked: f.per_day, onchange: e => { f.per_day = e.target.checked; } }),
      el("span", {}, t("learn_per_day"), el("span", { className: "hint", textContent: t("learn_per_day_h") }))),
    el("div", { className: "learn-buttons" },
      el("button", { className: "primary", textContent: t("learn_start"), disabled: !oldest || !here.length || f.to < oldest || days() > 183, onclick: async e => {
        e.target.disabled = true;
        try {
          await api("POST", "learn", { from: f.from, to: f.to, per_day: f.per_day, zone: f.zone, people: Object.fromEntries(Object.entries(f.people).filter(([id, v]) => v && here.some(p => p.id === id))) });
          await refreshLearn();
        } catch (err) { toast(t("failed", { e: err.message })); e.target.disabled = false; }
      } }),
      learnInfo.backup ? el("button", { textContent: t("learn_restore"), onclick: () => learnWrite("learn/restore", {}, "learn_restored") }) : null),
    learnInfo.brightness ? learnRecord(learnInfo.brightness) : null,
  ].filter(Boolean);
}
/** What the app has written down about the brightness of lamps, and how to get rid of it. */
const learnRecord = ({ since, lamps, bytes }) => el("div", { className: "learn-record" },
  el("p", { className: "hint", textContent: t("learn_record", { date: dayText(since), n: lamps, size: Math.max(1, Math.round(bytes / 1024)).toLocaleString(document.documentElement.lang) }) }),
  el("button", { className: "danger", textContent: t("learn_record_delete"), onclick: async () => {
    if (!confirm(t("learn_record_q"))) return;
    try { Object.assign(learnInfo, await api("DELETE", "learn/brightness")); drawLearn(); } catch (e) { toast(t("failed", { e: e.message })); }
  } }));
function learnBusy() {
  return [
    el("p", { className: "learn-step", role: "status", textContent: t("learn_" + learnInfo.state) }),
    el("progress", { max: 1, value: learnInfo.progress, "aria-label": t("learn_title") }),
    el("p", { className: "hint", textContent: t("learn_wait") }),
    el("div", { className: "learn-buttons" }, el("button", { textContent: t("learn_cancel"), onclick: learnDiscard })),
  ];
}
async function learnDiscard() {
  learnShown = null;
  try { await api("DELETE", "learn"); await refreshLearn(); } catch (e) { toast(t("failed", { e: e.message })); }
}
async function learnWrite(path, body, message) {
  try {
    await settled();
    await api("POST", path, { ...body, rev: D.rev });
    learnParts = null;
    $("learn").close();
    await load();
    toast(t(message));
  } catch (e) {
    if (e.status === 409) { await load(); toast(t("conflict")); await refreshLearn(); } else toast(t("failed", { e: e.message }));
  }
}

/* ---------- result ---------- */
function learnResult() {
  const r = learnInfo.result, p = r.proposal, name = id => room(id)?.name;
  const people = C.persons.filter(x => p.persons[x.id]), tracked = people.filter(x => r.tracked.includes(x.id));
  const lampName = id => D.entities.find(e => e.entity_id === id)?.name ?? id;
  const span = values => {      // same value on several days: "Mo–Fr 07:00"
    const parts = [];
    values.forEach((v, d) => { const last = parts.at(-1); if (last && last.v === v) last.b = d; else parts.push({ a: d, b: d, v }); });
    return parts.map(x => `${dayName(x.a, "short")}${x.b > x.a ? "–" + dayName(x.b, "short") : ""} ${x.v}`).join(", ");
  };
  const forget = Object.entries(p.forget).filter(([id]) => room(id)).sort((a, b) => b[1] - a[1]);
  const about = {
    usage: [t("learn_p_usage")], stay: [t("learn_p_stay")],
    times: people.map(x => `${x.name}: ${t("wake")} ${span(p.persons[x.id].wake)} · ${t("sleep")} ${span(p.persons[x.id].sleep)}`),
    out: tracked.map(x => {
      const v = p.persons[x.id];
      return `${x.name}: ${v.out ? `${v.out_days.map(d => dayName(d, "short") + ((v.out_percent?.[d] ?? 100) < 100 ? ` (${v.out_percent[d]} %)` : "")).join(", ")} ${v.out_from[v.out_days[0]]}–${v.out_to[v.out_days[0]]}` : t("learn_home")} · ${t("learn_errands", { n: v.errand_percent })}`;
    }),
    forget: [forget.map(([id, v]) => `${name(id)} ${v} %`).join(", "), p.settings.forget_minutes ? t("learn_minutes", { n: p.settings.forget_minutes }) : null].filter(Boolean),
    lamps: [t("learn_p_lamps")],
    dim: [Object.entries(p.dim).map(([e, v]) => `${lampName(e)} ${v ? `${v.from}–${v.to} %` : t("learn_dim_none")}`).join(", ")],
  };
  const offered = LEARN_PARTS.filter(k => k === "out" ? tracked.length : k === "lamps" || k === "dim" ? Object.keys(p[k]).length : k === "forget" ? forget.length : true);
  learnParts ??= new Set(offered);
  const take = el("button", { className: "primary", textContent: t("learn_apply"), disabled: !offered.some(k => learnParts.has(k)),
    onclick: () => learnWrite("learn/apply", { parts: offered.filter(k => learnParts.has(k)) }, "learn_applied") });
  const date = ts => new Date(ts * 1000).toLocaleDateString(document.documentElement.lang, { day: "numeric", month: "short", timeZone: D.time_zone });
  const notes = [];
  if (r.skipped.quiet) notes.push(t("learn_n_quiet", { n: r.skipped.quiet }));
  if (r.skipped.ghost) notes.push(t("learn_n_ghost", { n: r.skipped.ghost }));
  if (r.days < 14) notes.push(t("learn_n_few"));
  if (r.timed.length) notes.push(t("learn_n_timed", { lamps: r.timed.map(lampName).join(", ") }));
  if (r.always_on.length) notes.push(t("learn_n_always", { lamps: r.always_on.map(lampName).join(", ") }));
  if (r.never_on.length) notes.push(t("learn_n_never", { lamps: r.never_on.map(lampName).join(", ") }));
  if (r.dim_unknown?.length && r.dim_since) notes.push(t("learn_n_dim", { date: date(Date.parse(r.dim_since) / 1000 + 43200), lamps: r.dim_unknown.map(lampName).join(", ") }));
  const unseen = r.unseen.map(name).filter(Boolean);
  if (unseen.length) notes.push(t("learn_n_unseen", { rooms: unseen.join(", ") }));
  if (tracked.some(x => p.persons[x.id].out || p.persons[x.id].errand_percent) && !C.rooms.some(x => x.type === "door")) notes.push(t("warn_door"));
  const score = r.compare.score, charts = Object.entries(r.compare.rooms).filter(([id, v]) => room(id) && v.real.some(x => x != null));
  return [
    el("p", { textContent: t("learn_done", { days: r.days, from: date(r.from), to: date(r.to - 1) }) }),
    charts.length ? el("div", { className: "learn-score" }, el("span", { textContent: t("learn_score") }), el("strong", { textContent: `${score.before} % → ${score.after} %` }), el("span", { className: "hint", textContent: t(score.after < score.before ? "learn_score_worse" : "learn_score_h") })) : null,
    charts.length ? el("h3", { textContent: t("learn_light") }) : null,
    charts.length ? el("p", { className: "legend" }, el("i", { className: "real" }), t("learn_real"), el("i", { className: "sim" }), t("learn_sim")) : null,
    charts.length ? el("div", { className: "learn-charts" }, ...charts.map(([id, v]) => lightChart(name(id), v))) : null,
    el("h3", { textContent: t("learn_take") }),
    ...offered.map(k => el("label", { className: "check" }, el("input", { type: "checkbox", checked: learnParts.has(k), onchange: e => { if (e.target.checked) learnParts.add(k); else learnParts.delete(k); take.disabled = !offered.some(x => learnParts.has(x)); } }),
      el("span", {}, t("learn_t_" + k), ...about[k].map(line => el("span", { className: "hint", textContent: line }))))),
    notes.length ? el("h3", { textContent: t("learn_notes") }) : null,
    notes.length ? el("ul", { className: "learn-notes" }, ...notes.map(n => el("li", { textContent: n }))) : null,
    el("div", { className: "learn-buttons" }, take, el("button", { textContent: t("learn_discard"), onclick: () => { learnParts = null; learnDiscard(); } })),
    el("p", { className: "hint", textContent: t("learn_apply_h") }),
  ].filter(Boolean);
}
/** Share of time with light over the day, noon in the middle left out if it is always bright then. */
function lightChart(title, { real, after }) {
  const W = 300, H = 104, X0 = 30, X1 = 292, Y0 = 8, Y1 = 82, px = s => X0 + s / 48 * (X1 - X0), py = v => Y1 - v * (Y1 - Y0);
  const line = (values, cls) => {
    let d = "", open = false;
    values.forEach((v, s) => { if (v == null) { open = false; return; } d += `${open ? "L" : "M"}${px(s + 0.5).toFixed(1)} ${py(v).toFixed(1)}`; open = true; });
    return svg("path", { class: cls, d });
  };
  const label = (x, y, anchor, text) => svg("text", { x, y, "text-anchor": anchor }, text), parts = [], cross = svg("line", { class: "cross", y1: Y0, y2: Y1, visibility: "hidden" });
  for (let s = 0, a; s < 48; s++) if (real[s] == null) {
    for (a = s; s < 47 && real[s + 1] == null; s++);
    parts.push(svg("rect", { class: "bright", x: px(a), y: Y0, width: px(s + 1) - px(a), height: Y1 - Y0 }));
  }
  for (const v of [0, 0.5, 1]) parts.push(svg("line", { class: "grid", x1: X0, x2: X1, y1: py(v), y2: py(v) }), label(X0 - 4, py(v) + 4, "end", v * 100));
  for (let h = 0; h <= 24; h += 6) parts.push(label(px(h * 2), Y1 + 15, "middle", h));
  const chart = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": title }, ...parts, line(real, "real"), line(after, "sim"), cross);
  const value = el("figcaption", {}, el("b", { textContent: title }), el("span", { className: "hint" })), pct = v => v == null ? "–" : `${Math.round(v * 100)} %`;
  chart.onpointermove = chart.onpointerdown = e => {
    const b = chart.getBoundingClientRect(), s = Math.min(47, Math.max(0, Math.floor(((e.clientX - b.left) * W / b.width - X0) / (X1 - X0) * 48)));
    cross.setAttribute("x1", px(s + 0.5)); cross.setAttribute("x2", px(s + 0.5)); cross.setAttribute("visibility", "visible");
    value.lastChild.textContent = real[s] == null ? `${hhmm(s / 2)} · ${t("learn_bright")}` : `${hhmm(s / 2)} · ${t("learn_real")} ${pct(real[s])} · ${t("learn_sim")} ${pct(after[s])}`;
  };
  chart.onpointerleave = () => { cross.setAttribute("visibility", "hidden"); value.lastChild.textContent = ""; };
  return el("figure", {}, value, chart);
}
