"use strict";
/* Speakers and music, and the entities in Home Assistant. Shares the helpers of app.js. */
const hasMusic = () => C.rooms.some(r => r.speaker && r.music?.length);
const speakerName = id => D.speakers.find(s => s.entity_id === id)?.name ?? id;
const sameSource = (a, b) => a.type === b.type && a.id === b.id;

/** Speaker and sources of a room in the side panel. */
function speakerPanel(r) {
  r.speaker ??= null; r.music ??= [];
  if (!D.speakers.length && !r.speaker) return [];
  const body = el("div");
  const fill = () => {
    const elsewhere = new Map(C.rooms.filter(x => x !== r && x.speaker).map(x => [x.speaker, x]));
    const known = D.speakers.some(s => s.entity_id === r.speaker), names = D.speakers.map(s => s.name);
    const options = [["", t("no_speaker")], ...(r.speaker && !known ? [[r.speaker, `${r.speaker} (${t("missing")})`]] : []),
      ...[...D.speakers].sort((a, b) => (b.area_id === r.area_id && !!r.area_id) - (a.area_id === r.area_id && !!r.area_id)).map(s => [s.entity_id,
        s.name + (names.filter(n => n === s.name).length > 1 ? ` · ${s.entity_id.slice(13)} (${s.platform ?? "?"})` : "") + (elsewhere.has(s.entity_id) ? ` – ${t("used_in", { room: elsewhere.get(s.entity_id).name })}` : "")])];
    const parts = [field(t("speaker"), select(options, r.speaker ?? "", v => {
      if (elsewhere.has(v)) elsewhere.get(v).speaker = null;
      r.speaker = v || null; changed(); fill(); renderLive();
    }), t("speaker_h"))];
    if (r.speaker) {
      parts.push(el("div", { className: "field" }, el("span", { textContent: t("music_sources") }), ...r.music.map(s => el("div", { className: "linked" },
        el("span", {}, s.name, el("span", { className: "hint", textContent: s.type })), el("button", { textContent: t("music_try"), "aria-label": `${t("music_try")}: ${s.name}`, onclick: () => tryMusic(r, s) }),
        el("button", { className: "danger", textContent: "×", "aria-label": `${t("remove")}: ${s.name}`, onclick: () => { r.music = r.music.filter(x => x !== s); changed(); fill(); renderLive(); } }))),
      r.music.length ? "" : el("p", { className: "hint", textContent: t("music_none") })));
      const others = C.rooms.filter(x => x !== r).flatMap(x => x.music ?? []).filter((s, i, all) => all.findIndex(o => sameSource(o, s)) === i && !r.music.some(o => sameSource(o, s)));
      parts.push(el("p", {}, el("button", { className: r.music.length ? "" : "primary", textContent: t("music_add"), onclick: () => browseMusic(r, fill) })));
      if (others.length) parts.push(field(t("music_reuse"), select([["", "…"], ...others.map((s, i) => [i, s.name])], "", v => { if (v !== "") { r.music.push({ ...others[v] }); changed(); fill(); renderLive(); } })));
      const volume = el("input", { type: "number", min: 1, max: 100, inputMode: "numeric", value: r.volume ?? "", placeholder: t("forget_general", { n: C.settings.music_volume }),
        onchange: e => { const v = e.target.valueAsNumber; r.volume = Number.isFinite(v) ? Math.min(100, Math.max(1, Math.round(v))) : null; e.target.value = r.volume ?? ""; changed(); } });
      parts.push(field(t("music_volume_here"), volume));
      if (r.music.length) parts.push(el("p", { className: "hint", textContent: t(live.music.on ? "music_is_on" : "music_is_off") }));
    }
    body.replaceChildren(...parts);
  };
  fill();
  return [el("h3", { textContent: t("music") }), body];
}
async function tryMusic(r, source) {
  try {
    await save();
    const res = await api("POST", "music/test", { entity: r.speaker, source: { name: source.name, type: source.type, id: source.id } });
    toast(res.playing ? t("music_trying", { source: source.name, speaker: speakerName(r.speaker), n: res.seconds }) : t("music_silent"));
  } catch (e) { toast(e.status === 409 ? t("music_busy") : t("failed", { e: e.message })); }
}

