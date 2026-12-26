"use strict";
const $ = id => document.getElementById(id);
const GRID = 20, GAP = 5;                  // GAP: tiles are drawn this much smaller, so connections show between them
let D, C, live;                             // bootstrap data, config, live state
let tab = "room", selected = null, selectedLink = null, connecting = false, connectFrom = null;
let editing;                                 // false: the page only shows what is going on
let shownUse = null;                        // type whose values the room panel shows
let view = { x: 40, y: 40, k: 1 }, saveTimer = null, saving = false, dirty = false, loading = false, edits = 0, lampQuery = "", shownType = null, gesture = null;

const t = (key, vars = {}) => (L[key] ?? key).replace(/\{(\w+)\}/g, (_, k) => vars[k]);
const room = id => C.rooms.find(r => r.id === id);
const newId = () => Math.random().toString(36).slice(2, 10);

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "style") node.style.cssText = v;
    else if (k in node) node[k] = v;
    else node.setAttribute(k, v);
  }
  node.append(...children.filter(c => c != null && c !== false));
  return node;
}
function svg(tag, attrs, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  node.append(...children);
  return node;
}
let toastTimer;
function toast(text) {
  $("toast").textContent = text;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("toast").textContent = ""; }, 5000);
}
async function api(method, path, body) {
  const text = body && JSON.stringify(body);
  // Changes still arrive if the page is left meanwhile. Browsers allow this up to 64 KB.
  const keepalive = method === "PUT" && new Blob([text]).size < 60000;
  const res = await fetch("api/" + path, { method, headers: { "Content-Type": "application/json" }, body: text, keepalive });
  if (!res.ok) {
    const text = await res.text();
    let message = text, what;
    try { ({ error: message, what } = JSON.parse(text)); } catch { /* plain text */ }
    throw Object.assign(new Error(message || res.statusText), { status: res.status, what });
  }
  return res.json();
}

/* ---------- saving ---------- */
function changed() {
  recordPlan();
  dirty = true; edits++;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(save, 500);
}
async function save() {
  if (saving || !dirty) return true;
  saving = true; dirty = false;
  try {
    D.rev = (await api("PUT", "config", { rev: D.rev, config: C })).rev;
  } catch (e) {
    try {
      if (e.status !== 409) throw e;
      await load();
      toast(t("conflict"));
    } catch (e) {                  // also if loading what is there now fails
      toast(t("save_failed", { e: e.message }));
      dirty = true;
      clearTimeout(saveTimer);
      saveTimer = setTimeout(save, 5000);
      return false;
    }
  } finally { saving = false; }
  if (dirty) save();
  return true;
}
/** Waits until everything that was entered has arrived: the next request is to work with it. */
async function settled() {
  for (const end = Date.now() + 10000; dirty || saving;) {
    clearTimeout(saveTimer);
    const failed = !saving && !await save();
    if (failed || Date.now() > end) throw new Error(t("st_server"));
    if (saving) await new Promise(r => setTimeout(r, 50));
  }
}
const mostly = () => settled().catch(() => { /* switching works all the same, and that it was not saved is on the screen */ });

/** The page is about to disappear: Home Assistant simply removes the frame of an app. */
function leave() {
  if ($("content").contains(document.activeElement)) document.activeElement.blur();         // fields that take over what was typed when they are left
  if (!dirty) return;
  if (!saving) { save(); return; }
  dirty = false;
  api("PUT", "config", { rev: D.rev + 1, config: C }).catch(() => { /* nobody is there any more */ });      // after the one on its way
}
window.addEventListener("pagehide", leave);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") save(); });

/* ---------- loading and live updates ---------- */
async function load() {
  const before = edits;
  let fresh;
  loading = true;
  try { fresh = await api("GET", "bootstrap"); } finally { loading = false; }
  if (C && (edits !== before || gesture)) Object.assign(fresh, { config: C, rev: D.rev });       // changed meanwhile: keep that. If somebody else was faster, saving will tell
  else { C = fresh.config; lastPlan = planCopy(); dirty = false; }
  D = fresh; live = D.live;
  if (!room(selected)) selected = null;
  editing ??= !C.rooms.length;               // nothing to look at yet
  await showLanguage();
  render();
}
/** Loads the texts and fills what is only drawn once. */
async function showLanguage() {
  await useLanguage(C.settings.language === "auto" ? D.language : C.settings.language);
  const day = $("pv-day").value;
  $("pv-day").replaceChildren(el("option", { value: "", textContent: t("today") }),
    ...Array.from({ length: 7 }, (_, d) => el("option", { value: d, textContent: dayName(d, "long") })));
  $("pv-day").value = day;
  const start = $("pv-start").value, speed = $("pv-speed").value;
  $("pv-start").replaceChildren(el("option", { value: "", textContent: t("now") }),
    ...Array.from({ length: 24 }, (_, h) => el("option", { value: h, textContent: `${h}:00` })));
  $("pv-start").value = start || "17";
  $("pv-speed").replaceChildren(...D.speeds.map(s => el("option", { value: s, textContent: `${s}×` })));
  $("pv-speed").value = live.preview || speed || 120;
}
function listen() {
  const url = new URL("api/live", location.href);
  url.protocol = url.protocol.replace("http", "ws");
  const ws = new WebSocket(url);
  ws.onmessage = e => {
    const before = live;
    live = JSON.parse(e.data);
    if (live.rev > D.rev && !saving && !dirty && !gesture && !loading) { load().catch(() => { /* with the next message */ }); return; }
    if (live.connected && (!before.connected || (D.error && !D.retried))) { D.retried = true; if (!dirty && !saving) load(); }
    renderLive();
    if (JSON.stringify(live.no_reaction) !== JSON.stringify(before.no_reaction)) renderNotes();
    if (JSON.stringify([live.out, live.missing]) !== JSON.stringify([before.out, before.missing]) && tab === "room" && room(selected) && !$("content").contains(document.activeElement)) renderPanel();
  };
  ws.onclose = () => {
    $("status").textContent = t("st_server");
    setTimeout(async () => { try { if (!dirty) await load(); } catch { /* try again */ } listen(); }, 3000);
  };
}

/* ---------- floor plan ---------- */
function render() { applyColors(); showMode(); renderPlan(); renderPanel(); renderLive(); }

function renderPlan() {
  $("rooms").replaceChildren(...C.rooms.map(r => {
    const isDoor = r.type === "door";
    const node = el("div", { className: isDoor ? "room door" : "room", style: tileStyle(r) },
      isDoor && svg("svg", { viewBox: "0 0 24 24", class: "icon", "aria-hidden": "true" }, svg("path", { d: "M5 21V3h14v18h2v2H3v-2zm10-9a1.3 1.3 0 1 0 0 2.6 1.3 1.3 0 0 0 0-2.6z", "fill-rule": "evenodd" })),
      el("div", { className: "side" }, el("span", { className: "cover" }), el("span", { className: "tune" })), el("b", { textContent: r.name }), el("small", { textContent: tileInfo(r) }), el("span", { className: "burning" }),
      el("span", { className: "forgot" }), el("div", { className: "people" }), el("div", { className: "grip" }));
    node.dataset.id = r.id;
    drawZones(node, r);
    node.title = zoneNames(r);
    if (!editing && !(meddling && !isDoor)) return node;
    node.tabIndex = 0;
    node.setAttribute("role", "button");
    node.onkeydown = e => {
      const d = editing && { ArrowLeft: [-GRID, 0], ArrowRight: [GRID, 0], ArrowUp: [0, -GRID], ArrowDown: [0, GRID] }[e.key];
      if (d) { e.preventDefault(); r.x += d[0]; r.y += d[1]; placeRoom(r); changed(); }
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); tapRoom(r.id); }
    };
    return node;
  }));
  $("empty").textContent = C.rooms.length ? "" : t("empty");
  $("add-door").disabled = C.rooms.some(r => r.type === "door");
  $("connect").disabled = C.rooms.length < 2;
  renderLinks(); renderNotes(); markSelection(); applyView();
}
const lampCount = r => r.lamps.length === 0 ? t("n_none") : r.lamps.length === 1 ? t("n_lamp") : t("n_lamps", { n: r.lamps.length });
/** Every use of a room: the room itself with its first type, then the further types. Each has "type" and "days". */
const usesOf = r => [r, ...(r.also ?? [])];
const hasType = (r, type) => usesOf(r).some(u => u.type === type);
const typeNames = r => usesOf(r).map(u => L.types[u.type]).join(" + ");
const tileInfo = r => r.type === "door" ? "" : [typeNames(r) !== r.name && typeNames(r), r.floor != null && floorName(r.floor), lampCount(r)].filter(Boolean).join(" · ");
const tileStyle = r => `left:${r.x + GAP}px;top:${r.y + GAP}px;width:${r.w - 2 * GAP}px;height:${r.h - 2 * GAP}px`;
const roomNode = id => document.querySelector(`.room[data-id="${id}"]`);

