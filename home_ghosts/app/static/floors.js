"use strict";
/* Floors: stairs that connect sketches of several floors, and the automatic arrangement of the rooms. Shares the helpers of app.js. */
const FLOOR_PAD = 20, FLOOR_TITLE = 34, FLOOR_GAP = 80;

/* ---------- stairs ---------- */
/** Stairs lead from floor to floor without a drawn connection; same as stair_links() in model.py. */
function stairLinks() {
  const stairs = C.rooms.filter(r => r.floor != null);
  const climb = group => {
    const floors = [...new Set(group.map(r => r.floor))].sort((a, b) => a - b);
    return floors.slice(1).flatMap((high, i) => group.filter(a => a.floor === floors[i]).flatMap(a => group.filter(b => b.floor === high).map(b => [a, b])));
  };
  const names = [...new Set(stairs.map(r => r.name.toLowerCase()))];
  const same = names.flatMap(name => climb(stairs.filter(r => r.name.toLowerCase() === name)));
  const joined = new Set(same.map(([a, b]) => `${a.floor} ${b.floor}`));
  return [...same, ...climb(stairs).filter(([a, b]) => !joined.has(`${a.floor} ${b.floor}`))].map(([a, b]) => ({ a: a.id, b: b.id }));
}
const byStairs = (a, b) => a.floor != null && b.floor != null && a.floor !== b.floor;
const floorName = n => n === 0 ? t("floor_0") : n === 1 ? t("floor_1") : n === -1 ? t("floor_-1") : t(n > 0 ? "floor_up" : "floor_down", { n: Math.abs(n) });

/** Keeps the floor in line with the types of the room. No line is drawn between two floors. */
function checkStairs(r) {
  r.floor = hasType(r, "stairs") ? r.floor ?? 0 : null;
  C.links = C.links.filter(l => !byStairs(room(l.a), room(l.b)));
}
function addStairs(floor, like) {
  setConnecting(false);
  const floors = C.rooms.filter(r => r.floor != null).map(r => r.floor), size = { w: like?.w ?? 120, h: like?.h ?? 120 };
  const spot = {};
  if (floors.length) {          // a sketch of its own next to the others
    const below = floor < Math.min(...floors);
    spot.x = snap(below ? Math.min(...C.rooms.map(r => r.x)) - size.w - FLOOR_GAP - 40 : Math.max(...C.rooms.map(r => r.x + r.w)) + FLOOR_GAP + 40);
    spot.y = Math.min(...C.rooms.map(r => r.y));
  } else Object.assign(spot, freeSpot(size.w, size.h));
  const r = makeRoom(like?.name ?? L.types.stairs, "stairs", { ...size, ...spot, floor });
  selected = r.id; tab = "room"; lampQuery = "";
  changed(); render(); fit();
}
/** The part of the room panel for stairs. */
function stairsPanel(r) {
  if (r.floor == null) return [];
  const input = el("input", { type: "number", min: -9, max: 99, step: 1, value: r.floor });
  input.onchange = () => {
    if (Number.isFinite(input.valueAsNumber)) { r.floor = Math.round(Math.min(99, Math.max(-9, input.valueAsNumber))); checkStairs(r); changed(); render(); }
    input.value = r.floor;
  };
  const others = stairLinks().filter(l => l.a === r.id || l.b === r.id).map(l => room(l.a === r.id ? l.b : l.a));
  const more = [1, -1].filter(d => !others.some(o => Math.sign(o.floor - r.floor) === d) && r.floor + d >= -9 && r.floor + d <= 99);
  return [field(`${t("floor")}: ${floorName(r.floor)}`, input, t("floor_h")),
    more.length ? el("p", { className: "chips uses" }, ...more.map(d => el("button", { textContent: t("stairs_to", { floor: floorName(r.floor + d) }), onclick: () => addStairs(r.floor + d, r) }))) : null];
}

