"use strict";
/* Teasing the ghosts: lamps, shutters and music of a room by hand, while the simulation or a preview is running. Shares the helpers of app.js. */
let meddling = false;
const asked = new Map();                       // entity -> { value, until }: what was just chosen counts until it has happened

function setMeddling(on) {
  if (on && !live.meddle) { toast(t(live.restoring || live.check?.phase ? "meddle_wait" : "meddle_off")); return; }
  if (editing) setEditing(false);
  meddling = on;
  selected = null;
  asked.clear();
  render();
  $("content").scrollTop = 0;
}
$("meddle").onclick = () => setMeddling(!meddling);

/** What is really the case, or what was chosen a moment ago. */
function wished(entity, value) {
  const wish = asked.get(entity);
  if (!wish) return value;
  if (JSON.stringify(wish.value) === JSON.stringify(value) || Date.now() > wish.until) { asked.delete(entity); return value; }
  return wish.value;
}
async function meddle(entity, value, body) {
  asked.set(entity, { value, until: Date.now() + 5000 });
  liveMeddle();
  try { await api("POST", "meddle", { entity, ...body }); }
  catch (e) {
    asked.delete(entity);
    liveMeddle();
    const texts = { off: "meddle_off", part: "meddle_part", occupied: "meddle_occupied", quiet: "meddle_quiet", busy: "music_busy", missing: "missing", blocked: "meddle_blocked" };
    toast(e.message in texts ? t(texts[e.message], { what: e.what }) : t("failed", { e: e.message }));
  }
}

function meddlePanel() {
  const r = room(selected), can = live.meddle, more = [el("h3", { textContent: t("tab_log") }), el("ul", { className: "log", id: "log" })];
  if (!can) return [el("p", { className: "hint", textContent: t("meddle_off") }), ...more];
  if (!r) return [el("p", { textContent: t("meddle_h") }), el("p", { className: "hint", textContent: t("meddle_h2") }), ...more];
  const parts = [], covers = r.covers ?? [], music = r.speaker ? r.music ?? [] : [];
  const about = part => can[part] ? [] : [el("p", { className: "hint", textContent: t("meddle_part") })];
  if (r.lamps.length) parts.push(el("h3", { textContent: t("lights") }), ...about("lamps"), ...r.lamps.map(({ entity_id: e }) => {
    const box = el("input", { type: "checkbox", role: "switch", onchange: () => meddle(e, box.checked, { on: box.checked }) });
    box.dataset.lamp = e;
    return el("div", { className: "module" }, el("label", { className: "switch" }, el("span", { textContent: shortLamp(lampName(e), r.name) }), box, el("i")));
  }));
  if (covers.length) parts.push(el("h3", { textContent: t("covers") }), ...about("shutters"), ...covers.map(c => {
    const set = v => meddle(c, v, { closed: v }), name = lampName(c), button = (text, v) => el("button", { textContent: t(text), "aria-label": `${name}: ${t(text)}`, onclick: () => set(v) });
    const slider = D.covers.find(x => x.entity_id === c)?.adjustable && el("input", { type: "range", min: 0, max: 100, step: 5, "aria-label": name });
    if (slider) {
      slider.oninput = () => { slider.dataset.held = "1"; now.textContent = t("shut_now", { n: slider.value }); };
      slider.onchange = () => { delete slider.dataset.held; set(+slider.value); };
    }
    const now = el("span", { className: "hint" }), node = el("div", { className: "module mover" }, el("div", { className: "mover-head" }, el("span", {}, name, now), button("meddle_up", 0), button("meddle_down", 100)), slider);
    node.dataset.cover = c;
    return node;
  }));
  if (music.length) {
    const volume = el("input", { type: "range", min: 1, max: 100, id: "meddle-volume", "aria-label": t("music_volume") });
    volume.oninput = () => { volume.dataset.held = "1"; };
    volume.onchange = () => { delete volume.dataset.held; meddle(`${r.speaker} volume`, +volume.value, { entity: r.speaker, volume: +volume.value }); };
    parts.push(el("h3", { textContent: t("music") }), ...about("music"), can.music && el("p", { className: "hint", id: "meddle-quiet", textContent: t("meddle_quiet") }),
      el("div", { className: "chips sources", role: "group", "aria-label": t("music") }, ...[...music, null].map(s => {
        const b = el("button", { textContent: s ? s.name : t("meddle_silence"), onclick: () => meddle(r.speaker, s?.name ?? null, { source: s }) });
        b.dataset.source = s?.name ?? "";
        return b;
      })), el("label", { className: "field", id: "meddle-loud" }, el("span", { textContent: t("music_volume") }), volume));
  }
  return [el("h3", { textContent: r.name, style: "margin-top:0" }), el("p", { id: "meddle-who" }), ...(!parts.length ? [el("p", { className: "hint", textContent: t("meddle_empty") })] : can.rooms.includes(r.id) ? parts : []), ...more];
}
/** What decides about the shape of the panel; the rest is only filled in. */
const meddleShape = () => JSON.stringify([!live.meddle, live.meddle?.lamps, live.meddle?.shutters, live.meddle?.music, live.meddle?.rooms.includes(selected)]);

/** Called with every live message. */
function liveMeddle() {
  $("meddle").classList.toggle("primary", meddling);
  if (!meddling) return;
  const box = $("content"), can = live.meddle, r = room(selected);
  if (box.dataset.meddle !== meddleShape()) { renderPanel(); return; }
  if (!can || !r) return;
  const on = new Set(live.on), who = can.culprits[r.id], here = can.rooms.includes(r.id);
  $("meddle-who").textContent = t(!here ? live.occupied.includes(r.id) && !live.preview ? "meddle_occupied" : "meddle_part" : who ? "meddle_here" : "meddle_alone", { person: who });
  for (const i of box.querySelectorAll("[data-lamp]")) {
    const e = i.dataset.lamp;
    i.checked = wished(e, on.has(e));
    i.disabled = !can.lamps || !!live.out[e] || !live.preview && live.missing.includes(e);
  }
  for (const node of box.querySelectorAll("[data-cover]")) {
    const c = node.dataset.cover, at = live.closed[c], slider = node.querySelector("input"), shown = wished(c, at ?? null);
    for (const x of node.querySelectorAll("button, input")) x.disabled = !can.shutters || at == null;
    if (slider?.dataset.held) continue;
    if (slider) slider.value = shown ?? 0;
    node.querySelector(".hint").textContent = at == null ? t("missing") : t("shut_now", { n: shown });
  }
  const plays = wished(r.speaker, live.music.playing[r.id] ?? null), volume = $("meddle-volume");
  for (const b of box.querySelectorAll("[data-source]")) {
    const stop = !b.dataset.source;
    b.setAttribute("aria-pressed", !stop && b.dataset.source === plays);
    b.disabled = !can.music || (stop ? !plays : can.quiet);
  }
  if ($("meddle-quiet")) $("meddle-quiet").hidden = !can.quiet;
  if (volume) {
    $("meddle-loud").hidden = !(r.id in can.volume);
    if (!volume.dataset.held && r.id in can.volume) volume.value = wished(`${r.speaker} volume`, can.volume[r.id]);
  }
}