function placeRoom(r) {
  roomNode(r.id).style.cssText = tileStyle(r);
  drawZones(roomNode(r.id), r);
  renderTile(r);
  renderLinks();
}
function markSelection() {
  document.querySelectorAll(".room").forEach(n => {
    n.classList.toggle("selected", n.dataset.id === (connecting ? connectFrom : selected));
  });
  $("canvas").classList.toggle("connecting", connecting);
  $("connect").setAttribute("aria-pressed", connecting);
}
/** Where a door between two tiles belongs: the closest points, reaching a little into both tiles. */
function door(a, b) {
  const axis = (p, s) => {
    const lo = Math.max(a[p], b[p]), hi = Math.min(a[p] + a[s], b[p] + b[s]);
    if (lo < hi) return [(lo + hi) / 2, (lo + hi) / 2];
    return a[p] + a[s] <= b[p] ? [a[p] + a[s], b[p]] : [a[p], b[p] + b[s]];
  };
  let [x1, x2] = axis("x", "w"), [y1, y2] = axis("y", "h");
  const R = 20;
  if (x1 !== x2 && y1 !== y2) {   // diagonal: use the middle of the sides, looks tidier than corners
    if (Math.abs(x2 - x1) > Math.abs(y2 - y1)) { y1 = a.y + a.h / 2; y2 = b.y + b.h / 2; }
    else { x1 = a.x + a.w / 2; x2 = b.x + b.w / 2; }
  }
  let dx = x2 - x1, dy = y2 - y1;
  if (!dx && !dy) {   // tiles touch or overlap: cross the shared border
    const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x), oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
    if (ox < oy) dx = 1; else dy = 1;
  }
  const n = Math.hypot(dx, dy);
  dx = dx / n * R; dy = dy / n * R;
  return { x1: x1 - dx, y1: y1 - dy, x2: x2 + dx, y2: y2 + dy };
}
function removeLink(link) {
  C.links = C.links.filter(l => l !== link);
  selectedLink = null;
  renderLinks(); renderNotes(); changed();
  if (tab === "room") renderPanel();
}
function renderLinks() {
  const tools = [];
  $("links").replaceChildren(...C.links.map(link => {
    const p = door(room(link.a), room(link.b));
    const g = svg("g", {}, svg("line", p), svg("line", { ...p, class: "hit" }));
    g.lastChild.onclick = () => { selectedLink = selectedLink === link ? null : link; renderLinks(); };
    if (link === selectedLink) {
      g.classList.add("selected");
      const del = svg("g", { class: "del", role: "button", "aria-label": t("del_link"), transform: `translate(${(p.x1 + p.x2) / 2} ${(p.y1 + p.y2) / 2})` },
        svg("circle", { r: 15 }), svg("path", { d: "M-5 -5L5 5M5 -5L-5 5" }));
      del.onclick = () => removeLink(link);
      tools.push(del);
    }
    return g;
  }));
  $("link-tools").replaceChildren(...tools);   // above the tiles
  renderFloors();
}
function tapRoom(id) {
  selectedLink = null;
  if (!connecting) {
    if (selected !== id) shownUse = null;
    selected = id; tab = "room"; lampQuery = coverQuery = "";
    if (meddling) asked.clear();
    markSelection(); renderLinks(); renderPanel(); renderLive();
    if (meddling) {                          // on a phone the panel is below the plan: show some of both
      const below = $("panel").getBoundingClientRect().top - innerHeight / 2;
      if (below > 0) scrollBy({ top: below, behavior: "smooth" });
    }
    $("content").scrollTop = 0;
    return;
  }
  if (!connectFrom || connectFrom === id) {
    connectFrom = connectFrom ? null : id;
  } else {
    if (byStairs(room(connectFrom), room(id))) toast(t("stairs_auto"));
    else if (!C.links.some(l => (l.a === connectFrom && l.b === id) || (l.b === connectFrom && l.a === id))) {
      C.links.push({ a: connectFrom, b: id }); changed();
    }
    connectFrom = null;
  }
  markSelection(); renderLinks(); renderNotes();
}
function groupsOfRooms(links = [...C.links, ...stairLinks()], rooms = C.rooms) {
  const seen = new Set(), groups = [];
  for (const r of rooms) {
    if (seen.has(r.id)) continue;
    const group = [r.id]; seen.add(r.id);
    for (const id of group) for (const l of links) {
      const other = l.a === id ? l.b : l.b === id ? l.a : null;
      if (other && !seen.has(other)) { seen.add(other); group.push(other); }
    }
    groups.push(group);
  }
  return groups.sort((a, b) => b.length - a.length);
}
/** What is still missing in the setup. */
function setupNotes() {
  const isolated = C.zones.length ? [] : groupsOfRooms().slice(1).flat(), notes = zoneNotes();
  if (isolated.length) notes.push(t("warn_isolated", { rooms: isolated.map(i => room(i).name).join(", ") }));
  if (!C.zones.length && C.persons.some(p => p.out || p.errand_percent) && !C.rooms.some(r => r.type === "door")) notes.push(t("warn_door"));
  if (!C.persons.length) notes.push(t("warn_person"));
  if (!C.rooms.some(r => r.lamps.length)) notes.push(t("warn_lamps"));
  if (C.persons.some(p => !C.rooms.some(r => hasType(r, "bedroom") && (!C.zones.length || r.zones.includes(p.zone))))) notes.push(t("warn_bed"));
  return notes;
}
function renderNotes() {
  const notes = [];
  if (connecting) notes.push(t(connectFrom ? "connect_b" : "connect_a"));
  else if (C.rooms.length) {
    if (editing) notes.push(...setupNotes());
    const silent = C.rooms.flatMap(r => r.lamps).map(l => l.entity_id).filter(e => e in live.no_reaction);
    if (silent.length) notes.push(t("warn_no_reaction", { lamps: silent.map(e => D.entities.find(x => x.entity_id === e)?.name ?? e).join(", ") }));
  }
  $("notes").replaceChildren(...notes.map(n => el("p", { textContent: n })));
}

/* ---------- pan, zoom, drag ---------- */
function applyView() {
  $("world").style.transform = `translate(${view.x}px,${view.y}px) scale(${view.k})`;
  const s = GRID * view.k * (view.k < 0.6 ? 2 : 1);
  $("canvas").style.backgroundSize = `${s}px ${s}px`;
  $("canvas").style.backgroundPosition = `${view.x - s / 2}px ${view.y - s / 2}px`;
}
function zoom(factor, cx = $("canvas").clientWidth / 2, cy = $("canvas").clientHeight / 2) {
  const k = Math.min(2.5, Math.max(0.2, view.k * factor)), f = k / view.k;
  view = { k, x: cx - (cx - view.x) * f, y: cy - (cy - view.y) * f };
  applyView();
}
function fit() {
  if (!C.rooms.length) { view = { x: 40, y: 40, k: 1 }; applyView(); return; }
  const boxes = [...C.rooms, ...sketches()], x0 = Math.min(...boxes.map(r => r.x)), y0 = Math.min(...boxes.map(r => r.y));
  const w = Math.max(...boxes.map(r => r.x + r.w)) - x0, h = Math.max(...boxes.map(r => r.y + r.h)) - y0;
  const cw = $("canvas").clientWidth, ch = $("canvas").clientHeight;
  const k = Math.max(0.2, Math.min(1.3, (cw - 40) / w, (ch - 40) / h));
  view = { k, x: (cw - w * k) / 2 - x0 * k, y: (ch - h * k) / 2 - y0 * k };
  applyView();
}
// If a tile outside the visible part gets the focus, the browser scrolls. Everything else counts on the view only.
$("canvas").addEventListener("scroll", e => {
  const { scrollLeft, scrollTop } = e.target;
  if (!scrollLeft && !scrollTop) return;
  view.x -= scrollLeft; view.y -= scrollTop;
  e.target.scrollTo(0, 0);
  applyView();
});
const pointers = new Map();
function local(e) { const b = $("canvas").getBoundingClientRect(); return { x: e.clientX - b.left, y: e.clientY - b.top }; }
const snap = v => Math.round(v / GRID) * GRID;

$("canvas").addEventListener("pointerdown", e => {
  if (e.button || e.target.closest(".links")) return;
  pointers.set(e.pointerId, local(e));
  $("canvas").setPointerCapture(e.pointerId);
  if (pointers.size === 2) { settle(); gesture = { kind: "pinch" }; return; }
  if (pointers.size > 2) return;
  const node = (editing || meddling) && e.target.closest(".room:not(.door), .editing .room"), r = node && room(node.dataset.id);
  const floor = editing && !connecting && e.target.closest(".floor-title")?.parentNode;
  if (floor) {
    gesture = { kind: "floor", rooms: floor.dataset.rooms.split(" ").map(id => [room(id), { ...room(id) }]), start: local(e), moved: false };
    return;
  }
  gesture = { kind: !r || connecting || !editing ? "pan" : e.target.classList.contains("grip") ? "size" : "move",
    r, start: local(e), from: r && { ...r }, view: { ...view }, moved: false };
});
$("canvas").addEventListener("pointermove", e => {
  if (!pointers.has(e.pointerId) || !gesture) return;
  const old = pointers.get(e.pointerId), pos = local(e);
  if (gesture.kind === "pinch") {
    const other = [...pointers].find(([id]) => id !== e.pointerId)?.[1];
    if (other) {
      const mid = p => ({ x: (p.x + other.x) / 2, y: (p.y + other.y) / 2 }), a = mid(old), b = mid(pos);
      view.x += b.x - a.x; view.y += b.y - a.y;
      zoom(Math.hypot(pos.x - other.x, pos.y - other.y) / Math.max(1, Math.hypot(old.x - other.x, old.y - other.y)), b.x, b.y);
    }
    pointers.set(e.pointerId, pos);
    return;
  }
  pointers.set(e.pointerId, pos);
  const dx = pos.x - gesture.start.x, dy = pos.y - gesture.start.y;
  if (!gesture.moved && Math.hypot(dx, dy) < 6) return;
  gesture.moved = true;
  const { r, from } = gesture;
  if (gesture.kind === "pan") { view.x = gesture.view.x + dx; view.y = gesture.view.y + dy; applyView(); return; }
  if (gesture.kind === "floor") {
    for (const [r, from] of gesture.rooms) { r.x = from.x + snap(dx / view.k); r.y = from.y + snap(dy / view.k); roomNode(r.id).style.cssText = tileStyle(r); drawZones(roomNode(r.id), r); }
    renderLinks(); return;
  }
  if (gesture.kind === "move") { r.x = snap(from.x + dx / view.k); r.y = snap(from.y + dy / view.k); }
  else {
    const door = r.type === "door";
    r.w = Math.max(door ? 60 : 100, snap(from.w + dx / view.k)); r.h = Math.max(door ? 60 : 80, snap(from.h + dy / view.k));
  }
  placeRoom(r);
});
function settle() {
  if (gesture?.moved && (gesture.r || gesture.rooms) && gesture.kind !== "pan") changed();
}
function release(e) {
  if (!pointers.delete(e.pointerId) || !gesture) return;
  if (gesture.kind === "pinch") { if (!pointers.size) gesture = null; return; }
  settle();
  const { moved, r } = gesture;
  gesture = null;
  if (!moved && e.type === "pointerup") {
    if (r) tapRoom(r.id);
    else if (selectedLink || selected) { selected = selectedLink = null; markSelection(); renderLinks(); if (tab === "room") renderPanel(); }
  }
}
$("canvas").addEventListener("pointerup", release);
$("canvas").addEventListener("pointercancel", release);
$("canvas").addEventListener("wheel", e => { e.preventDefault(); const p = local(e); zoom(Math.exp(-e.deltaY / 500), p.x, p.y); }, { passive: false });