/* ---------- sketches ---------- */
/** Rooms that are connected by drawn lines and have stairs: one sketch per floor. Only if there are several floors. */
function sketches() {
  if (new Set(C.rooms.filter(r => r.floor != null).map(r => r.floor)).size < 2) return [];
  return groupsOfRooms(C.links).map(ids => ids.map(room)).map(rooms => {
    const floors = [...new Set(rooms.filter(r => r.floor != null).map(r => r.floor))].sort((a, b) => a - b);
    const x = Math.min(...rooms.map(r => r.x)) - FLOOR_PAD, y = Math.min(...rooms.map(r => r.y)) - FLOOR_PAD - FLOOR_TITLE;
    return { rooms, floors, x, y, w: Math.max(...rooms.map(r => r.x + r.w)) + FLOOR_PAD - x, h: Math.max(...rooms.map(r => r.y + r.h)) + FLOOR_PAD - y };
  }).filter(s => s.floors.length);
}
function renderFloors() {
  $("floors").replaceChildren(...sketches().map(s => {
    const node = el("div", { className: "floor", style: `left:${s.x}px;top:${s.y}px;width:${s.w}px;height:${s.h}px` },
      el("b", { className: "floor-title", textContent: s.floors.map(floorName).join(" + "), title: t("floor_drag") }));
    node.dataset.rooms = s.rooms.map(r => r.id).join(" ");
    return node;
  }));
}

/* ---------- arranging ---------- */
const touching = (a, b, border = 40) => {
  const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x), oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
  return (ox === 0 && oy >= border) || (oy === 0 && ox >= border);
};
/** Puts connected rooms next to each other. rooms: [{id, w, h, stretch}], links: [[id, id]]. Returns [{id, x, y, w, h}] and the number of connections with a gap.
    Tries many random orders, then moves single rooms as long as that helps. */
