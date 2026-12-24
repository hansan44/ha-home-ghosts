"use strict";
/* How it looks: colours of the app and the little scenes the ghosts play. Shares the helpers of app.js. */

/* ---------- colours ---------- */
const dot = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
/** Any CSS colour as [r, g, b], or null. */
function rgb(color) {
  if (!color?.trim() || !CSS.supports("color", color.trim())) return null;
  dot.clearRect(0, 0, 1, 1);
  dot.fillStyle = color.trim();
  dot.fillRect(0, 0, 1, 1);
  const [r, g, b, a] = dot.getImageData(0, 0, 1, 1).data;
  return a ? [r, g, b] : null;
}
const luminance = c => c.map(v => v / 255).map(v => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4).reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
const contrast = (a, b) => { const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const mix = (a, b, part) => a.map((v, i) => Math.round(v + (b[i] - v) * part));

/** Colours of the page around us: the theme the user has chosen in Home Assistant. */
function homeAssistantColors() {
  try {
    if (window.parent === window) return null;
    const style = window.parent.getComputedStyle(window.parent.document.documentElement), get = name => rgb(style.getPropertyValue(name));
    const primary = get("--primary-color"), back = get("--card-background-color") ?? get("--primary-background-color");
    return primary && { primary, dark: back ? luminance(back) < 0.2 : null };
  } catch { return null; }                 // opened from somewhere else
}
function applyColors() {
  const root = document.documentElement, source = C.settings.color_source, home = source === "ha" ? homeAssistantColors() : null;
  const color = source === "custom" ? rgb(C.settings.color) : home?.primary;
  if (home?.dark == null) delete root.dataset.scheme; else root.dataset.scheme = home.dark ? "dark" : "light";
  for (const name of ["--accent", "--on-accent", "--door"]) root.style.removeProperty(name);
  if (!color) return;
  // Pale colours on white or dark ones on black get just as much stronger as is needed to see them.
  const card = rgb(getComputedStyle(root).getPropertyValue("--card")), far = luminance(card) > 0.5 ? [0, 0, 0] : [255, 255, 255];
  let shown = color;
  for (let part = 0.05; contrast(shown, card) < 3 && part < 1; part += 0.05) shown = mix(color, far, part);
  const css = c => `rgb(${c.join(" ")})`, white = [255, 255, 255], black = [20, 20, 28];
  root.style.setProperty("--accent", css(shown));
  root.style.setProperty("--door", css(shown));
  root.style.setProperty("--on-accent", css(contrast(shown, white) >= 3 ? white : black));
}
try {
  if (window.parent !== window) new MutationObserver(() => { if (C?.settings.color_source === "ha") applyColors(); })
    .observe(window.parent.document.documentElement, { attributes: true, attributeFilter: ["style", "class"] });
} catch { /* another origin */ }
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { if (C) applyColors(); });

function lookSettings() {
  const s = C.settings, box = el("div");
  const fill = () => box.replaceChildren(...(s.color_source === "custom"
    ? [el("label", { className: "field" }, el("span", { textContent: t("color") }), el("input", { type: "color", value: s.color, oninput: e => { s.color = e.target.value; applyColors(); changed(); } }))]
    : s.color_source === "ha" ? [el("p", { className: "hint", textContent: t(homeAssistantColors() ? "color_ha_h" : "color_ha_none") })] : []));
  fill();
  return [
    el("h3", { textContent: t("look") }),
    field(t("color_source"), select(["own", "custom", "ha"].map(k => [k, t("color_" + k)]), s.color_source, v => { s.color_source = v; applyColors(); changed(); fill(); })), box,
    languageSetting(),
    flag("ghost_animation", renderLive), flag("tile_lamps", renderLive),
  ];
}