/* ---------- live state ---------- */
const weekday = (ts, style, zone) => new Date(ts * 1000).toLocaleDateString(document.documentElement.lang, { weekday: style, timeZone: zone });
const clock = (ts, seconds) => new Date(ts * 1000).toLocaleTimeString(document.documentElement.lang,
  { hour: "2-digit", minute: "2-digit", second: seconds ? "2-digit" : undefined, timeZone: D.time_zone });

/** 4:05 up to an hour, then 1:20 h */
function countdown(seconds) {
  const s = Math.max(0, Math.round(seconds)), pad = n => String(n).padStart(2, "0");
  return s < 3600 ? `${Math.floor(s / 60)}:${pad(s % 60)}` : `${Math.floor(s / 3600)}:${pad(Math.floor(s % 3600 / 60))} h`;
}
function renderLive() {
  liveLearn();
  liveShutters();
  liveMusic();
  const on = new Set(live.on), sim = live.sim, running = !!live.preview;
  $("enabled").checked = live.enabled;
  document.querySelector(".brand svg").classList.toggle("alive", live.enabled && C.settings.ghost_animation);
  $("enabled").disabled = !live.connected;
  $("preview-bar").classList.toggle("active", running);
  $("pv-toggle").textContent = t(running ? "preview_stop" : "preview_start");
  $("pv-toggle").disabled = !C.rooms.length;
  if (running) $("pv-live").checked = live.live;
  $("pv-live").disabled = !live.connected;
  $("preview-bar").classList.toggle("live", live.live);
  $("pv-hint").textContent = running && sim ? `${weekday(sim.now, "short", D.time_zone)} ${clock(sim.now)} · ${t(live.live ? "live_on" : "preview_on")}` : t(live.restoring ? "live_end" : $("pv-live").checked ? "live_hint" : "preview_hint");
  const others = live.shutters.on && hasCovers() || live.music.on && hasMusic(), lamps = C.settings.module_lamps;
  $("status").textContent = !live.connected ? t("st_offline") : !live.enabled ? t("st_off") : live.home && !running ? t("st_home") : !lamps ? t(others ? "st_shutters" : "st_nothing")
    : running || !sim ? "" : t(sim.hours === false ? "st_window" : sim.dark ? "st_dark" : "st_light");
  if (live.connected && C.follow.on) $("status").textContent += ` · ${t("st_follows")}`;
  liveModules(); liveFollow(); liveZones(); liveRules(); liveDays();
  for (const r of C.rooms) renderTile(r, on);
  liveCheck();
  liveStatus();
  liveMeddle();
  renderLog();
}
function renderTile(r, on = new Set(live.on)) {
  const node = roomNode(r.id), sim = live.sim;
  if (!node) return;
  const burning = r.lamps.filter(l => on.has(l.entity_id));
  node.classList.toggle("lit", burning.length > 0);
  node.querySelector(".forgot").textContent = !live.preview && live.enabled && live.occupied.includes(r.id) ? t("room_occupied") : sim?.forgotten.includes(r.id) ? t("forgotten") : r.lamps.length && r.lamps.every(l => live.out[l.entity_id] || live.missing.includes(l.entity_id)) ? t("room_unused") : "";
  const here = (sim?.people ?? []).filter(p => p.room === r.id).map(p => [p, C.persons.find(c => c.id === p.id)]).filter(x => x[1]);
  drawPeople(node.querySelector(".people"), here, r);
  drawLamps(node, r, C.settings.tile_lamps ? burning : [], here.length);
}

/* ---------- side panel ---------- */
function field(label, input, hint) {
  return el("label", { className: "field" }, el("span", { textContent: label }), input, hint && el("em", { textContent: hint }));
}
function number(obj, key, min, max, step = 1, after) {
  const input = el("input", { type: "number", min, max, step, value: obj[key], inputMode: "decimal" });
  input.onchange = () => {
    const v = input.valueAsNumber;
    if (Number.isFinite(v)) { obj[key] = Math.min(max, Math.max(min, v)); changed(); after?.(); }
    input.value = obj[key];
  };
  return input;
}
function text(obj, key, after) {
  const input = el("input", { type: "text", maxLength: 60, value: obj[key] });
  input.oninput = () => { if (input.value.trim()) { obj[key] = input.value; changed(); after?.(); } };
  input.onblur = () => { input.value = obj[key]; };
  return input;
}
function select(options, value, onchange) {
  const node = el("select", {}, ...options.map(([v, label]) => el("option", { value: v, textContent: label })));
  node.value = value;
  node.onchange = () => onchange(node.value);
  return node;
}
function renderPanel() {
  document.querySelectorAll("nav button").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === tab));
  const content = editing ? { room: roomPanel, types: typesPanel, persons: personsPanel, settings: settingsPanel, log: () => [el("ul", { className: "log", id: "log" })] }[tab] : meddling ? meddlePanel : statusPanel;
  $("content").dataset.meddle = meddling ? meddleShape() : "";
  $("content").replaceChildren(...content().filter(Boolean));
  if (meddling) { liveMeddle(); renderLog(); }
}