function arrangeSketch(rooms, links, time = 250, random = Math.random) {
  const near = new Map(rooms.map(r => [r.id, []]));
  for (const [a, b] of links) { near.get(a).push(b); near.get(b).push(a); }
  const size = r => ({ id: r.id, w: r.w, h: r.h });
  const gapOf = (a, b) => Math.max(0, a.x - b.x - b.w, b.x - a.x - a.w) + Math.max(0, a.y - b.y - b.h, b.y - a.y - a.h);
  const cutBy = (a, b, o) => {           // does the connection of a and b run through o?
    const p = door(a, b);
    for (let i = 1; i < 8; i++) {
      const x = p.x1 + (p.x2 - p.x1) * i / 8, y = p.y1 + (p.y2 - p.y1) * i / 8;
      if (x > o.x && x < o.x + o.w && y > o.y && y < o.y + o.h) return true;
    }
    return false;
  };
  const linkCost = (a, b, all) => touching(a, b) ? 0 : 1000 + 3 * gapOf(a, b) + 600 * all.filter(o => o !== a && o !== b && cutBy(a, b, o)).length;
  const extent = all => {
    const w = Math.max(...all.map(r => r.x + r.w)) - Math.min(...all.map(r => r.x)), h = Math.max(...all.map(r => r.y + r.h)) - Math.min(...all.map(r => r.y));
    return w + h + Math.abs(w - 1.3 * h) / 3;
  };
  const cost = (all, noise = 0) => {
    const at = new Map(all.map(r => [r.id, r]));
    let sum = extent(all) + random() * noise;
    for (const [a, b] of links) if (at.has(a) && at.has(b)) sum += linkCost(at.get(a), at.get(b), all);
    return sum;
  };
  const best = (r, placed, noise) => {
    let found = null, low = Infinity;
    const tried = new Set();
    for (const id of near.get(r.id)) {
      const n = placed.find(p => p.id === id);
      if (!n) continue;
      const spots = [];
      for (let y = n.y - r.h + 40; y <= n.y + n.h - 40; y += GRID) spots.push([n.x - r.w, y], [n.x + n.w, y]);
      for (let x = n.x - r.w + 40; x <= n.x + n.w - 40; x += GRID) spots.push([x, n.y - r.h], [x, n.y + n.h]);
      for (const [x, y] of spots) {
        if (tried.has(`${x} ${y}`)) continue;
        tried.add(`${x} ${y}`);
        const c = { ...size(r), x, y };
        if (placed.some(p => overlaps(c, p))) continue;
        const value = cost([...placed, c], noise);
        if (value < low) { low = value; found = c; }
      }
    }
    if (found) return found;
    const x = Math.max(...placed.map(p => p.x + p.w)) + GRID;          // no room left around the neighbours
    return { ...size(r), x, y: Math.min(...placed.map(p => p.y)) };
  };
  const build = noise => {
    const todo = new Map(rooms.map(r => [r.id, r])), placed = [];
    while (todo.size) {
      const rank = r => near.get(r.id).filter(n => !todo.has(n)).length * 10 + near.get(r.id).length + random() * 4;
      const next = [...todo.values()].map(r => [rank(r), r]).sort((a, b) => b[0] - a[0])[0][1];
      todo.delete(next.id);
      placed.push(placed.length ? best(next, placed, noise) : { ...size(next), x: 0, y: 0 });
    }
    return placed;
  };
  const improve = placed => {
    let low = cost(placed);
    for (let round = 0; round < 4; round++) {
      const before = low;
      for (const r of rooms) {
        if (placed.length < 2) break;
        const rest = placed.filter(p => p.id !== r.id), next = [...rest, best(r, rest, 0)], value = cost(next);
        if (value < low - 0.01) { low = value; placed = next; }
      }
      if (low >= before) break;
    }
    return [placed, low];
  };
  let result = null, low = Infinity;
  const end = performance.now() + time;
  for (let i = 0; i < 200 && (i < 2 || performance.now() < end); i++) {
    const [placed, value] = improve(build(i ? 250 : 0));
    if (value < low) { low = value; result = placed; }
  }
  const at = new Map(result.map(r => [r.id, r]));
  return { rooms: result, open: links.filter(([a, b]) => !touching(at.get(a), at.get(b))) };
}
/** Hallways and stairs become longer if not all of their neighbours fit around them. */
function arrangeStretched(rooms, links) {
  let sizes = rooms.map(r => ({ ...r })), best = arrangeSketch(sizes, links);
  for (let i = 0; i < 8 && best.open.length; i++) {
    const count = id => best.open.filter(l => l.includes(id)).length;
    const tight = sizes.filter(r => r.stretch && count(r.id)).sort((a, b) => count(b.id) - count(a.id))[0];
    if (!tight) break;
    sizes = sizes.map(r => r !== tight ? r : r.w >= r.h ? { ...r, w: r.w + 3 * GRID } : { ...r, h: r.h + 3 * GRID });
    const next = arrangeSketch(sizes, links, 120);
    if (next.open.length < best.open.length) best = next;
  }
  return best.rooms;
}
/** Of the four mirrored versions, the one that is most like the plan before. */
function likeBefore(placed) {
  const middle = all => { const x = all.map(r => r.x + r.w / 2), y = all.map(r => r.y + r.h / 2), mean = v => v.reduce((a, b) => a + b, 0) / v.length; return [mean(x), mean(y)]; };
  const old = placed.map(p => room(p.id)), [ox, oy] = middle(old);
  const versions = [[1, 1], [-1, 1], [1, -1], [-1, -1]].map(([sx, sy]) => placed.map(p => ({ ...p, x: sx > 0 ? p.x : -p.x - p.w, y: sy > 0 ? p.y : -p.y - p.h })));
  const far = version => { const [mx, my] = middle(version); return version.reduce((sum, p, i) => sum + Math.hypot(p.x + p.w / 2 - mx - old[i].x - old[i].w / 2 + ox, p.y + p.h / 2 - my - old[i].y - old[i].h / 2 + oy), 0); };
  return versions.map(v => [far(v), v]).sort((a, b) => a[0] - b[0])[0][1];
}
function arrange() {
  setConnecting(false);
  const several = sketches().length > 0, low = rooms => Math.min(99.5, ...rooms.filter(r => r.floor != null).map(r => r.floor));
  const groups = groupsOfRooms(C.links).map(ids => ids.map(room));
  const connected = groups.filter(g => g.length > 1 || (several && g[0].floor != null)).sort((a, b) => low(a) - low(b) || b.length - a.length);
  const single = groups.filter(g => !connected.includes(g)).flat();
  let left = 0;
  const put = (placed, top) => {
    const x = Math.min(...placed.map(p => p.x)), y = Math.min(...placed.map(p => p.y));
    for (const p of placed) Object.assign(room(p.id), { x: snap(p.x - x + left), y: snap(p.y - y + top), w: p.w, h: p.h });
    left = snap(Math.max(...placed.map(p => p.x + p.w)) - x + left + FLOOR_GAP);
  };
  for (const g of connected) {
    const ids = new Set(g.map(r => r.id)), links = C.links.filter(l => ids.has(l.a)).map(l => [l.a, l.b]);
    // Whole steps of the grid, so that rooms can touch.
    const rooms = g.map(r => ({ id: r.id, w: Math.max(60, snap(r.w)), h: Math.max(60, snap(r.h)), stretch: usesOf(r).every(u => u.type === "hallway" || u.type === "stairs") }));
    put(likeBefore(arrangeStretched(rooms, links)), 0);
  }
  if (single.length) {
    const columns = Math.ceil(Math.sqrt(single.length)), w = snap(Math.max(...single.map(r => r.w)) + GRID), h = snap(Math.max(...single.map(r => r.h)) + GRID);
    put(single.map((r, i) => ({ id: r.id, w: r.w, h: r.h, x: i % columns * w, y: Math.floor(i / columns) * h })), 0);
  }
  glide(); fit(); changed();
}
/** Rooms move to their new places. */
function glide() {
  $("world").classList.add("gliding");
  setTimeout(() => $("world").classList.remove("gliding"), 600);
  for (const r of C.rooms) { roomNode(r.id).style.cssText = tileStyle(r); drawZones(roomNode(r.id), r); renderTile(r); }
  renderLinks(); renderNotes();
}
$("arrange").onclick = arrange;
$("add-stairs").onclick = () => {
  const floors = C.rooms.filter(r => r.floor != null);
  addStairs(floors.length ? Math.max(...floors.map(r => r.floor)) + 1 : 0, floors.sort((a, b) => b.floor - a.floor)[0]);
};