/* ---------- ghosts ---------- */
const eyes = (look = 0, y = 16) => `<g class="g-eyes"><ellipse cx="10.4" cy="${y}" rx="2.9" ry="3.3" fill="#fff"/><ellipse cx="17.8" cy="${y}" rx="2.9" ry="3.3" fill="#fff"/><g class="g-look"><circle cx="${10.4 + look}" cy="${y + 0.4}" r="1.6" fill="#23202e"/><circle cx="${17.8 + look}" cy="${y + 0.4}" r="1.6" fill="#23202e"/></g></g>`;
const BODY = `<path class="g-skin" d="M14 5a11 11 0 0 0-11 11v17a3.67 3 0 0 0 7.33 0a3.67 3 0 0 0 7.33 0a3.67 3 0 0 0 7.34 0V16A11 11 0 0 0 14 5z"/>`;
const NAME = `<text class="g-name" x="14" y="30.6"></text>`;
const ghost = (extra = "", look = 1, move = "g-float") => `<g class="${move}">${BODY}${eyes(look)}${NAME}${extra}</g>`;
const hand = (x, y, kind = "") => `<ellipse class="g-hand ${kind}" cx="${x}" cy="${y}" rx="3" ry="2.3"/>`;
const smile = `<path d="M12.2 20.6q1.9 2 3.8 0" fill="none" stroke="#23202e" stroke-width="1.2" stroke-linecap="round"/>`;
const steam = (x, y) => [0, 5, 10].map((d, i) => `<path class="g-steam" style="animation-delay:${-i * 0.7}s" d="M${x + d} ${y}q-2-2 0-4t0-4"/>`).join("");
const drops = (list, kind) => list.map(([x, y], i) => `<path class="${kind}" style="animation-delay:${-i * 0.23}s" d="M${x} ${y}v3"/>`).join("");