/** One or several types of a room. */
function typeRows(r, update) {
  const uses = usesOf(r), taken = uses.map(u => u.type), all = Object.keys(D.types).filter(k => k !== "door"), choices = own => all.filter(k => k === own || !taken.includes(k)).map(k => [k, L.types[k]]);
  const rows = uses.map((u, i) => el("div", { className: "type-row" },
    Object.assign(select(choices(u.type), u.type, v => {
      u.type = v;
      if (u.days) u.days = { ...copyDays(typeDays(v)), ...copyDays(u.days) };   // the other kind of type needs curve or usage
      shownUse = v; update();
    }), { ariaLabel: t("type") }),
    uses.length > 1 ? el("button", { className: "danger", textContent: "×", title: t("remove"), "aria-label": `${t("remove")}: ${L.types[u.type]}`, onclick: () => {
      if (i) r.also.splice(i - 1, 1);
      else { const next = r.also.shift(); r.type = next.type; r.days = next.days; }
      shownUse = null; update();
    } }) : ""));
  const more = uses.length < 6 ? Object.assign(select([["", t("type_add")], ...choices()], "", v => { if (v) { (r.also ??= []).push({ type: v, days: null }); shownUse = v; update(); } }), { ariaLabel: t("type_add") }) : "";
  return [el("div", { className: "field" }, el("span", { textContent: t("type") }), ...rows, more, el("em", { textContent: t(uses.length > 1 ? "types_several" : "type_add_h") }))];
}
function deleteRoom(r) {
  if (!confirm(t("del_room_q", { room: r.name }))) return;
  C.rooms = C.rooms.filter(x => x.id !== r.id);
  C.links = C.links.filter(l => l.a !== r.id && l.b !== r.id);
  C.persons.forEach(p => { if (p.bedroom === r.id) p.bedroom = null; });
  if (connectFrom === r.id) connectFrom = null;
  selected = null; changed(); render();
}
function roomPanel() {
  const r = room(selected);
  if (!r) return [el("p", { className: "hint", textContent: t("no_room") })];
  const refreshTile = () => {
    const n = roomNode(r.id);
    n.querySelector("b").textContent = r.name;
    n.querySelector("small").textContent = tileInfo(r);
    renderNotes(); renderLive();
  };
  const linked = C.links.filter(l => l.a === r.id || l.b === r.id).map(l => {
    const other = room(l.a === r.id ? l.b : l.a).name;
    return el("div", { className: "linked" }, el("span", { textContent: other }),
      el("button", { className: "danger", textContent: t("remove"), "aria-label": `${t("del_link")}: ${other}`, onclick: () => removeLink(l) }));
  });
  linked.push(...stairLinks().filter(l => l.a === r.id || l.b === r.id).map(l => {
    const other = room(l.a === r.id ? l.b : l.a);
    return el("div", { className: "linked" }, el("span", {}, `${other.name} · ${floorName(other.floor)}`, el("span", { className: "hint", textContent: t("stairs_auto_h") })));
  }));
  const connections = [el("h3", { textContent: t("connections") }), ...(linked.length ? linked : [el("p", { className: "hint", textContent: t("no_connections") })]),
    el("p", {}, el("button", { className: "danger", textContent: t(r.type === "door" ? "del_door" : "del_room"), title: t("del_room_key"), onclick: () => deleteRoom(r) }))];
  if (r.type === "door") return [field(t("name"), text(r, "name", refreshTile)), ...zonePanel(r), el("p", { className: "hint", textContent: t("door_h") }), ...connections];
  const uses = usesOf(r), use = uses.find(u => u.type === shownUse) ?? r, one = uses.length === 1;
  const days = use.days ?? copyDays(typeDays(use.type));
  const forget = el("input", { type: "number", min: 0, max: 100, inputMode: "numeric", value: r.forget ?? "", placeholder: t("forget_general", { n: C.settings.forget_percent }),
    onchange: e => { const v = e.target.valueAsNumber; r.forget = Number.isFinite(v) ? Math.min(100, Math.max(0, Math.round(v))) : null; e.target.value = r.forget ?? ""; changed(); } });
  const list = el("div");
  const search = el("input", { type: "search", placeholder: t("lamp_search"), value: lampQuery, "aria-label": t("lamp_search"), style: "width:100%" });
  search.oninput = () => { lampQuery = search.value; fillLamps(); };
  const fillLamps = () => list.replaceChildren(...lampRows(r, () => { changed(); fillLamps(); refreshTile(); }));
  fillLamps();
  return [
    field(t("name"), text(r, "name", refreshTile)),
    ...typeRows(r, () => { checkStairs(r); changed(); refreshTile(); renderLinks(); renderPanel(); }),
    ...stairsPanel(r), ...zonePanel(r),
    el("h3", { textContent: t("room_use") }),
    one ? null : el("div", { className: "chips uses", role: "group", "aria-label": t("type") }, ...uses.map(u => el("button", { textContent: L.types[u.type], "aria-pressed": u === use, onclick: () => { shownUse = u.type; renderPanel(); } }))),
    el("label", { className: "check" }, el("input", { type: "checkbox", checked: !!use.days, onchange: e => { use.days = e.target.checked ? copyDays(typeDays(use.type)) : null; changed(); renderPanel(); } }),
      el("span", {}, t("own_values"), el("span", { className: "hint", textContent: t(use.days ? "own_values_on" : "own_values_off", { type: L.types[use.type] }) }))),
    ...daysEditor(use.type, days, changed, { disabled: !use.days, counts: x => x === use }),
    use.days ? null : el("p", {}, el("button", { textContent: t("edit_type", { type: L.types[use.type] }), onclick: () => { shownType = use.type; tab = "types"; renderPanel(); $("content").scrollTop = 0; } })),
    el("label", { className: "check" }, el("input", { type: "checkbox", checked: r.windowless, onchange: e => { r.windowless = e.target.checked; changed(); } }),
      el("span", {}, t("windowless"), el("span", { className: "hint", textContent: t("windowless_h") }))),
    field(t("forget_here"), forget, t("forget_here_h")),
    el("h3", { textContent: t("lamps") }), aboutRoles(), search, list, el("p", { className: "hint", textContent: t("lamps_h") }),
    ...presencePanel(r),
    ...coverPanel(r, refreshTile),
    ...speakerPanel(r),
    ...connections,
  ].filter(Boolean);
}
/** Whether a lamp takes part: always, not for the time being, or while an entity is on. The app can create a switch for it. */
function enabledRow(entity, lamp, update) {
  const box = el("div", { className: "chance" });
  const set = v => { lamp.enabled = v; changed(); draw(true); renderPlan(); };
  const draw = open => {
    if (!open && !lamp.enabled) { box.replaceChildren(el("button", { textContent: t("enabled_add"), onclick: () => draw(true) })); return; }
    const own = lamp.enabled && lamp.enabled !== "off" ? [[lamp.enabled, t("enabled_while", { name: entityName(lamp.enabled) })]] : [];
    const pick = select([["", t("enabled_always")], ["off", t("enabled_off")], ...own, ["+new", t("enabled_new")], ["+pick", t("enabled_pick")]], lamp.enabled ?? "", async v => {
      if (v === "+new") {
        try { await settled(); const made = (await api("POST", "lamp_switch", { lamp: lamp.entity_id })).entity; await loadEntities(true); set(made); toast(t("enabled_made", { entity: made })); }
        catch (e) { toast(t("failed", { e: e.message })); draw(true); }
      } else if (v === "+pick") {
        if (!allEntities) await loadEntities();
        if (!allEntities) { draw(true); return; }
        box.replaceChildren(entityPicker(e => set(e.entity_id), () => draw(true), e => e.entity_id.startsWith("input_boolean.")));
        box.querySelector("input").focus();
      } else set(v || null);
    });
    box.replaceChildren(el("label", {}, t("enabled"), pick));
    if (own.length && !allEntities) loadEntities().then(() => { if (box.isConnected && allEntities) draw(true); });
  };
  draw(false);
  return box;
}
/** A lamp as the server would complete it. */
const newLamp = entity => ({ entity_id: entity, chance: 80, night: null, role: null, until: "23:00", flicker: true, enabled: null, power: null, dim: null });
const whyOut = e => live.out[e] && t("out_" + live.out[e]);
/** Which sensor shows whether the lamp reacts; only for lamps that have one, or by hand. */
function powerRow(entity, lamp) {
  if (!D.power.length || !C.settings.check_power) return "";       // the choice is kept, and the lamp check goes on using it
  const nameOf = id => D.power.find(s => s.entity_id === id)?.name ?? id;
  const box = el("div", { className: "chance" });
  const draw = open => {
    if (!open && !entity.power && !lamp.power) { box.replaceChildren(el("button", { textContent: t("power_add"), onclick: () => draw(true) })); return; }
    const chosen = Array.isArray(lamp.power) ? lamp.power : lamp.power && lamp.power !== "none" ? [lamp.power] : [];
    const store = list => { lamp.power = list.length > 1 ? list : list[0] ?? null; changed(); draw(true); };
    const sensors = [...D.power, ...chosen.filter(id => !D.power.some(s => s.entity_id === id)).map(id => ({ entity_id: id, name: id }))].map(s => [s.entity_id, s.name]);
    const first = select([["", entity.power ? t("power_auto", { sensor: nameOf(entity.power) }) : t("power_no_auto")], ["none", t("power_none")], ...sensors], lamp.power === "none" ? "none" : chosen[0] ?? "", v => {
      if (v === "none") { lamp.power = "none"; changed(); draw(true); } else store(v ? [...new Set([v, ...chosen.slice(1)])] : []);
    });
    // With several sensors the highest value counts.
    const more = chosen.slice(1).map((id, i) => select([["", t("remove")], ...sensors], id, v => { const list = [...chosen]; if (v) list[i + 1] = v; else list.splice(i + 1, 1); store([...new Set(list)]); }));
    const add = chosen.length && chosen.length < 6 ? select([["", t("power_more")], ...sensors.filter(([id]) => !chosen.includes(id))], "", v => { if (v) store([...chosen, v]); }) : null;
    box.replaceChildren(el("label", {}, t("power_with"), first), ...[...more, add].filter(Boolean).map(s => { s.setAttribute("aria-label", t("power_with")); return el("label", {}, s); }));
  };
  draw(false);
  return box;
}
/** One slider with two handles, for a part of 1 to 100 %. The handles may pass each other; label(key, n) names them for screen readers. */
function rangeSlider(value, label, update) {
  const box = el("div", { className: "range" }), out = el("output"), at = n => (n - 1) / 99;
  const ends = [0, 1].map(() => el("input", { type: "range", min: 1, max: 100, oninput: () => { read(); update(); }, onchange: e => {
    const other = ends[1 - ends.indexOf(e.target)], passed = +ends[0].value > +ends[1].value;
    draw();
    if (passed) other.focus();           // the one that is being moved is the other end now
  } }));
  const read = () => {
    [value.from, value.to] = ends.map(x => +x.value).sort((a, b) => a - b);
    box.style.setProperty("--from", at(value.from));
    box.style.setProperty("--to", at(value.to));
    out.textContent = value.from === value.to ? `${value.to} %` : `${value.from}–${value.to} %`;
    ["from", "to"].forEach((key, n) => ends[n].setAttribute("aria-label", label(key, value[key])));
  };
  const draw = () => { ends[0].value = value.from; ends[1].value = value.to; read(); };
  box.append(el("i"), ...ends);
  box.onclick = e => {                    // next to the handles: the nearer one comes
    if (ends.includes(e.target)) return;
    const { left, width } = box.getBoundingClientRect(), n = Math.round(1 + 99 * Math.min(1, Math.max(0, (e.clientX - left - 11) / (width - 22))));
    value[Math.abs(n - value.from) < Math.abs(n - value.to) || n < value.from ? "from" : "to"] = n;
    draw(); update();
  };
  draw();
  return el("div", { className: "range-row" }, box, out);
}
/** How bright a lamp is when somebody switches it on, if it can be dimmed. */
function dimRow(entity, lamp) {
  const box = el("div", { className: "chance dim", hidden: !entity.dim });
  box.draw = () => box.replaceChildren(el("label", {}, el("input", { type: "checkbox", checked: !!lamp.dim, onchange: e => { lamp.dim = e.target.checked ? { from: 40, to: 70 } : null; changed(); box.draw(); } }), t("dim_on")),
    ...(lamp.dim ? [rangeSlider(lamp.dim, (key, n) => `${entity.name}: ${t(`dim_${key}`, { n })}`, changed), el("p", { className: "hint", textContent: t(lamp.role === "tv" ? "dim_tv_h" : "dim_h") })] : []));
  box.draw();
  return box;
}
/** What a lamp can do besides being switched by people: [value, name]. */
const lampRoles = () => [["", t("role_no")], ["on", t("night_on")], ["may", t("night_may")], ["ambient", t("role_ambient")], ["tv", t("role_tv")]];
const aboutRoles = () => el("details", { className: "copy" }, el("summary", { textContent: t("roles_about") }),
  el("dl", { className: "roles" }, ...lampRoles().flatMap(([value, name]) => [el("dt", { textContent: name }), el("dd", { textContent: t(`role_${value || "no"}_h`) })])));