/* ---------- undo ---------- */
/* Every change of the plan can be undone until the page is reloaded: places, sizes, floors, connections, new and deleted rooms.
   What was changed in the panel of a room, such as its lamps, stays. */
const planHistory = [];
var lastPlan = null;          // the plan after the last change; "var": app.js starts earlier
const planCopy = () => JSON.parse(JSON.stringify({ rooms: C.rooms, links: C.links, beds: C.persons.map(p => [p.id, p.bedroom]) }));
const planKey = p => JSON.stringify([p.rooms.map(r => [r.id, r.x, r.y, r.w, r.h, r.floor ?? null]), p.links.map(l => [l.a, l.b])]);
function recordPlan() {
  const now = planCopy();
  if (lastPlan && planKey(now) !== planKey(lastPlan)) { planHistory.push(lastPlan); if (planHistory.length > 200) planHistory.shift(); }
  lastPlan = now;
  $("undo").disabled = !planHistory.length;
}
function undoPlan() {
  const before = planHistory.pop();
  if (!before) return;
  setConnecting(false);
  const others = new Map(C.rooms.map(r => [r.id, r])), same = before.rooms.length === C.rooms.length && before.rooms.every(r => others.has(r.id));
  const taken = key => new Set(C.rooms.flatMap(r => key === "lamps" ? r.lamps.map(l => l.entity_id) : r[key] ?? []));
  const lamps = taken("lamps"), covers = taken("covers"), speakers = taken("speaker");
  C.rooms = before.rooms.map(old => {
    const r = others.get(old.id);
    if (r) return Object.assign(r, { x: old.x, y: old.y, w: old.w, h: old.h, floor: hasType(r, "stairs") ? old.floor ?? 0 : null });
    // A deleted room comes back, but not with what is used elsewhere by now.
    const zones = (old.zones ?? []).filter(zoneOf);
    return { ...old, zones: zones.length ? zones : C.zones.slice(0, 1).map(z => z.id), lamps: old.lamps.filter(l => !lamps.has(l.entity_id)), covers: (old.covers ?? []).filter(c => !covers.has(c)), speaker: speakers.has(old.speaker) ? null : old.speaker };
  });
  C.links = before.links.filter(l => room(l.a) && room(l.b) && !byStairs(room(l.a), room(l.b)));
  for (const [id, bed] of before.beds) { const p = C.persons.find(x => x.id === id); if (p && !p.bedroom && bed && !others.has(bed) && room(bed)) p.bedroom = bed; }
  for (const p of C.persons) if (p.bedroom && !room(p.bedroom)) p.bedroom = null;
  if (!room(selected)) selected = null;
  lastPlan = planCopy();
  changed();
  if (same) { glide(); if (tab === "room") renderPanel(); } else render();
}
$("undo").onclick = undoPlan;