/** Look through what the speaker offers. */
function browseMusic(r, done) {
  const box = $("music-dialog"), path = [{ type: "", id: "", name: speakerName(r.speaker) }];
  let items = [], query = "", state = "load";
  const list = el("div", { className: "music-list" });
  const has = s => r.music.some(x => sameSource(x, s));
  const flip = s => { if (has(s)) r.music = r.music.filter(x => !sameSource(x, s)); else if (r.music.length < 50) r.music.push({ name: s.name, type: s.type, id: s.id }); changed(); fill(); renderLive(); };
  const fill = () => {
    const hits = items.filter(i => i.name.toLowerCase().includes(query.toLowerCase()));
    list.replaceChildren(...(state !== "ready" ? [el("p", { className: "hint", textContent: state === "load" ? t("music_loading") : state })] : hits.slice(0, 200).map(i => el("div", { className: "linked" },
      i.open ? el("button", { className: "open", textContent: `${i.name} ›`, onclick: () => { path.push(i); load(); } }) : el("span", { textContent: i.name }),
      i.play ? el("button", { className: has(i) ? "primary" : "", ariaPressed: String(has(i)), textContent: has(i) ? "✓" : "+", "aria-label": `${t("music_add")}: ${i.name}`, onclick: () => flip(i) }) : ""))),
    state === "ready" && !hits.length && !manual.open ? el("p", { className: "hint", textContent: t("no_match") }) : "", hits.length > 200 ? el("p", { className: "hint", textContent: t("more_lamps", { n: hits.length - 200 }) }) : "");
  };
  const load = async () => {
    const here = path.at(-1);
    state = "load"; items = []; query = search.value = ""; back.hidden = path.length < 2; title.textContent = path.map(p => p.name).join(" › ");
    fill();
    try {
      const found = await api("GET", "music/browse?" + new URLSearchParams({ entity: r.speaker, type: here.type, id: here.id }));
      if (path.at(-1) !== here) return;
      items = found.items; state = "ready";
      if (found.manual) manual.open = true;
      search.hidden = items.length < 9;
    } catch (e) { state = t("failed", { e: e.message }); }
    fill();
  };
  const title = el("p", { className: "hint" }), back = el("button", { textContent: "‹ " + t("back"), hidden: true, onclick: () => { path.pop(); load(); } });
  const search = el("input", { type: "search", placeholder: t("music_filter"), "aria-label": t("music_filter"), style: "width:100%", oninput: () => { query = search.value; fill(); } });
  const inputs = { name: el("input", { type: "text", maxLength: 120 }), type: el("input", { type: "text", maxLength: 200, value: "music" }), id: el("input", { type: "text", maxLength: 2000 }) };
  const manual = el("details", { className: "copy" }, el("summary", { textContent: t("music_manual") }), el("p", { className: "hint", textContent: t("music_manual_h") }), field(t("name"), inputs.name), field(t("music_type"), inputs.type), field(t("music_id"), inputs.id),
    el("button", { textContent: t("music_add_this"), onclick: () => {
      const s = { name: inputs.name.value.trim() || inputs.id.value.trim(), type: inputs.type.value.trim(), id: inputs.id.value.trim() };
      if (!s.type || !s.id) { toast(t("music_incomplete")); return; }
      if (!has(s)) flip(s);
      inputs.name.value = inputs.id.value = ""; toast(t("music_added", { source: s.name }));
    } }));
  box.replaceChildren(el("div", { className: "learn-head" }, el("h2", { textContent: t("music_add") }), el("button", { textContent: t("done"), onclick: () => box.close() })), title, el("div", { className: "music-bar" }, back, search), list, manual);
  box.onclose = done;
  box.showModal();
  load();
}

function musicSettings() {
  if (!D.speakers.length && !hasMusic()) return [];
  const s = C.settings, f = (key, min, max) => field(t(key), number(s, key, min, max), t(key + "_h")), time = key => el("input", { type: "time", value: s[key], onchange: e => { if (e.target.value) { s[key] = e.target.value; changed(); } else e.target.value = s[key]; } });
  return [el("h3", { textContent: t("music") }), el("p", { className: "hint", textContent: t(hasMusic() ? "music_h" : "music_choose") }), ...(hasMusic() ? [
    f("music_percent", 0, 100), f("music_min_stay", 0, 240), f("music_volume", 1, 100),
    el("div", { className: "row" }, field(t("music_quiet_from"), time("music_quiet_from")), field(t("music_quiet_to"), time("music_quiet_to"))), el("p", { className: "hint", textContent: t("music_quiet_h") }),
    f("music_max", 1, 12), flag("music_shuffle")] : [])];
}

/* ---------- entities ---------- */
function entitySettings() {
  return [el("h3", { textContent: t("entities") }), el("p", { className: "hint", textContent: t("entities_h") }), flag("publish_entities"), el("div", { id: "entities" })];
}
function liveEntities() {
  const box = $("entities"), key = JSON.stringify(live.entities);
  if (!box || box.dataset.key === key) return;
  box.dataset.key = key;
  box.replaceChildren(...live.entities.map(e => el("div", { className: "entity" }, el("span", { textContent: e.name }), el("code", { textContent: e.entity_id }))),
    live.entities.length ? "" : el("p", { className: "hint", textContent: t("entity_none") }));
}

/** The speaker of a room: grey while silent, otherwise the cone beats and notes rise. */
const SPEAKER = `<g class="notes">${[[3, 20, 0], [8.5, 15, -0.9]].map(([x, y, s]) => `<path style="animation-delay:${s}s" d="M${x} ${y}v-6l3.5-1v5.5M${x} ${y}a1.5 1.2 0 1 1-.1-.1M${x + 3.5} ${y - 1.5}a1.5 1.2 0 1 1-.1-.1"/>`).join("")}</g>
  <rect class="case" x="15" y="1" width="14" height="20" rx="2"/><circle class="cone" cx="22" cy="6" r="2.2"/><circle class="cone bass" cx="22" cy="14" r="4.6"/><circle class="core" cx="22" cy="14" r="1.7"/>`;

/** Called with every live message. */
function liveMusic() {
  const show = hasMusic();
  $("music-label").hidden = !show;
  if (show) $("lights-label").textContent = t("lights");
  $("music").checked = live.music.on;
  $("music").disabled = !live.connected;
  for (const r of C.rooms) {
    const badge = roomNode(r.id)?.querySelector(".tune"), playing = live.music.playing[r.id], has = !!(r.speaker && r.music?.length);
    if (!badge) continue;
    if (has !== !!badge.firstChild) {
      badge.replaceChildren();
      if (has) { const picture = svg("svg", { viewBox: "0 0 30 22", role: "img" }); picture.innerHTML = SPEAKER; badge.append(picture); }
    }
    if (!has) continue;
    const about = playing ? `♪ ${playing}` : t("speaker_idle");
    badge.classList.toggle("playing", !!playing);
    if (badge.title !== about) { badge.title = about; badge.firstChild.setAttribute("aria-label", about); }
  }
  liveEntities();
}
$("music").onchange = async e => {
  try { await save(); await api("POST", "switch", { on: e.target.checked, part: "music" }); }
  catch (err) { e.target.checked = live.music.on; toast(t("failed", { e: err.message })); }
};