function lampRows(r, update) {
  const chosen = new Map(r.lamps.map(l => [l.entity_id, l]));
  const elsewhere = new Map(C.rooms.filter(x => x !== r).flatMap(x => x.lamps.map(l => [l.entity_id, x])));
  const known = new Map(D.entities.map(e => [e.entity_id, e]));
  const all = [...D.entities, ...r.lamps.filter(l => !known.has(l.entity_id)).map(l => ({ entity_id: l.entity_id, name: l.entity_id }))];
  const words = lampQuery.toLowerCase().split(/\s+/).filter(Boolean);
  const rank = e => chosen.has(e.entity_id) ? 0 : r.area_id && e.area_id === r.area_id ? 1 : e.entity_id.startsWith("light.") ? 2 : 3;
  const hits = all.filter(e => words.length ? words.every(w => (e.name + " " + e.entity_id).toLowerCase().includes(w)) : rank(e) < 3)
    .sort((a, b) => rank(a) - rank(b));
  const rows = hits.slice(0, 40).map(e => {
    const lamp = chosen.get(e.entity_id), other = elsewhere.get(e.entity_id);
    const notes = [e.entity_id, e.group && t("group"), other && t("used_in", { room: other.name }), lamp && live.missing.includes(e.entity_id) && t("missing"), lamp && whyOut(e.entity_id), lamp && live.hands.includes(e.entity_id) && t("by_hand"), lamp && e.entity_id in live.no_reaction && t(live.no_reaction[e.entity_id] ? "no_reaction_on" : "no_reaction_off"), lamp && ["no_load", "does_not_switch"].includes(live.check.result?.lamps[e.entity_id]) && t("check_" + live.check.result.lamps[e.entity_id])].filter(Boolean);
    const box = el("input", { type: "checkbox", checked: !!lamp, onchange: () => {
      if (lamp) r.lamps = r.lamps.filter(l => l !== lamp);
      else {
        if (other) {
          other.lamps = other.lamps.filter(l => l.entity_id !== e.entity_id);
          roomNode(other.id).querySelector("small").textContent = tileInfo(other);
        }
        r.lamps.push(newLamp(e.entity_id));
      }
      update();
    } });
    const row = el("div", { className: lamp && (live.missing.includes(e.entity_id) || live.out[e.entity_id]) ? "lamp absent" : "lamp" }, el("label", {}, box, el("span", {}, e.name, el("span", { className: "hint", textContent: notes.join(" · ") }))));
    if (lamp) {
      const share = () => t(lamp.chance ? "chance" : lamp.role === "tv" ? "chance_0_tv" : "chance_0", { n: lamp.chance });
      const least = () => lamp.night === "on" || lamp.role === "tv" ? 0 : 5;       // 0: no use besides the role
      const out = el("span", { textContent: share() });
      const slider = el("input", { type: "range", min: least(), max: 100, step: 5, value: lamp.chance,
        oninput: ev => { lamp.chance = +ev.target.value; out.textContent = share(); changed(); } });
      const use = el("label", { className: "chance" }, slider, out), more = el("div"), dim = dimRow(e, lamp);
      const extra = () => {                     // what belongs to the role
        use.hidden = lamp.role === "ambient";
        const kind = lamp.role ?? lamp.night;
        more.replaceChildren(kind ? el("p", { className: "hint chance role-hint", textContent: t(`role_${kind}_h`) }) : "", ...(lamp.role === "ambient" ? [el("label", { className: "chance" }, t("ambient_until"), el("input", { type: "time", value: lamp.until, onchange: ev => { if (ev.target.value) { lamp.until = ev.target.value; changed(); } else ev.target.value = lamp.until; } }))]
          : lamp.role !== "tv" ? [] : e.dim ? [el("label", { className: "chance" }, el("input", { type: "checkbox", checked: lamp.flicker, onchange: ev => { lamp.flicker = ev.target.checked; changed(); } }), t("tv_flicker"))]
            : [el("p", { className: "hint chance", textContent: t("tv_no_dim") })]));
      };
      const night = select(lampRoles(), lamp.role ?? lamp.night ?? "", v => {
        lamp.role = v === "ambient" || v === "tv" ? v : null;
        lamp.night = lamp.role ? null : v || null;
        slider.min = least();
        if (v === "tv" && !e.dim) slider.value = 0;        // probably the plug of the television
        else if (!lamp.chance && least()) slider.value = 80;
        extra();
        lamp.chance = +slider.value;            // the slider has corrected it
        out.textContent = share();
        dim.draw();
        changed();
      });
      night.setAttribute("aria-label", `${e.name}: ${t("lamp_role")}`);
      extra();
      row.append(use, el("label", { className: "chance" }, t("lamp_role"), night), more, dim, enabledRow(e, lamp, update), powerRow(e, lamp));
    }
    return row;
  });
  if (!hits.length) rows.push(el("p", { className: "hint", textContent: t("no_match") }));
  if (hits.length > 40) rows.push(el("p", { className: "hint", textContent: t("more_lamps", { n: hits.length - 40 }) }));
  return rows;
}

const week = (value, special, ...days) => Array.from({ length: 7 }, (_, d) => days.includes(d) ? special : value);
const dayName = (d, style) => weekday(Date.UTC(2024, 0, 1 + d) / 1000, style, "UTC");   // 0 = Monday
/* ---------- usage curves ---------- */
/** Smooth curve through the points without overshoot; same as curve_at() in model.py. */
function curveAt(points, hour, top = 100) {
  const slope = k => (points[k][1] - points[k - 1][1]) / (points[k][0] - points[k - 1][0]), last = points.length - 1;
  const tangent = k => {
    if (k === 0 || k === last) return slope(Math.max(k, 1));
    const a = slope(k), b = slope(k + 1);
    if (a * b <= 0) return 0;
    const left = points[k][0] - points[k - 1][0], right = points[k + 1][0] - points[k][0], w1 = 2 * right + left, w2 = right + 2 * left;
    return (w1 + w2) / (w1 / a + w2 / b);
  };
  const found = points.findIndex(p => p[0] >= hour), i = Math.max(1, found < 0 ? last : found);
  const [x0, y0] = points[i - 1], [x1, y1] = points[i], h = x1 - x0, s = (hour - x0) / h;
  return Math.max(0, Math.min(top, y0 * (1 + 2 * s) * (1 - s) ** 2 + tangent(i - 1) * h * s * (1 - s) ** 2 + y1 * s * s * (3 - 2 * s) + tangent(i) * h * s * s * (s - 1)));
}
/** The whole curve moved by dx hours (around midnight) and dy, within low and high. */
function moveCurve(base, dx, dy, low = 0, high = 100) {
  const wrap = x => ((x % 24) + 24) % 24, y = v => Math.max(low, Math.min(high, v + dy));
  if (!wrap(dx)) return base.map(p => [p[0], y(p[1])]);
  const end = curveAt(base, wrap(-dx), high), notable = Math.max(...base.map(p => p[1])) * 0.03;
  const inner = base.slice(1, -1).map(p => [wrap(p[0] + dx), p[1]]).filter(p => p[0] >= 0.25 && p[0] <= 23.75).sort((a, b) => a[0] - b[0]);
  const seam = wrap(dx), result = [[0, end], ...inner, [24, end]];
  if (!inner.some(p => p[0] === seam) && Math.abs(curveAt(result, seam, high) - base[0][1]) > notable) {
    result.splice(result.findIndex(p => p[0] > seam), 0, [seam, base[0][1]]);
  }
  for (let i = result.length - 2; i > 0; i--) {      // no crowd of needless points around midnight
    const [x, v] = result[i], rest = result.filter((_, k) => k !== i);
    if ((x < 1 || x > 23) && Math.abs(curveAt(rest, x, high) - v) <= notable) result.splice(i, 1);
  }
  return result.map(p => [p[0], y(p[1])]);
}
const hhmm = h => `${String(Math.floor(h)).padStart(2, "0")}:${String(Math.round(h % 1 * 60)).padStart(2, "0")}`;
const minutes = v => v < 90 || v % 30 ? `${Math.round(v * 2) / 2} min` : `${(v / 60).toLocaleString(document.documentElement.lang)} h`;
/** The two curves of the editor. ticks(top): grid lines with labels. */
const CURVES = {
  curve: { low: 0, high: 100, name: "usage", hint: "curve_h", top: () => 100, step: () => 1, ticks: () => [0, 25, 50, 75, 100].map(v => [v, t("f" + v)]) },
  stay: { low: 0.5, high: 600, name: "stay_long", hint: "stay_h",
    top: max => [8, 20, 40, 60, 120, 240, 480, 600].find(v => v >= max * 1.2) ?? 600,      // room to drag upwards
    step: top => top <= 20 ? 0.5 : top <= 60 ? 1 : top <= 240 ? 5 : 10, ticks: top => [0, 1, 2, 3, 4].map(i => [top / 4 * i, minutes(top / 4 * i)]) },
};
/** Room for labels beside an axis: system fonts differ in width. */
const pen = document.createElement("canvas").getContext("2d");
function widest(labels) {
  pen.font = `11px ${getComputedStyle(document.body).fontFamily}`;
  return Math.ceil(Math.max(...labels.map(l => pen.measureText(l).width)));
}
const picked = { days: [0], key: "curve", multi: false, whole: false };      // days are kept while switching rooms and types