/** Every scene is 56 x 40, with the ghost on the left. */
const SCENES = {
  idle: ghost(smile, 0),
  walk: `<g class="g-walk">${ghost(smile, 1, "g-hop")}</g><path class="g-puff" d="M4 38h5M12 38h3"/>`,
  away: `<g opacity=".6">${ghost(smile)}</g><g class="g-wave">${hand(27, 17)}</g><rect x="32" y="25" width="17" height="12" rx="2" fill="#a8703a"/><path d="M37 25v-3h7v3" class="g-line"/><path d="M32 30h17" stroke="#7b4d22" stroke-width="1.5"/>`,
  sleep: `<rect x="1" y="33" width="54" height="4" rx="1.5" fill="#9a6a3c"/><rect x="1" y="17" width="3" height="20" rx="1.5" fill="#9a6a3c"/><rect x="5" y="25" width="17" height="8" rx="3" fill="#d5dbea"/>
    <g class="g-breathe"><circle class="g-skin" cx="16" cy="22" r="9.5"/><path d="M9.5 22q2 2 4 0M16.5 22q2 2 4 0" fill="none" stroke="#23202e" stroke-width="1.4" stroke-linecap="round"/><circle cx="15" cy="26.5" r="1.3" fill="#23202e"/>
    <path d="M21 33v-7q14-9 33 1v6z" fill="#6f86c9"/><path d="M21 26q14-9 33 1l0 3q-19-10-33-1z" fill="#93a8e4"/><text class="g-name on-dark" x="38" y="31.5"></text></g>
    ${[["32", 15, 7], ["38", 10, 9], ["45", 5, 11]].map(([x, y, size], i) => `<text class="g-z" style="animation-delay:${i * 0.8 - 2.4}s;font-size:${size}px" x="${x}" y="${y + 4}">z</text>`).join("")}`,
  cook: `${ghost(smile)}<rect x="31" y="30" width="22" height="8" rx="1.5" fill="#8d93a5"/><circle cx="36" cy="34" r="1.3" fill="#23202e"/><circle cx="41" cy="34" r="1.3" fill="#23202e"/><path class="g-fire" d="M36 30l1.5-2.5L39 30M43 30l1.5-2.5L46 30" />
    <ellipse class="g-flip" cx="42" cy="24" rx="6" ry="1.9" fill="#e8b04a"/><g class="g-pan"><path d="M26 25.5h8" stroke="#5c4433" stroke-width="2.4" stroke-linecap="round"/><path d="M33.5 24.5h17l-1.8 3.5H35.3z" fill="#3c3f4c"/>${hand(26, 25.5)}</g>`,
  coffee: `${ghost(smile)}<g class="g-sip"><path d="M31 21h11v9a3 3 0 0 1-3 3h-5a3 3 0 0 1-3-3z" fill="#e4583e"/><path d="M42 23.5h2.5a2 2 0 0 1 0 5H42" fill="none" stroke="#e4583e" stroke-width="2"/>${hand(29, 27)}</g>${steam(33, 18)}`,
  tv: `${ghost("", 1.2, "g-float")}<rect x="29" y="11" width="26" height="19" rx="2" fill="#4a4f63"/><rect class="g-screen" x="31" y="13" width="22" height="15" rx="1"/><path class="g-actor" d="M36 28v-5a2.5 2.5 0 0 1 5 0v5zM44 28v-3a2 2 0 0 1 4 0v3z" fill="#fff" opacity=".85"/><path d="M36 37l3-7h6l3 7" fill="none" class="g-line"/>`,
  read: `${ghost("", 0.9)}<g class="g-bob"><path d="M27 21l11 2.5v12L27 33zM49 21l-11 2.5v12L49 33z" fill="#d5dbea"/><path d="M29.5 25l6 1.4M29.5 28.5l6 1.4M46.5 25l-6 1.4M46.5 28.5l-6 1.4" stroke="#9aa0b4"/><path class="g-page" d="M38 23.5l10-2.3v12L38 35.5z" fill="#bcc5da"/>${hand(27, 29)}</g>`,
  music: `<g class="g-sway">${BODY}${eyes(0)}${NAME}${smile}<path d="M3.5 16a10.5 10.5 0 0 1 21 0" fill="none" stroke="#e4583e" stroke-width="2.2"/><rect x="1" y="13" width="4.5" height="8" rx="2" fill="#e4583e"/><rect x="22.5" y="13" width="4.5" height="8" rx="2" fill="#e4583e"/></g>
    ${[[32, 24], [40, 16], [47, 27]].map(([x, y], i) => `<path class="g-note" style="animation-delay:${-i * 0.8}s" d="M${x} ${y}v-9l5-1.5v8.5M${x} ${y}a2 1.6 0 1 1-.1-.1M${x + 5} ${y - 2}a2 1.6 0 1 1-.1-.1"/>`).join("")}`,
  dance: `<g class="g-dance">${BODY}${eyes(1)}${NAME}${smile}</g><rect x="33" y="13" width="17" height="24" rx="2" fill="#4a4f63"/><circle cx="41.5" cy="19" r="2.6" fill="#8d93a5"/><circle class="g-bass" cx="41.5" cy="29" r="5.4" fill="#8d93a5"/><circle cx="41.5" cy="29" r="2" fill="#4a4f63"/>
    ${[[29, 13], [51, 10]].map(([x, y], i) => `<path class="g-note" style="animation-delay:${-i * 1.2}s" d="M${x} ${y}v-7l4-1v6.5M${x} ${y}a1.8 1.4 0 1 1-.1-.1M${x + 4} ${y - 1.5}a1.8 1.4 0 1 1-.1-.1"/>`).join("")}`,
  work: `${ghost("", 1.2)}<path d="M32 34l3-14h18l-2 14z" fill="#8d93a5"/><path d="M34 32.5l2.5-11h14.8l-1.7 11z" fill="#1f2a44"/><path class="g-code" d="M38 24h8M37.5 27h5M37 30h9"/><rect x="25" y="34" width="27" height="3" rx="1.5" fill="#6d7284"/>${hand(27, 33, "g-type")}${hand(32, 33.5, "g-type late")}`,
  eat: `<g class="g-float">${BODY}${eyes(1)}${NAME}<ellipse class="g-chew" cx="14" cy="21.8" rx="1.8" ry="1.3" fill="#23202e"/></g><path d="M29 33h26M33 33v5M51 33v5" stroke="#9a6a3c" stroke-width="2.2" stroke-linecap="round"/><ellipse cx="44" cy="31.5" rx="9" ry="1.9" fill="#d5dbea"/><path d="M38 31q2-6 6-5t6 5z" fill="#e8a33d"/><circle cx="41" cy="28" r="1.3" fill="#c43d2b"/><circle cx="46" cy="28.5" r="1.3" fill="#4c9a4a"/><g class="g-fork"><path d="M29 27l8-3M37 24l2.5-2M37 24l3-.5M37 24l2.5 1" class="g-line"/>${hand(28.5, 27)}</g>`,
  shower: `<path d="M40 38V5q0-3-3-3H18v2" fill="none" stroke="#8d93a5" stroke-width="2"/><path d="M12 5h12l-2-2h-8z" fill="#8d93a5"/><g transform="translate(4 5) scale(.88)">${ghost(smile, 0, "g-sway")}</g>${drops([[8, 8], [13, 12], [18, 7], [23, 11], [28, 8]], "g-drop")}<g class="g-foam"><circle cx="9" cy="37" r="2.5"/><circle cx="29" cy="37" r="3"/><circle cx="34" cy="37.5" r="1.8"/><circle cx="15" cy="10.5" r="2.3"/><circle cx="19" cy="9.5" r="2.7"/></g>`,
  teeth: `<g class="g-float">${BODY}${eyes(0)}${NAME}<rect x="10" y="20" width="8" height="2.8" rx="1.4" fill="#fff"/></g><g class="g-brush"><path d="M17 21.5h14" stroke="#2f9bd8" stroke-width="2" stroke-linecap="round"/><path d="M14 20h5" stroke="#fff" stroke-width="2"/>${hand(29, 22)}</g><path d="M36 28h16q0 7-6 7h-4q-6 0-6-7z" fill="#d5dbea"/><path d="M44 35v3M44 28v-6h-4v2" class="g-line"/>${drops([[40, 24.5]], "g-drip")}`,
  toilet: `<path d="M4 26h20v3q0 6-6 6v3H9v-3q-5-1-5-6z" fill="#d5dbea"/><g transform="translate(0 -4)"><g class="g-float">${BODY}${eyes(1)}</g></g><g class="g-bob"><path d="M12 20h22v14H12z" fill="#d5dbea"/><path d="M23 20v14M14 27h7M14 30h7" stroke="#9aa0b4"/><text class="g-name on-light" x="28.5" y="30"></text><path d="M14 23.5h7" stroke="#23202e" stroke-width="2"/>${hand(12, 28)}${hand(34, 28)}</g><circle cx="47" cy="20" r="5" fill="#d5dbea"/><circle cx="47" cy="20" r="1.5" fill="#b98d5c"/><path class="g-paper" d="M42 20v9h4v-6" fill="#d5dbea"/>`,
  play: `<g class="g-hop">${BODY}${eyes(1)}${NAME}${smile}</g><g class="g-ball"><circle cx="40" cy="33" r="5" fill="#e4583e"/><path d="M35 33q5-3.5 10 0M40 28q-2 5 0 10" fill="none" stroke="#fff" stroke-width="1.2"/></g><rect x="50" y="32" width="5" height="5" fill="#2f9bd8"/><rect x="50" y="27" width="5" height="5" fill="#e8b04a"/>`,
  paint: `${ghost("", 1)}<path d="M35 38l5-27M52 38l-5-27M37 30h14" class="g-line"/><rect x="33" y="11" width="21" height="17" fill="#fff" stroke="#9a6a3c" stroke-width="1.5"/><path class="g-stroke" pathLength="1" d="M36 24q4-9 7-3t8-6" fill="none" stroke="#e0719b" stroke-width="2.4" stroke-linecap="round"/><g class="g-dab"><path d="M27 26l8-5" stroke="#5c4433" stroke-width="1.8" stroke-linecap="round"/>${hand(27, 26)}</g>`,
  laundry: `${ghost(smile)}<g class="g-shake"><rect x="31" y="14" width="22" height="23" rx="2" fill="#d5dbea"/><path d="M34 18h7" stroke="#9aa0b4" stroke-width="1.5"/><circle cx="49" cy="18" r="1.3" fill="#4c9a4a"/><circle cx="42" cy="28" r="7" fill="#3f5078"/><g class="g-drum"><path d="M42 28q-5-1-4-4 3-2 4 4z" fill="#e4583e"/><path d="M42 28q5 1 4 4-3 2-4-4z" fill="#e8b04a"/><path d="M42 28q1-5 4-3 1 3-4 3z" fill="#7fc3e8"/></g></g>`,
  carry: `${ghost("", 1)}<rect x="44" y="28" width="11" height="9" fill="#b98d5c"/><g class="g-lift"><rect x="27" y="22" width="14" height="11" fill="#d1a36c"/><path d="M34 22v11" stroke="#b98d5c" stroke-width="2.5"/>${hand(27, 30)}</g>`,
  repair: `${ghost("", 1)}<path d="M41 19l5.2 3v6L41 31l-5.2-3v-6z" fill="#8d93a5"/><circle cx="41" cy="25" r="2.4" fill="#3c3f4c"/><g class="g-wrench"><path d="M41 25L28 32" stroke="#e4583e" stroke-width="3" stroke-linecap="round"/><path d="M38 20.5a5.5 5.5 0 1 0 5.5 7.5" fill="none" stroke="#e4583e" stroke-width="2.5"/>${hand(28, 31)}</g><path class="g-spark" d="M48 17l2-3M50 21l4-1M47 32l3 3"/>`,
  garden: `${ghost(smile)}<path d="M37 38q8-4 17 0z" fill="#8a6236"/><g class="g-grow"><path d="M46 37V25" stroke="#4c9a4a" stroke-width="1.8"/><path d="M46 32q-5 0-5-4 5 0 5 4zM46 34q5 0 5-4-5 0-5 4z" fill="#4c9a4a"/><g fill="#e0719b"><circle cx="46" cy="20.5" r="2.3"/><circle cx="43" cy="23" r="2.3"/><circle cx="49" cy="23" r="2.3"/><circle cx="44.2" cy="26" r="2.3"/><circle cx="47.8" cy="26" r="2.3"/></g><circle cx="46" cy="23.5" r="2" fill="#e8b04a"/></g>
    <g class="g-pour"><path d="M25 17h8v8h-8zM33 20l5-3" fill="#2f9bd8" stroke="#2f9bd8" stroke-width="1.8" stroke-linejoin="round"/>${hand(25, 22)}</g>${drops([[39, 19], [41, 22]], "g-drip")}`,
};
const at = (hour, from, to) => hour >= from && hour < to;
/** What people may do in a room. More than one entry: one of them for each visit. */
const ACTIVITIES = {
  living: h => at(h, 6, 17) ? ["read", "music", "coffee", "tv"] : ["tv", "tv", "read"], kitchen: h => at(h, 11, 14) || at(h, 17, 21) ? ["cook"] : at(h, 6, 11) ? ["coffee", "cook"] : ["coffee"],
  dining: () => ["eat"], bathroom: () => ["shower", "teeth"], toilet: () => ["toilet"], bedroom: () => ["read", "idle"], kids: () => ["play", "paint"], office: () => ["work"],
  hobby: () => ["paint", "music", "repair"], hallway: () => ["walk"], stairs: () => ["walk"], laundry: () => ["laundry"], storage: () => ["carry"], garage: () => ["repair"], outdoor: () => ["garden"], door: () => ["walk"], other: () => ["idle", "read"],
};
const acting = new Map();                  // person -> { place, act }, so nobody changes their mind while they stay
function activity(p, r) {
  if (p.sleep) return "sleep";
  if (p.out) return "away";
  if (p.tv) return "tv";
  const type = hasType(r, p.kind) ? p.kind : r.type, place = `${r.id} ${type}`;
  if (acting.get(p.id)?.place !== place) {
    const all = ACTIVITIES[type]?.(hourOf(live.sim.now)) ?? ["idle"], others = all.filter(a => a !== "tv");
    const choice = others.length && r.lamps.some(l => l.role === "tv") ? others : all;        // else the lamp would show it
    acting.set(p.id, { place, act: choice[Math.floor(Math.random() * choice.length)] });
  }
  // Music makes some of them dance, unless they are busy with something that cannot wait.
  const mind = acting.get(p.id), music = !!live.music.playing[r.id];
  if (music !== !!mind.music) { mind.music = music; mind.dance = music && !["shower", "toilet", "cook", "work"].includes(mind.act) && Math.random() < 0.7; }
  if (mind.dance) return "dance";
  return acting.get(p.id).act;
}
const hourOf = ts => +new Date(ts * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", timeZone: D.time_zone }).slice(0, 2);
const shortName = (c, max) => ([...c.name.trim()][0]?.toUpperCase() ?? "") + (/\d+$/.exec(c.name)?.[0] ?? "").slice(0, max);

/** The people in a room. Existing nodes stay, or their animations would start over with every message. */
const narrow = (r, people) => r.h < 120 || people * 66 > r.w - (r.speaker && r.covers?.length ? 40 : 25);
function drawPeople(box, here, r) {
  box.classList.toggle("tight", narrow(r, here.length) || !!box.crowded);
  const old = new Map([...box.children].map(n => [n.dataset.key, n]));
  const nodes = here.map(([p, c]) => {
    const act = C.settings.ghost_animation ? activity(p, r) : p.sleep ? "plain sleep" : p.out ? "plain out" : "plain", key = `${p.id} ${act}`, left = countdown(p.until - live.sim.now);
    let node = old.get(key);
    if (!node) {
      let figure;
      if (act.startsWith("plain")) figure = el("span", { className: act.replace("plain", "ghost") });
      else {
        figure = svg("svg", { viewBox: "0 0 56 40", class: `scene scene-${act}`, "aria-hidden": "true" });
        figure.innerHTML = SCENES[act];      // constant drawings, nothing from outside
      }
      node = el("span", { className: "who" }, figure, el("span", { className: "left" }));
      node.dataset.key = key;
    }
    const figure = node.firstChild;
    const color = rgb(c.color) ?? [120, 120, 140], ink = [35, 32, 46], css = v => `rgb(${v.join(" ")})`;
    figure.style.setProperty("--c", c.color);
    figure.style.setProperty("--hand", css(mix(color, ink, 0.2)));         // a shade darker, so it shows in front of the body
    figure.style.setProperty("--name", contrast(color, [255, 255, 255]) >= 2.4 ? "#fff" : css(ink));
    if (act.startsWith("plain")) figure.textContent = p.sleep ? "z" : shortName(c);
    else figure.querySelectorAll(".g-name").forEach(n => { n.textContent = shortName(c, 1); });
    node.title = t(p.sleep ? "left_sleep" : p.out ? "left_out" : "left_stay", { person: c.name, time: left });
    node.lastChild.textContent = left;
    return node;
  });
  // Only touch what has changed: a node that is inserted again starts its animations over.
  for (const n of [...box.children]) if (!nodes.includes(n)) n.remove();
  nodes.forEach((n, i) => { if (box.children[i] !== n) box.insertBefore(n, box.children[i] ?? null); });
}

/* ---------- lamps that are on ---------- */
/** "Ceiling light kitchen" in the kitchen is just "Ceiling light", unless next to nothing is left. */
function shortLamp(name, roomName) {
  const at = name.toLowerCase().indexOf(roomName.toLowerCase()), letter = /[\p{L}\p{N}]/u;
  if (at < 0 || !roomName || letter.test(name[at - 1] ?? "") || letter.test(name[at + roomName.length] ?? "")) return name;
  const rest = `${name.slice(0, at)} ${name.slice(at + roomName.length)}`.replace(/\s+/g, " ").replace(/^[\s\-–:,|/()]+|[\s\-–:,|/()]+$/g, "");
  return /\p{L}{3}/u.test(rest) ? rest : name;
}
/** Takes the place of the line with the number of lamps. If space is short, the ghosts get smaller first, then the list. */
function drawLamps(node, r, burning, people) {
  const box = node.querySelector(".burning"), ghosts = node.querySelector(".people"), full = burning.map(l => lampName(l.entity_id));
  const names = full.map(n => shortLamp(n, r.name));
  const key = JSON.stringify([names, r.name, r.w, r.h, people, C.settings.ghost_animation, node.querySelector(".forgot").textContent, r.covers?.length > 0, !!r.speaker]);
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  node.classList.toggle("named", names.length > 0);
  box.title = full.join(", ");
  ghosts.crowded = false;
  ghosts.classList.toggle("tight", narrow(r, people));
  box.textContent = names.join(", ");
  if (!names.length) return;
  const last = node.querySelector(".forgot");
  const fits = () => (last.textContent ? last : box).getBoundingClientRect().bottom <= (people ? ghosts : node).getBoundingClientRect()[people ? "top" : "bottom"] + 1;
  if (fits()) return;
  if (people) {
    ghosts.crowded = true;
    ghosts.classList.add("tight");
  }
  for (let n = names.length - 1; n > 0 && !fits(); n--) box.textContent = `${names.slice(0, n).join(", ")} +${names.length - n}`;
}
