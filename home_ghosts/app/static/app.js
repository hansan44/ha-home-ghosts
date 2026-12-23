"use strict";
const $ = id => document.getElementById(id);
const GRID = 20, GAP = 5;                  // GAP: tiles are drawn this much smaller, so connections show between them
let D, C, live, L = I18N.en;                // bootstrap data, config, live state, texts
let tab = "room", selected = null, selectedLink = null, connecting = false, connectFrom = null;
let view = { x: 40, y: 40, k: 1 }, saveTimer = null, saving = false, dirty = false, lampQuery = "", shownType = null, gesture = null;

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
  const res = await fetch("api/" + path, { method, headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body) });
  if (!res.ok) {
    const text = await res.text();
    let message = text;
    try { message = JSON.parse(text).error; } catch { /* plain text */ }
    throw Object.assign(new Error(message || res.statusText), { status: res.status });
  }
  return res.json();
}

/* ---------- saving ---------- */
function changed() {
  dirty = true;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(save, 500);
}
async function save() {
  if (saving || !dirty) return;
  saving = true; dirty = false;
  try {
    D.rev = (await api("PUT", "config", { rev: D.rev, config: C })).rev;
  } catch (e) {
    if (e.status === 409) { await load(); toast(t("conflict")); }
    else {
      toast(t("save_failed", { e: e.message }));
      dirty = true;
      saveTimer = setTimeout(save, 5000);
    }
    saving = false;
    return;
  }
  saving = false;
  if (dirty) save();
}

/* ---------- loading and live updates ---------- */
async function load() {
  D = await api("GET", "bootstrap");
  C = D.config; live = D.live; dirty = false;
  const lang = I18N[D.language] ? D.language : "en";
  L = I18N[lang];
  document.documentElement.lang = lang;
  document.querySelectorAll("[data-t]").forEach(n => { n.textContent = t(n.dataset.t); });
  if (!room(selected)) selected = null;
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
  render();
}
function listen() {
  const url = new URL("api/live", location.href);
  url.protocol = url.protocol.replace("http", "ws");
  const ws = new WebSocket(url);
  ws.onmessage = e => {
    const before = live;
    live = JSON.parse(e.data);
    if (live.rev > D.rev && !saving && !dirty && !gesture) { D.rev = live.rev; load(); return; }
    if (live.connected && (!before.connected || (D.error && !D.retried))) { D.retried = true; if (!dirty && !saving) load(); }
    renderLive();
  };
  ws.onclose = () => {
    $("status").textContent = t("st_server");
    setTimeout(async () => { try { if (!dirty) await load(); } catch { /* try again */ } listen(); }, 3000);
  };
}

/* ---------- floor plan ---------- */
function render() { renderPlan(); renderPanel(); renderLive(); }