/** Day picker and the curves for frequency and stay of the selected days. counts(room): rooms these values belong to. */
function usageEditor(data, onchange, { disabled = false, counts }) {
  let X0 = 46;
  const X1 = 332, Y0 = 10, Y1 = 170, px = h => X0 + h / 24 * (X1 - X0), py = v => Y1 - v / top * (Y1 - Y0);
  const chips = el("div", { className: "chips", role: "group", "aria-label": t("days") }), quick = el("div", { className: "chips" });
  const tabs = el("div", { className: "chips", role: "group" });
  const hint = el("p", { className: "hint" }), readout = el("p", { className: "readout" }), pointbar = el("div", { className: "pointbar" }), stay = el("div", { className: "row" });
  const chart = svg("svg", { viewBox: "0 0 340 192", class: "chart", role: "group" });
  const history = [];
  let active = null, hover = null, drag = null, top = 100;
  picked.whole = false;
  const main = () => picked.days[0], points = () => data[picked.key][main()], kind = () => CURVES[picked.key];
  const at = (curve, hour) => curveAt(curve, hour, kind().high), rounded = v => Math.round(v / kind().step(top)) * kind().step(top);
  const setCurve = curve => picked.days.forEach(d => { data[picked.key][d] = curve.map(p => [...p]); });
  const remember = () => { history.push(copyDays(data)); if (history.length > 50) history.shift(); };
  const commit = () => { onchange(); draw(); };

  function share(hour) {
    let mine = 0, all = 0;
    const uses = C.rooms.filter(r => r.type !== "door").flatMap(usesOf);
    for (const u of uses) {
      const w = roomWeight(u.type, counts(u) ? data : u.days ?? typeDays(u.type), main(), hour);
      all += w;
      if (counts(u)) mine += w;
    }
    return all && uses.some(counts) ? Math.round(mine / all * 100) : null;
  }
  function pick(days) { picked.days = days.sort(); active = hover = null; draw(); }

  function draw() {
    const same = key => picked.days.every(d => JSON.stringify(data[key][d]) === JSON.stringify(data[key][main()]));
    chips.replaceChildren(...Array.from({ length: 7 }, (_, d) => el("button", { textContent: dayName(d, "short"), "aria-label": dayName(d, "long"), "aria-pressed": picked.days.includes(d),
      onclick: () => {
        if (!picked.multi) pick([d]);
        else if (!picked.days.includes(d)) pick([...picked.days, d]);
        else if (picked.days.length > 1) pick(picked.days.filter(x => x !== d));
        chips.children[d].focus();
      } })));
    const group = (label, days) => el("button", { textContent: label, onclick: () => { picked.multi = true; pick(days); } });
    quick.replaceChildren(el("label", {}, el("input", { type: "checkbox", checked: picked.multi, onchange: e => { picked.multi = e.target.checked; pick(picked.multi ? picked.days : [main()]); } }), t("several_days")),
      group(t("mo_fr"), [0, 1, 2, 3, 4]), group(t("sa_so"), [5, 6]), group(t("all_days"), [0, 1, 2, 3, 4, 5, 6]));
    top = kind().top(Math.max(...picked.days.flatMap(d => data[picked.key][d].map(p => p[1]))));
    chart.setAttribute("aria-label", t(kind().name));
    tabs.replaceChildren(...Object.keys(CURVES).map(key => el("button", { textContent: t(CURVES[key].name), "aria-pressed": key === picked.key, onclick: () => { picked.key = key; active = hover = null; draw(); } })));
    hint.textContent = same(picked.key) ? (disabled ? "" : `${t(kind().hint)} ${t(picked.whole ? "edit_whole" : "edit_points")}`) : t("curves_differ", { day: dayName(main(), "long") });
    drawChart();

    const p = active != null && points()[active], fixed = active === 0 || active === points().length - 1;
    const undo = el("button", { textContent: t("undo"), disabled: !history.length, onclick: () => { Object.assign(data, history.pop()); active = null; commit(); } });
    const whole = el("button", { textContent: t("whole_curve"), "aria-pressed": picked.whole, onclick: () => { picked.whole = !picked.whole; active = null; draw(); } });
    let taken = p && hhmm(p[0] % 24);
    const take = e => {            // not with every digit, as "change" would
      const [h, m] = e.target.value.split(":").map(Number), x = Math.round((h + m / 60) * 4) / 4;
      if (e.target.value === taken || !Number.isFinite(x)) return;
      taken = e.target.value;
      remember(); movePoint(x, p[1]); commit();
    };
    pointbar.replaceChildren(...(disabled ? [] : p ? [
      el("input", { type: "time", step: 900, value: taken, disabled: fixed, "aria-label": t("time"), onblur: take, onkeydown: e => { if (e.key === "Enter") take(e); } }),
      el("input", { type: "number", min: kind().low, max: kind().high, step: "any", value: p[1], "aria-label": t(kind().name), onchange: e => { if (Number.isFinite(e.target.valueAsNumber)) { remember(); movePoint(p[0], e.target.valueAsNumber); commit(); } } }),
      el("button", { className: "danger", textContent: t("del_point"), disabled: fixed, onclick: removePoint }), undo] : [whole, undo]));

    stay.replaceChildren(...(picked.key !== "stay" ? [] : [["spread", 0, 200]]).map(([key, min, max]) => {
      const input = el("input", { type: "number", min, max, step: "any", inputMode: "decimal", disabled, value: same(key) ? data[key][main()] : "", placeholder: "…" });
      input.onchange = () => {
        if (!Number.isFinite(input.valueAsNumber)) { draw(); return; }
        remember();
        const v = Math.min(max, Math.max(min, input.valueAsNumber));
        picked.days.forEach(d => { data[key][d] = v; });
        commit();
      };
      return field(t(key), input, t("spread_h"));
    }));
  }

  function drawChart() {
    const trace = (curve, factor = 1) => Array.from({ length: 97 }, (_, i) => `${px(i / 4).toFixed(1)} ${py(Math.min(top, at(curve, i / 4) * factor)).toFixed(1)}`);
    const ticks = kind().ticks(top);
    X0 = Math.max(46, 8 + widest(ticks.map(([, name]) => name)));
    const line = curve => "M" + trace(curve).join("L"), spread = data.spread[main()] / 100;
    const label = (x, y, anchor, text) => svg("text", { x, y, "text-anchor": anchor }, text);
    const parts = [];
    ticks.forEach(([v, name]) => parts.push(svg("line", { class: "grid", x1: X0, x2: X1, y1: py(v), y2: py(v) }), label(X0 - 6, py(v) + 4, "end", name)));
    for (let h = 0; h <= 24; h += 4) parts.push(svg("line", { class: "grid", x1: px(h), x2: px(h), y1: Y1, y2: Y1 + 4 }), label(px(h), Y1 + 17, "middle", h));
    const shown = new Set([JSON.stringify(points())]);
    for (const d of picked.days) {
      const curve = data[picked.key][d], key = JSON.stringify(curve);
      if (!shown.has(key)) { shown.add(key); parts.push(svg("path", { class: "other", d: line(curve) })); }
    }
    const d = line(points()), time = active != null ? points()[active][0] : hover;
    parts.push(svg("path", { class: "area", d: picked.key === "curve" ? `${d}L${X1} ${Y1}L${X0} ${Y1}Z`
      : "M" + [...trace(points(), 1 + spread), ...trace(points(), Math.max(0, 1 - spread)).reverse()].join("L") + "Z" }), svg("path", { class: "curve", d }));
    if (time != null) parts.push(svg("line", { class: "cross", x1: px(time), x2: px(time), y1: Y0, y2: Y1 }));
    if (!disabled && !picked.whole) points().forEach((p, i) => {
      const name = `${hhmm(p[0])}, ${picked.key === "stay" ? minutes(p[1]) : Math.round(p[1])}`;
      const handle = svg("circle", { class: "handle", cx: px(p[0]), cy: py(p[1]), r: 14, tabindex: 0, role: "button", "aria-label": name });
      handle.onkeydown = e => pointKey(e, i);
      parts.push(handle, svg("circle", { class: i === active ? "point active" : "point", cx: px(p[0]), cy: py(p[1]), r: i === active ? 7 : 5, "pointer-events": "none" }));
    });
    chart.replaceChildren(...parts);
    chart.setAttribute("class", `chart${disabled ? "" : " edit"}${picked.whole ? " whole" : ""}`);
    if (time == null) readout.textContent = "";
    else if (picked.key === "stay") {
      const mean = at(points(), time), whole = v => Math.round(v);
      readout.textContent = `${hhmm(time)} · ${t("stays", { mean: whole(mean), from: whole(Math.max(mean * 0.1, mean * (1 - spread))), to: whole(mean * (1 + spread)) })}`;
    } else {
      const part = share(time);
      readout.textContent = `${hhmm(time)} · ${t("usage")} ${Math.round(at(points(), time))}/100` + (part == null ? "" : ` · ${t("share", { n: part })}`);
    }
  }
  function movePoint(x, y) {
    const curve = points().map(p => [...p]), last = curve.length - 1;
    if (active > 0 && active < last) curve[active][0] = Math.min(curve[active + 1][0] - 0.25, Math.max(curve[active - 1][0] + 0.25, x));
    curve[active][1] = Math.min(kind().high, Math.max(kind().low, y));
    setCurve(curve);
  }
  function removePoint() {
    if (active == null || active === 0 || active === points().length - 1) return;
    remember();
    setCurve(points().filter((_, i) => i !== active));
    active = null;
    commit();
  }
  function pointKey(e, i) {
    const step = { ArrowLeft: [-0.25, 0], ArrowRight: [0.25, 0], ArrowUp: [0, 2 * kind().step(top)], ArrowDown: [0, -2 * kind().step(top)] }[e.key];
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); active = i; }
    else if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); active = i; removePoint(); return; }
    else if (step) { e.preventDefault(); active = i; const p = points()[i]; remember(); movePoint(p[0] + step[0], p[1] + step[1]); onchange(); }
    else return;
    draw();
    chart.querySelectorAll(".handle")[i]?.focus();
  }
  const where = e => {
    const b = chart.getBoundingClientRect(), k = 340 / b.width, x = (e.clientX - b.left) * k, y = (e.clientY - b.top) * k;
    return { x, y, h: Math.min(24, Math.max(0, (x - X0) / (X1 - X0) * 24)), v: (Y1 - y) / (Y1 - Y0) * top };
  };
  const nearest = pos => {
    const far = points().map(p => Math.hypot(px(p[0]) - pos.x, py(p[1]) - pos.y)), i = far.indexOf(Math.min(...far));
    return far[i] < 22 ? i : null;
  };
  chart.onpointerdown = e => {
    if (e.button || disabled || drag) return;
    if (pointbar.contains(document.activeElement)) document.activeElement.blur();       // takes over what has been typed
    const pos = where(e);
    chart.setPointerCapture(e.pointerId);
    drag = { id: e.pointerId, pos, point: picked.whole ? null : nearest(pos), base: points().map(p => [...p]), moved: false };
  };
  chart.onpointermove = e => {
    const pos = where(e);
    if (!drag) { if (e.pointerType === "mouse" && active == null) { hover = Math.round(pos.h * 4) / 4; drawChart(); } return; }
    if (e.pointerId !== drag.id || (!drag.moved && Math.hypot(pos.x - drag.pos.x, pos.y - drag.pos.y) < 5)) return;
    if (!drag.moved) {
      drag.moved = true;
      remember();
      if (!picked.whole && drag.point == null) {      // pull a new point out of the curve
        const x = Math.round(drag.pos.h * 4) / 4, clash = drag.base.findIndex(p => Math.abs(p[0] - x) < 0.25);
        if (clash >= 0 || drag.base.length >= 30) drag.point = clash >= 0 ? clash : drag.base.reduce((a, p, i) => Math.abs(p[0] - x) < Math.abs(drag.base[a][0] - x) ? i : a, 0);
        else { drag.point = drag.base.findIndex(p => p[0] > x); drag.base.splice(drag.point, 0, [x, rounded(at(drag.base, x))]); }
      }
    }
    const dx = Math.round((pos.h - drag.pos.h) * 4) / 4, dy = rounded(pos.v - drag.pos.v);
    if (picked.whole) { hover = null; setCurve(moveCurve(drag.base, dx, dy, kind().low, top)); }
    else { active = drag.point; setCurve(drag.base); movePoint(drag.base[active][0] + dx, Math.min(top, drag.base[active][1] + dy)); }
    drawChart();
  };
  chart.onpointerup = chart.onpointercancel = e => {
    if (!drag || e.pointerId !== drag.id) return;
    const { moved, point } = drag;
    drag = null;
    if (moved) commit();
    else { active = point === active ? null : point; hover = null; draw(); }
  };
  chart.onpointerleave = () => { if (!drag && hover != null) { hover = null; drawChart(); } };
  chart.ondblclick = e => { const i = picked.whole || disabled ? null : nearest(where(e)); if (i != null) { active = i; removePoint(); } };
  draw();
  return [tabs, chips, quick, hint, chart, readout, pointbar, stay, ...(disabled ? [] : [copyPanel(data, main, remember, commit)])];
}

/** Table with one row per weekday and one row to set them all. columns: [label, key, make(value, set)] */
function dayTable(data, columns, onchange, { disabled = false, check = null } = {}) {
  const table = el("table", { className: `days${check ? " wide" : ""}${columns.length > 2 ? " narrow" : ""}` });
  const fill = () => {
    const active = table.contains(document.activeElement) && document.activeElement, focused = active && active.getAttribute("aria-label");
    const row = (label, value, set, off, all) => {
      const box = check && el("input", { type: "checkbox", "aria-label": label.long, checked: check.get(all ? null : label.day), onchange: ev => { check.set(all ? null : label.day, ev.target.checked); onchange(); fill(); } });
      return el("tr", { className: all ? "all" : "" }, el("th", { scope: "row" }, check ? el("label", {}, box, label.text) : label.text),
        ...columns.map(([name, key, make]) => {
          const input = make(value(key), v => { set(key, v); onchange(); });
          input.disabled = off;
          input.setAttribute("aria-label", `${label.long}: ${name}`);
          return el("td", {}, input);
        }));
    };
    const same = key => data[key].every(v => v === data[key][0]) ? data[key][0] : null;
    const parts = [el("thead", {}, el("tr", {}, el("th"), ...columns.map(([name]) => el("th", { scope: "col", textContent: name })))),
      el("tbody", {}, row({ text: t("all_days"), long: t("all_days") }, same, (key, v) => { data[key] = Array(7).fill(v); setTimeout(fill); }, disabled, true),
        ...Array.from({ length: 7 }, (_, d) => row({ day: d, text: dayName(d, "short"), long: dayName(d, "long") }, key => data[key][d],
          (key, v) => { data[key][d] = v; setTimeout(fill); }, disabled || (check && !check.get(d)), false)))];
    if (active && active.type === "time") {      // it reports every digit: whoever is typing has to stay in this field
      const fresh = [...parts[1].querySelectorAll("td, th")], at = [...table.tBodies[0].querySelectorAll("td, th")].indexOf(active.parentNode), value = fresh[at].firstChild.value;
      if (active.value !== value) active.value = value;
      [...table.tBodies[0].querySelectorAll("td, th")].forEach((cell, i) => { if (i !== at) cell.replaceWith(fresh[i]); });
      return;
    }
    table.replaceChildren(...parts);
    if (focused) [...table.querySelectorAll("[aria-label]")].find(n => n.getAttribute("aria-label") === focused)?.focus();
  };
  fill();
  return table;
}
const timeCell = (value, set) => el("input", { type: "time", value: value ?? "", className: value ? "" : "empty", onchange: e => {
  if (e.target.value) set(value = e.target.value); else e.target.value = value ?? "";
  e.target.classList.toggle("empty", !e.target.value);
} });
const numberCell = (min, max) => (value, set) => el("input", { type: "number", min, max, step: "any", inputMode: "decimal", value: value ?? "", placeholder: "…",
  onchange: e => { const v = e.target.valueAsNumber; if (Number.isFinite(v)) set(Math.min(max, Math.max(min, v))); else e.target.value = value ?? ""; } });
const USAGE = [[0, "u0"], [0.5, "u05"], [1, "u1"], [1.5, "u15"], [2, "u2"], [3, "u3"]];
function usageCell(value, set) {
  const near = value == null ? "" : USAGE.reduce((a, b) => Math.abs(b[0] - value) < Math.abs(a[0] - value) ? b : a)[0];
  return select([...(value == null ? [["", "…"]] : []), ...USAGE.map(([v, k]) => [v, t(k)])], near, v => { if (v !== "") set(+v); });
}
/** Copies the values of one weekday to others. before()/after(): around the change. */
function copyPanel(data, source, before, after) {
  const box = el("details", { className: "copy" }), parts = [[t("usage"), data.curve ? ["curve"] : ["usage"]], [t("stay"), data.curve ? ["stay", "spread"] : ["mean", "sd"]]];
  const what = new Set([0, 1]), targets = new Set();
  let from = 0;
  const fill = () => {
    const ready = what.size && targets.size;
    body.replaceChildren(
      field(t("copy_from"), select(Array.from({ length: 7 }, (_, d) => [d, dayName(d, "long")]), from, v => { from = +v; targets.delete(from); fill(); })),
      el("div", { className: "chips" }, ...parts.map(([name], i) => el("label", {}, el("input", { type: "checkbox", checked: what.has(i), onchange: e => { if (e.target.checked) what.add(i); else what.delete(i); fill(); } }), name))),
      el("div", { className: "chips", role: "group", "aria-label": t("copy_to") }, ...Array.from({ length: 7 }, (_, d) => el("button", { textContent: dayName(d, "short"), "aria-label": dayName(d, "long"), "aria-pressed": targets.has(d), disabled: d === from,
        onclick: () => { if (!targets.delete(d)) targets.add(d); fill(); } }))),
      el("div", { className: "chips" }, ...[["mo_fr", [0, 1, 2, 3, 4]], ["sa_so", [5, 6]], ["all_days", [0, 1, 2, 3, 4, 5, 6]]].map(([name, days]) => el("button", { textContent: t(name),
        onclick: () => { targets.clear(); days.forEach(d => { if (d !== from) targets.add(d); }); fill(); } }))),
      el("button", { className: "primary", textContent: t("copy"), disabled: !ready, onclick: () => {
        before();
        const n = targets.size;
        for (const i of what) for (const key of parts[i][1]) for (const d of targets) data[key][d] = structuredClone(data[key][from]);
        targets.clear();
        box.open = false;
        after();
        toast(t("copied", { day: dayName(from, "long"), n }));
      } }));
  };
  const body = el("div", {});
  box.append(el("summary", { textContent: t("copy_title") }), body);
  box.ontoggle = () => { if (box.open) { from = source(); targets.delete(from); fill(); } };
  return box;
}
/** Curve for most rooms; bedrooms, bathrooms and hallways follow the ways of the people and get a simple table. */
function daysEditor(type, days, onchange, options) {
  if (!D.profiles[type]) return usageEditor(days, onchange, options);
  return [el("p", { className: "hint", textContent: t({ bedroom: "routine_bedroom", hallway: "routine_hall", stairs: "routine_hall" }[type] ?? "routine_bath") }),
    dayTable(days, [[t("used"), "usage", usageCell], [t("stay_short"), "mean", numberCell(0.2, 600)], [t("sd_short"), "sd", numberCell(0, 300)]], onchange, options),
    ...(options.disabled ? [] : [copyPanel(days, () => 0, () => {}, () => {
      onchange();
      const top = $("content").scrollTop;
      renderPanel();
      $("content").scrollTop = top;
    })])];
}
/** Chance of a room at a time of day, relative to the others; same as weight() in model.py. */
function roomWeight(type, days, day, hour) {
  const profile = D.profiles[type];
  if (!profile) return (curveAt(days.curve[day], hour) / 100) ** 2;
  return profile[hour >= 5 && hour < 10 ? 0 : hour >= 10 && hour < 17 ? 1 : hour >= 17 && hour < 22 ? 2 : 3] * days.usage[hour < 5 ? (day + 6) % 7 : day];
}
const copyDays = days => structuredClone(Object.fromEntries(["mean", "sd", "usage", "curve", "stay", "spread"].filter(k => days[k]).map(k => [k, days[k]])));
const typeDays = type => C.types[type] ?? D.types[type];

function typesPanel() {
  const used = new Set(C.rooms.flatMap(r => usesOf(r).map(u => u.type))), all = Object.keys(D.types).filter(k => k !== "door");
  if (!shownType) shownType = all.find(k => used.has(k)) ?? all[0];
  const type = shownType, rooms = C.rooms.flatMap(r => usesOf(r).filter(u => u.type === type).map(u => ({ name: r.name, days: u.days }))), names = list => list.map(r => r.name).join(", ");
  const follow = rooms.filter(r => !r.days), own = rooms.filter(r => r.days);
  const days = copyDays(typeDays(type));
  const reset = el("button", { textContent: t("reset_type"), disabled: !C.types[type], onclick: () => { delete C.types[type]; changed(); renderPanel(); } });
  return [
    learnButton(),
    el("p", { className: "hint", textContent: t("types_h") }),
    field(t("type"), select([...all.filter(k => used.has(k)), ...all.filter(k => !used.has(k))].map(k => [k, L.types[k]]), type, v => { shownType = v; renderPanel(); })),
    ...daysEditor(type, days, () => { C.types[type] = days; reset.disabled = false; changed(); }, { counts: u => u.type === type && !u.days }),
    el("p", { className: "hint", textContent: follow.length ? t("applies_to", { rooms: names(follow) }) : t("applies_none") }),
    own.length ? el("p", { className: "hint", textContent: t("own_values_in", { rooms: names(own) }) }) : null,
    el("p", {}, reset),
  ].filter(Boolean);
}
/** The variation of the times, explained with the times of this person. */
function jitterField(p) {
  const hint = el("em"), day = p.wake[0], at = offset => { const [h, m] = day.split(":").map(Number), v = (h * 60 + m + offset + 1440) % 1440; return `${String(Math.floor(v / 60)).padStart(2, "0")}:${String(v % 60).padStart(2, "0")}`; };
  const explain = () => { hint.textContent = p.jitter ? t("jitter_h", { n: p.jitter, time: day, from: at(-p.jitter), to: at(p.jitter) }) : t("jitter_0"); };
  explain();
  return el("label", { className: "field" }, el("span", { textContent: t("jitter") }), number(p, "jitter", 0, 120, 1, explain), hint);
}
function personsPanel() {
  const beds = [["", t("auto")], ...C.rooms.filter(r => r.type !== "door").map(r => [r.id, r.name])];
  return [learnButton(), el("p", { className: "hint", textContent: t("persons_h") }), ...C.persons.map(p => el("div", { className: "person" },
    el("div", { className: "head" },
      el("input", { type: "color", value: p.color, "aria-label": t("person"), oninput: e => { p.color = e.target.value; changed(); renderLive(); } }),
      Object.assign(text(p, "name", renderLive), { ariaLabel: t("name") }),
      el("button", { className: "danger", textContent: t("remove"), onclick: () => { C.persons = C.persons.filter(x => x !== p); changed(); renderPanel(); renderNotes(); renderLive(); } })),
    dayTable(p, [[t("wake"), "wake", timeCell], [t("sleep"), "sleep", timeCell]], changed),
    el("h3", { textContent: t("away_title") }),
    el("label", { className: "check" }, el("input", { type: "checkbox", checked: p.out, onchange: e => { p.out = e.target.checked; changed(); renderPanel(); renderNotes(); } }),
      el("span", {}, t("out"), el("span", { className: "hint", textContent: t("out_h") }))),
    ...(p.out ? [dayTable(p, [[t("out_from"), "out_from", timeCell], [t("out_to"), "out_to", timeCell], [t("out_percent"), "out_percent", numberCell(0, 100)]], changed, { check: {
      get: d => d == null ? p.out_days.length === 7 : p.out_days.includes(d),
      set: (d, on) => { p.out_days = d == null ? (on ? [0, 1, 2, 3, 4, 5, 6] : []) : on ? [...p.out_days, d].sort() : p.out_days.filter(x => x !== d); },
    } }), el("p", { className: "hint", textContent: t("out_percent_h") })] : []),
    field(t("errand_percent"), number(p, "errand_percent", 0, 100, 1, renderNotes), t("errand_percent_h")),
    el("h3", { textContent: t("more") }),
    jitterField(p),
    field(t("bedroom"), select(beds.filter(([id]) => !id || !C.zones.length || id === p.bedroom || room(id).zones.includes(p.zone)), p.bedroom ?? "", v => { p.bedroom = v || null; changed(); })), ...zoneOfPerson(p))),
  el("button", { textContent: t("add_person"), disabled: C.persons.length >= 12, onclick: () => {
    const n = C.persons.length;
    C.persons.push({ id: newId(), name: `${t("person")} ${n + 1}`, color: D.colors[n % D.colors.length], 
      wake: week("07:00", "08:30", 5, 6), sleep: week("23:00", "23:45", 4, 5), out: false, out_days: [0, 1, 2, 3, 4], out_from: week("08:00"), out_to: week("17:00"), out_percent: week(100), errand_percent: 0, jitter: 30, bedroom: null, zone: C.persons.at(-1)?.zone ?? C.zones[0]?.id ?? null, visits: [], visit_percent: 15 });
    changed(); renderPanel(); renderNotes();
  } })];
}