function renderPlan() {
  $("rooms").replaceChildren(...C.rooms.map(r => {
    const isDoor = r.type === "door";
    const node = el("div", { className: isDoor ? "room door" : "room", tabIndex: 0, style: tileStyle(r) },
      isDoor && svg("svg", { viewBox: "0 0 24 24", class: "icon", "aria-hidden": "true" }, svg("path", { d: "M5 21V3h14v18h2v2H3v-2zm10-9a1.3 1.3 0 1 0 0 2.6 1.3 1.3 0 0 0 0-2.6z", "fill-rule": "evenodd" })),
      el("b", { textContent: r.name }), el("small", { textContent: tileInfo(r) }),
      el("span", { className: "forgot" }), el("div", { className: "people" }), el("div", { className: "grip" }));
    node.dataset.id = r.id;
    node.setAttribute("role", "button");
    node.onkeydown = e => {
      const d = { ArrowLeft: [-GRID, 0], ArrowRight: [GRID, 0], ArrowUp: [0, -GRID], ArrowDown: [0, GRID] }[e.key];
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
const tileInfo = r => r.type === "door" ? "" : L.types[r.type] === r.name ? lampCount(r) : `${L.types[r.type]} · ${lampCount(r)}`;
const tileStyle = r => `left:${r.x + GAP}px;top:${r.y + GAP}px;width:${r.w - 2 * GAP}px;height:${r.h - 2 * GAP}px`;
const roomNode = id => document.querySelector(`.room[data-id="${id}"]`);

function placeRoom(r) {
  roomNode(r.id).style.cssText = tileStyle(r);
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
}
function tapRoom(id) {
  selectedLink = null;
  if (!connecting) {
    selected = id; tab = "room"; lampQuery = "";
    markSelection(); renderLinks(); renderPanel(); renderLive();
    $("content").scrollTop = 0;
    return;
  }
  if (!connectFrom || connectFrom === id) {
    connectFrom = connectFrom ? null : id;
  } else {
    if (!C.links.some(l => (l.a === connectFrom && l.b === id) || (l.b === connectFrom && l.a === id))) {
      C.links.push({ a: connectFrom, b: id }); changed();
    }
    connectFrom = null;
  }
  markSelection(); renderLinks(); renderNotes();
}
function groupsOfRooms() {
  const seen = new Set(), groups = [];
  for (const r of C.rooms) {
    if (seen.has(r.id)) continue;
    const group = [r.id]; seen.add(r.id);
    for (const id of group) for (const l of C.links) {
      const other = l.a === id ? l.b : l.b === id ? l.a : null;
      if (other && !seen.has(other)) { seen.add(other); group.push(other); }
    }
    groups.push(group);
  }
  return groups.sort((a, b) => b.length - a.length);
}
function renderNotes() {
  const notes = [];
  if (connecting) notes.push(t(connectFrom ? "connect_b" : "connect_a"));
  else if (C.rooms.length) {
    const isolated = groupsOfRooms().slice(1).flat();
    if (isolated.length) notes.push(t("warn_isolated", { rooms: isolated.map(i => room(i).name).join(", ") }));
    if (C.persons.some(p => p.out || p.errand_percent) && !C.rooms.some(r => r.type === "door")) notes.push(t("warn_door"));
    if (!C.persons.length) notes.push(t("warn_person"));
    if (!C.rooms.some(r => r.lamps.length)) notes.push(t("warn_lamps"));
    if (C.persons.length && !C.rooms.some(r => r.type === "bedroom")) notes.push(t("warn_bed"));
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
  const x0 = Math.min(...C.rooms.map(r => r.x)), y0 = Math.min(...C.rooms.map(r => r.y));
  const w = Math.max(...C.rooms.map(r => r.x + r.w)) - x0, h = Math.max(...C.rooms.map(r => r.y + r.h)) - y0;
  const cw = $("canvas").clientWidth, ch = $("canvas").clientHeight;
  const k = Math.max(0.2, Math.min(1.3, (cw - 40) / w, (ch - 40) / h));
  view = { k, x: (cw - w * k) / 2 - x0 * k, y: (ch - h * k) / 2 - y0 * k };
  applyView();
}
const pointers = new Map();
function local(e) { const b = $("canvas").getBoundingClientRect(); return { x: e.clientX - b.left, y: e.clientY - b.top }; }
const snap = v => Math.round(v / GRID) * GRID;

$("canvas").addEventListener("pointerdown", e => {
  if (e.button || e.target.closest(".links")) return;
  pointers.set(e.pointerId, local(e));
  $("canvas").setPointerCapture(e.pointerId);
  if (pointers.size === 2) { settle(); gesture = { kind: "pinch" }; return; }
  if (pointers.size > 2) return;
  const node = e.target.closest(".room"), r = node && room(node.dataset.id);
  gesture = { kind: !r || connecting ? "pan" : e.target.classList.contains("grip") ? "size" : "move",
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
  if (gesture.kind === "move") { r.x = snap(from.x + dx / view.k); r.y = snap(from.y + dy / view.k); }
  else {
    const door = r.type === "door";
    r.w = Math.max(door ? 60 : 100, snap(from.w + dx / view.k)); r.h = Math.max(door ? 60 : 80, snap(from.h + dy / view.k));
  }
  placeRoom(r);
});
function settle() {
  if (gesture?.moved && gesture.r && gesture.kind !== "pan") changed();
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

function renderLive() {
  const on = new Set(live.on), sim = live.sim, running = !!live.preview;
  $("enabled").checked = live.enabled;
  $("enabled").disabled = !live.connected;
  $("preview-bar").classList.toggle("active", running);
  $("pv-toggle").textContent = t(running ? "preview_stop" : "preview_start");
  $("pv-toggle").disabled = !C.rooms.length;
  $("pv-hint").textContent = running && sim ? `${weekday(sim.now, "short", D.time_zone)} ${clock(sim.now)} · ${t("preview_on")}` : t("preview_hint");
  $("status").textContent = !live.connected ? t("st_offline") : !live.enabled ? t("st_off")
    : running || !sim ? "" : t(sim.dark ? "st_dark" : "st_light");
  for (const r of C.rooms) {
    const node = roomNode(r.id);
    if (!node) continue;
    node.classList.toggle("lit", r.lamps.some(l => on.has(l.entity_id)));
    node.querySelector(".forgot").textContent = sim?.forgotten.includes(r.id) ? t("forgotten") : "";
    const here = (sim?.people ?? []).filter(p => p.room === r.id).map(p => [p, C.persons.find(c => c.id === p.id)]).filter(x => x[1]);
    node.querySelector(".people").replaceChildren(...here.map(([p, c]) => el("span", {
      className: "ghost" + (p.sleep ? " sleep" : p.out ? " out" : ""), style: `background:${c.color}`, title: p.out ? `${c.name}: ${t("away")}` : c.name,
      textContent: p.sleep ? "z" : [...c.name.trim()][0].toUpperCase() + (/\d+$/.exec(c.name)?.[0] ?? "") })));
  }
  if (tab === "log") renderLog();
  const entity = $("entity");
  if (entity) entity.textContent = live.helper || t("entity_none");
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
  const content = { room: roomPanel, types: typesPanel, persons: personsPanel, settings: settingsPanel, log: () => [el("ul", { className: "log", id: "log" })] }[tab]();
  $("content").replaceChildren(...content);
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
  const connections = [el("h3", { textContent: t("connections") }), ...(linked.length ? linked : [el("p", { className: "hint", textContent: t("no_connections") })]),
    el("p", {}, el("button", { className: "danger", textContent: t(r.type === "door" ? "del_door" : "del_room"), onclick: () => {
      if (!confirm(t("del_room_q", { room: r.name }))) return;
      C.rooms = C.rooms.filter(x => x !== r);
      C.links = C.links.filter(l => l.a !== r.id && l.b !== r.id);
      C.persons.forEach(p => { if (p.bedroom === r.id) p.bedroom = null; });
      selected = null; changed(); render();
    } }))];
  if (r.type === "door") return [field(t("name"), text(r, "name", refreshTile)), el("p", { className: "hint", textContent: t("door_h") }), ...connections];
  const days = r.days ?? copyDays(typeDays(r.type));
  const list = el("div");
  const search = el("input", { type: "search", placeholder: t("lamp_search"), value: lampQuery, "aria-label": t("lamp_search"), style: "width:100%" });
  search.oninput = () => { lampQuery = search.value; fillLamps(); };
  const fillLamps = () => list.replaceChildren(...lampRows(r, () => { changed(); fillLamps(); refreshTile(); }));
  fillLamps();
  return [
    field(t("name"), text(r, "name", refreshTile)),
    field(t("type"), select(Object.keys(D.types).filter(k => k !== "door").map(k => [k, L.types[k]]), r.type, v => { r.type = v; changed(); refreshTile(); renderPanel(); })),
    el("h3", { textContent: t("room_use") }),
    el("label", { className: "check" }, el("input", { type: "checkbox", checked: !!r.days, onchange: e => { r.days = e.target.checked ? copyDays(typeDays(r.type)) : null; changed(); renderPanel(); } }),
      el("span", {}, t("own_values"), el("span", { className: "hint", textContent: t(r.days ? "own_values_on" : "own_values_off", { type: L.types[r.type] }) }))),
    dayTable(days, roomColumns(), changed, { disabled: !r.days }),
    r.days ? null : el("p", {}, el("button", { textContent: t("edit_type", { type: L.types[r.type] }), onclick: () => { shownType = r.type; tab = "types"; renderPanel(); $("content").scrollTop = 0; } })),
    el("label", { className: "check" }, el("input", { type: "checkbox", checked: r.windowless, onchange: e => { r.windowless = e.target.checked; changed(); } }),
      el("span", {}, t("windowless"), el("span", { className: "hint", textContent: t("windowless_h") }))),
    el("h3", { textContent: t("lamps") }), search, list, el("p", { className: "hint", textContent: t("lamps_h") }),
    ...connections,
  ].filter(Boolean);
}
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
    const notes = [e.entity_id, e.group && t("group"), other && t("used_in", { room: other.name }), lamp && live.missing.includes(e.entity_id) && t("missing")].filter(Boolean);
    const box = el("input", { type: "checkbox", checked: !!lamp, onchange: () => {
      if (lamp) r.lamps = r.lamps.filter(l => l !== lamp);
      else {
        if (other) {
          other.lamps = other.lamps.filter(l => l.entity_id !== e.entity_id);
          roomNode(other.id).querySelector("small").textContent = tileInfo(other);
        }
        r.lamps.push({ entity_id: e.entity_id, chance: 80 });
      }
      update();
    } });
    const row = el("div", { className: "lamp" }, el("label", {}, box, el("span", {}, e.name, el("span", { className: "hint", textContent: notes.join(" · ") }))));
    if (lamp) {
      const out = el("span", { textContent: t("chance", { n: lamp.chance }) });
      row.append(el("label", { className: "chance" }, el("input", { type: "range", min: 5, max: 100, step: 5, value: lamp.chance,
        oninput: ev => { lamp.chance = +ev.target.value; out.textContent = t("chance", { n: lamp.chance }); changed(); } }), out));
    }
    return row;
  });
  if (!hits.length) rows.push(el("p", { className: "hint", textContent: t("no_match") }));
  if (hits.length > 40) rows.push(el("p", { className: "hint", textContent: t("more_lamps", { n: hits.length - 40 }) }));
  return rows;
}

const week = (value, special, ...days) => Array.from({ length: 7 }, (_, d) => days.includes(d) ? special : value);
const dayName = (d, style) => weekday(Date.UTC(2024, 0, 1 + d) / 1000, style, "UTC");   // 0 = Monday
/** Table with one row per weekday and one row to set them all. columns: [label, key, make(value, set)] */
function dayTable(data, columns, onchange, { disabled = false, check = null } = {}) {
  const table = el("table", { className: check ? "days wide" : "days" });
  const fill = () => {
    const focused = table.contains(document.activeElement) && document.activeElement.getAttribute("aria-label");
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
    table.replaceChildren(el("thead", {}, el("tr", {}, el("th"), ...columns.map(([name]) => el("th", { scope: "col", textContent: name })))),
      el("tbody", {}, row({ text: t("all_days"), long: t("all_days") }, same, (key, v) => { data[key] = Array(7).fill(v); setTimeout(fill); }, disabled, true),
        ...Array.from({ length: 7 }, (_, d) => row({ day: d, text: dayName(d, "short"), long: dayName(d, "long") }, key => data[key][d],
          (key, v) => { data[key][d] = v; setTimeout(fill); }, disabled || (check && !check.get(d)), false))));
    if (focused) [...table.querySelectorAll("[aria-label]")].find(n => n.getAttribute("aria-label") === focused)?.focus();
  };
  fill();
  return table;
}
const timeCell = (value, set) => el("input", { type: "time", value: value ?? "", onchange: e => { if (e.target.value) set(e.target.value); else e.target.value = value ?? ""; } });
const numberCell = (min, max) => (value, set) => el("input", { type: "number", min, max, step: "any", inputMode: "decimal", value: value ?? "", placeholder: "…",
  onchange: e => { const v = e.target.valueAsNumber; if (Number.isFinite(v)) set(Math.min(max, Math.max(min, v))); else e.target.value = value ?? ""; } });
const USAGE = [[0, "u0"], [0.5, "u05"], [1, "u1"], [1.5, "u15"], [2, "u2"], [3, "u3"]];
function usageCell(value, set) {
  const near = value == null ? "" : USAGE.reduce((a, b) => Math.abs(b[0] - value) < Math.abs(a[0] - value) ? b : a)[0];
  return select([...(value == null ? [["", "…"]] : []), ...USAGE.map(([v, k]) => [v, t(k)])], near, v => { if (v !== "") set(+v); });
}
const roomColumns = () => [[t("usage"), "usage", usageCell], [t("mean"), "mean", numberCell(0.2, 600)], [t("sd"), "sd", numberCell(0, 300)]];
const copyDays = days => ({ mean: [...days.mean], sd: [...days.sd], usage: [...days.usage] });
const typeDays = type => C.types[type] ?? D.types[type];

function typesPanel() {
  const used = new Set(C.rooms.map(r => r.type)), all = Object.keys(D.types).filter(k => k !== "door");
  if (!shownType) shownType = all.find(k => used.has(k)) ?? all[0];
  const type = shownType, rooms = C.rooms.filter(r => r.type === type), names = list => list.map(r => r.name).join(", ");
  const follow = rooms.filter(r => !r.days), own = rooms.filter(r => r.days);
  const days = copyDays(typeDays(type));
  const reset = el("button", { textContent: t("reset_type"), disabled: !C.types[type], onclick: () => { delete C.types[type]; changed(); renderPanel(); } });
  return [
    el("p", { className: "hint", textContent: t("types_h") }),
    field(t("type"), select([...all.filter(k => used.has(k)), ...all.filter(k => !used.has(k))].map(k => [k, L.types[k]]), type, v => { shownType = v; renderPanel(); })),
    dayTable(days, roomColumns(), () => { C.types[type] = days; reset.disabled = false; changed(); }),
    el("p", { className: "hint", textContent: follow.length ? t("applies_to", { rooms: names(follow) }) : t("applies_none") }),
    own.length ? el("p", { className: "hint", textContent: t("own_values_in", { rooms: names(own) }) }) : null,
    el("p", {}, reset),
  ].filter(Boolean);
}
function personsPanel() {
  const beds = [["", t("auto")], ...C.rooms.filter(r => r.type !== "door").map(r => [r.id, r.name])];
  return [el("p", { className: "hint", textContent: t("persons_h") }), ...C.persons.map(p => el("div", { className: "person" },
    el("div", { className: "head" },
      el("input", { type: "color", value: p.color, "aria-label": t("person"), oninput: e => { p.color = e.target.value; changed(); renderLive(); } }),
      Object.assign(text(p, "name", renderLive), { ariaLabel: t("name") }),
      el("button", { className: "danger", textContent: t("remove"), onclick: () => { C.persons = C.persons.filter(x => x !== p); changed(); renderPanel(); renderNotes(); renderLive(); } })),
    dayTable(p, [[t("wake"), "wake", timeCell], [t("sleep"), "sleep", timeCell]], changed),
    el("h3", { textContent: t("away_title") }),
    el("label", { className: "check" }, el("input", { type: "checkbox", checked: p.out, onchange: e => { p.out = e.target.checked; changed(); renderPanel(); renderNotes(); } }),
      el("span", {}, t("out"), el("span", { className: "hint", textContent: t("out_h") }))),
    ...(p.out ? [dayTable(p, [[t("out_from"), "out_from", timeCell], [t("out_to"), "out_to", timeCell]], changed, { check: {
      get: d => d == null ? p.out_days.length === 7 : p.out_days.includes(d),
      set: (d, on) => { p.out_days = d == null ? (on ? [0, 1, 2, 3, 4, 5, 6] : []) : on ? [...p.out_days, d].sort() : p.out_days.filter(x => x !== d); },
    } })] : []),
    field(t("errand_percent"), number(p, "errand_percent", 0, 100, 1, renderNotes), t("errand_percent_h")),
    el("h3", { textContent: t("more") }),
    el("div", { className: "row" }, field(t("jitter"), number(p, "jitter", 0, 120)),
      field(t("bedroom"), select(beds, p.bedroom ?? "", v => { p.bedroom = v || null; changed(); }))))),
  el("button", { textContent: t("add_person"), disabled: C.persons.length >= 12, onclick: () => {
    const n = C.persons.length;
    C.persons.push({ id: newId(), name: `${t("person")} ${n + 1}`, color: D.colors[n % D.colors.length], 
      wake: week("07:00", "08:30", 5, 6), sleep: week("23:00", "23:45", 4, 5), out: false, out_days: [0, 1, 2, 3, 4], out_from: week("08:00"), out_to: week("17:00"), errand_percent: 0, jitter: 30, bedroom: null });
    changed(); renderPanel(); renderNotes();
  } })];
}

function settingsPanel() {
  const s = C.settings, f = (key, min, max) => field(t(key), number(s, key, min, max), t(key + "_h"));
  return [f("forget_percent", 0, 100), f("forget_minutes", 1, 600), f("night_trip_percent", 0, 100), f("sun_elevation", -18, 20),
    el("div", { className: "field" }, el("span", { textContent: t("entity") }), el("code", { id: "entity", textContent: live.helper || t("entity_none") }), el("em", { textContent: t("entity_h") }))];
}

function renderLog() {
  const list = $("log"), entries = live.sim?.log ?? [];
  if (!list) return;
  const key = `${live.preview ? "p" : "r"}${entries.at(-1)?.n ?? 0}-${entries.at(-1)?.t ?? 0}`;
  if (list.dataset.key === key) return;
  list.dataset.key = key;
  list.replaceChildren(...(entries.length ? [...entries].reverse().map(e => el("li", {}, el("time", { textContent: clock(e.t) }), el("span", { textContent: t("l_" + e.code, e) })))
    : [el("li", { className: "hint", textContent: t("no_log") })]));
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
  const r = { id: newId(), name, type, ...freeSpot(w, h), w, h, days: null, windowless: false, area_id: null, lamps: [], ...extra };
  C.rooms.push(r);
  return r;
}
function setConnecting(on) { connecting = on; connectFrom = selectedLink = null; markSelection(); renderLinks(); renderNotes(); }

$("add-room").onclick = () => {
  setConnecting(false);
  selected = makeRoom(t("new_room"), "other").id; tab = "room"; lampQuery = "";
  changed(); render(); fit();
  $("content").querySelector("input")?.select();
};
$("add-door").onclick = () => {
  setConnecting(false);
  const halls = C.rooms.filter(r => r.type === "hallway"), size = { w: 120, h: 80 };
  const hall = halls.find(r => /eingang|entr|diele|vestib/i.test(r.name)) ?? halls[0];
  const door = makeRoom(L.types.door, "door", { ...size, ...((hall && spotBeside(hall, size.w, size.h)) || freeSpot(size.w, size.h)) });
  if (hall) C.links.push({ a: door.id, b: hall.id });
  selected = door.id; tab = "room";
  changed(); render(); fit();
};
$("import").onclick = () => {
  setConnecting(false);
  const used = new Set(C.rooms.flatMap(r => r.lamps.map(l => l.entity_id))), have = new Set(C.rooms.map(r => r.area_id));
  let n = 0;
  for (const area of D.areas) {
    const inArea = D.entities.filter(e => e.area_id === area.id && e.entity_id.startsWith("light."));
    if (have.has(area.id) || !inArea.length) continue;
    const single = inArea.filter(e => !e.group);
    const lamps = (single.length ? single : inArea).filter(e => !used.has(e.entity_id)).map(e => ({ entity_id: e.entity_id, chance: 80 }));
    makeRoom(area.name, TYPE_HINTS.find(([, re]) => re.test(area.name))?.[0] ?? "other", { area_id: area.id, lamps });
    n++;
  }
  toast(n ? t("imported", { n }) : t("nothing_import"));
  if (n) { changed(); render(); fit(); }
};
$("connect").onclick = () => setConnecting(!connecting);
$("zoom-in").onclick = () => zoom(1.25);
$("zoom-out").onclick = () => zoom(0.8);
$("zoom-fit").onclick = fit;
document.querySelectorAll("nav button").forEach(b => { b.onclick = () => { tab = b.dataset.tab; renderPanel(); $("content").scrollTop = 0; renderLive(); }; });
document.addEventListener("keydown", e => { if (e.key === "Escape" && connecting) setConnecting(false); });
$("enabled").onchange = async e => {
  try { await save(); await api("POST", "switch", { on: e.target.checked }); }
  catch (err) { e.target.checked = live.enabled; toast(t("failed", { e: err.message })); }
};
const preview = async action => {
  const start = $("pv-start").value, day = $("pv-day").value;
  try { await save(); await api("POST", "preview", { action, start: start === "" ? null : +start, day: day === "" ? null : +day, speed: +$("pv-speed").value }); }
  catch (err) { toast(t("failed", { e: err.message })); }
};
$("pv-toggle").onclick = () => preview(live.preview ? "stop" : "start");
$("pv-speed").onchange = () => { if (live.preview) preview("speed"); };
window.addEventListener("beforeunload", e => { if (dirty) { save(); e.preventDefault(); } });

(async function start() {
  try { await load(); fit(); listen(); }
  catch (e) { $("status").textContent = e.message; setTimeout(start, 3000); }
})();