/** Switches of the modules. The lamps are a setting; the others are entities in Home Assistant. */
function moduleSwitches() {
  const row = (key, name, hint, checked, onchange, disabled) => el("div", { className: "module" },
    el("label", { className: "switch" }, el("span", { textContent: t(name) }), el("input", { type: "checkbox", id: "module-" + key, role: "switch", checked, disabled, onchange }), el("i")),
    el("p", { className: "hint", textContent: t(hint) }));
  const other = part => async e => {
    const on = e.target.checked;        // a live message may reset the box while saving
    try { await mostly(); await api("POST", "switch", { on, part }); }
    catch (err) { e.target.checked = live[part].on; toast(t("failed", { e: err.message })); }
  };
  return [el("h3", { textContent: t("modules"), style: "margin-top:0" }), el("p", { className: "hint", textContent: t("modules_h") }),
    row("lamps", "lights", "module_lamps_h", C.settings.module_lamps, e => { C.settings.module_lamps = e.target.checked; changed(); renderLive(); }),
    row("shutters", "covers", hasCovers() ? "module_shutters_h" : D.covers.length ? "shutters_choose" : "shutters_none", live.shutters.on, other("shutters"), !hasCovers()),
    row("music", "music", hasMusic() ? "module_music_h" : "music_choose", live.music.on, other("music"), !hasMusic())];
}
function liveModules() {
  for (const part of ["shutters", "music"]) {
    const box = $("module-" + part);
    if (box) { box.checked = live[part].on; box.disabled = !live.connected || !(part === "music" ? hasMusic() : hasCovers()); }
  }
}
function nightSettings() {
  const s = C.settings;
  const hint = el("em"), box = el("div", { className: "sub" });
  const show = () => { hint.textContent = t(`night_lights_from_${s.night_lights_from}_h`); box.hidden = !s.night_lights_off; };
  box.append(field(t("night_lights_from"), select(["one", "all"].map(k => [k, t("night_lights_from_" + k)]), s.night_lights_from, v => { s.night_lights_from = v; changed(); show(); }), " "));
  box.querySelector("em").replaceWith(hint);
  show();
  return [flag("night_lights_off", show), box];
}
/** Only lamps with a label take part. */
function labelSetting() {
  const s = C.settings, known = D.labels.some(l => l.id === s.lamp_label);
  if (!D.labels.length && !s.lamp_label) return [];
  return [field(t("lamp_label"), select([["", t("lamp_label_all")], ...(s.lamp_label && !known ? [[s.lamp_label, s.lamp_label]] : []), ...D.labels.map(l => [l.id, l.name])], s.lamp_label, v => { s.lamp_label = v; changed(); }), t("lamp_label_h"))];
}
function settingsPanel() {
  const s = C.settings, f = (key, min, max) => field(t(key), number(s, key, min, max), t(key + "_h"));
  return [...moduleSwitches(), ...followSettings(), ...daySettings(), ...zoneSettings(), ...presenceSettings(), el("h3", { textContent: t("lights") }), f("forget_percent", 0, 100), f("forget_minutes", 1, 600), f("night_trip_percent", 0, 100), ...nightSettings(), ...labelSetting(), ...lightRules(C), f("sun_elevation", -18, 20), ...(C.rooms.some(r => r.lamps.some(l => l.role === "tv")) ? [f("tv_percent", 0, 100), f("tv_flicker_seconds", 1, 60)] : []), ...checkSettings(),
    ...shutterSettings(), ...musicSettings(), ...problemSettings(), ...lookSettings(), ...entitySettings(), ...automationSettings(), ...saveSettings()];
}

function renderLog() {
  const list = $("log"), entries = live.sim?.log ?? [];
  if (!list) return;
  const key = `${live.preview ? "p" : "r"}${entries.at(-1)?.n ?? 0}-${entries.at(-1)?.t ?? 0}`;
  if (list.dataset.key === key) return;
  list.dataset.key = key;
  list.replaceChildren(...(entries.length ? [...entries].reverse().map(e => el("li", {}, el("time", { textContent: clock(e.t) }), el("span", { textContent: t("l_" + e.code, e) })))
    : [el("li", { className: "hint", textContent: t(editing ? "no_log" : "no_log_yet") })]));
}

/* ---------- buttons ---------- */
function freeSpot(w, h) {
  for (let y = 0; ; y += GRID) for (let x = 0; x <= 800; x += GRID)
    if (!C.rooms.some(r => x < r.x + r.w + GRID && x + w + GRID > r.x && y < r.y + r.h + GRID && y + h + GRID > r.y)) return { x, y };
}
const overlaps = (a, b) => a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
/** A free place directly next to a room. */
function spotBeside(r, w, h) {
  const spots = [];
  for (let y = r.y; y + h <= r.y + Math.max(r.h, h); y += GRID) spots.push({ x: r.x - w, y }, { x: r.x + r.w, y });
  for (let x = r.x; x + w <= r.x + Math.max(r.w, w); x += GRID) spots.push({ x, y: r.y + r.h }, { x, y: r.y - h });
  return spots.find(s => !C.rooms.some(o => overlaps({ ...s, w, h }, o)));
}
function makeRoom(name, type, extra = {}) {
  const w = 180, h = 120;
  const r = { id: newId(), name, type, ...freeSpot(w, h), w, h, days: null, windowless: false, area_id: null, lamps: [], also: [], floor: null, zones: [...(room(selected)?.zones ?? C.zones.slice(0, 1).map(z => z.id))], ...extra };
  checkStairs(r);
  C.rooms.push(r);
  return r;
}
function setConnecting(on) { connecting = on; connectFrom = selectedLink = null; markSelection(); renderLinks(); renderNotes(); }

$("add-room").onclick = () => {
  setConnecting(false);
  const beside = room(selected), spot = beside && spotBeside(beside, 180, 120);       // on the floor somebody is working on
  selected = makeRoom(t("new_room"), "other", spot ?? {}).id; tab = "room"; lampQuery = "";
  changed(); render(); fit();
  $("content").querySelector("input")?.select();
};
$("add-door").onclick = () => {
  setConnecting(false);
  const halls = C.rooms.filter(r => hasType(r, "hallway")), size = { w: 120, h: 80 };
  const hall = halls.find(r => /eingang|entr|diele|vestib/i.test(r.name)) ?? halls[0];
  const door = makeRoom(L.types.door, "door", { ...size, ...((hall && spotBeside(hall, size.w, size.h)) || freeSpot(size.w, size.h)) });
  if (hall) C.links.push({ a: door.id, b: hall.id });
  selected = door.id; tab = "room";
  changed(); render(); fit();
};
$("connect").onclick = () => setConnecting(!connecting);
$("zoom-in").onclick = () => zoom(1.25);
$("zoom-out").onclick = () => zoom(0.8);
$("zoom-fit").onclick = fit;
document.querySelectorAll("nav button").forEach(b => { b.onclick = () => { tab = b.dataset.tab; renderPanel(); $("content").scrollTop = 0; renderLive(); }; });
document.addEventListener("keydown", e => {
  if (!editing) return;
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "z" && !gesture && !document.querySelector("dialog[open]") && !e.target.closest?.("input:not([type=checkbox]), select, textarea, .chart")) { e.preventDefault(); undoPlan(); return; }
  if (e.key === "Escape" && connecting) setConnecting(false);
  // Backspace is the delete key of a Mac. A point of a curve handles the key itself.
  if ((e.key !== "Delete" && e.key !== "Backspace") || e.defaultPrevented || e.repeat || gesture) return;
  if (document.querySelector("dialog[open]") || e.target.closest?.("input:not([type=checkbox]), select, textarea")) return;
  const r = room(e.target.closest?.(".room")?.dataset.id ?? selected);
  if (r) { e.preventDefault(); deleteRoom(r); }
});
$("enabled").onchange = async e => {
  const on = e.target.checked;          // a live message may reset the box while saving
  try { if (on) await mostly(); await api("POST", "switch", { on }); }
  catch (err) { e.target.checked = live.enabled; toast(t("failed", { e: err.message })); }
};
const preview = async action => {
  const start = $("pv-start").value, day = $("pv-day").value, speed = +$("pv-speed").value, real = $("pv-live").checked;
  try { if (action === "start") await settled(); await api("POST", "preview", { action, start: start === "" ? null : +start, day: day === "" ? null : +day, speed, live: real }); }
  catch (err) { toast(t("failed", { e: err.message })); }
};
$("pv-toggle").onclick = () => preview(live.preview ? "stop" : "start");
$("pv-live").onchange = () => { renderLive(); if (live.preview) preview("speed"); };
$("pv-speed").onchange = () => { if (live.preview) preview("speed"); };
window.addEventListener("beforeunload", e => { if (dirty) { save(); e.preventDefault(); } });

(async function start() {
  try { await load(); fit(); listen(); }
  catch (e) { $("status").textContent = e.message; setTimeout(start, 3000); }
})();
