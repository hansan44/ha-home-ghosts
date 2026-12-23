"use strict";
/* The media browser for choosing music, like the one of Home Assistant. Shares the helpers of app.js. */
const MEDIA_ICONS = {
  folder: `<path d="M3 6.5a1.5 1.5 0 0 1 1.5-1.5h4.6l2 2.5h8.4A1.5 1.5 0 0 1 21 9v9a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18z"/>`,
  artist: `<circle cx="12" cy="8" r="4"/><path d="M4 20.5c0-4 3.6-6 8-6s8 2 8 6z"/>`,
  album: `<path fill-rule="evenodd" d="M12 2.5a9.5 9.5 0 1 0 0 19 9.5 9.5 0 0 0 0-19zm0 6.3a3.2 3.2 0 1 1 0 6.4 3.2 3.2 0 0 1 0-6.4z"/><circle cx="12" cy="12" r="1.1"/>`,
  playlist: `<path d="M3 5h12v2H3zM3 9.5h12v2H3zM3 14h7v2H3zM17 8h4v2h-2.5v7.5a2.75 2.75 0 1 1-1.5-2.45z"/>`,
  track: `<path d="M9 4l11-2v13.5a3 3 0 1 1-2-2.83V6.6l-7 1.3v9.6a3 3 0 1 1-2-2.83z"/>`,
  radio: `<path d="M17.8 2l.7 1.9L10.3 7H20a1.5 1.5 0 0 1 1.5 1.5v11A1.5 1.5 0 0 1 20 21H4a1.5 1.5 0 0 1-1.5-1.5v-11A1.5 1.5 0 0 1 4 7h.9zM7.5 11.5a3.2 3.2 0 1 0 0 6.4 3.2 3.2 0 0 0 0-6.4zM13 11.5v2h6v-2zm0 4v2h6v-2z" fill-rule="evenodd"/>`,
  podcast: `<path d="M12 2a3.2 3.2 0 0 1 3.2 3.2v5.6a3.2 3.2 0 0 1-6.4 0V5.2A3.2 3.2 0 0 1 12 2zM5.5 10.5h2a4.5 4.5 0 0 0 9 0h2a6.5 6.5 0 0 1-5.5 6.4V20h3v2H8v-2h3v-3.1a6.5 6.5 0 0 1-5.5-6.4z"/>`,
  app: `<path d="M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z"/>`,
};
const mediaIcon = i => {
  const known = { artist: "artist", composer: "artist", contributing_artist: "artist", album: "album", playlist: "playlist", track: "track", music: "radio", channel: "radio", source: "radio", podcast: "podcast", episode: "podcast", genre: "playlist", app: "app" };
  const icon = svg("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" });
  icon.innerHTML = MEDIA_ICONS[known[i.kind === "directory" ? i.inside : i.kind] ?? (i.open ? "folder" : "track")];
  return icon;
};
/** The picture of something, or an icon if there is none or it cannot be loaded. */
function mediaPicture(i) {
  const box = el("span", { className: "picture" }, mediaIcon(i));
  if (i.image) {
    const img = el("img", { alt: "", loading: "lazy", decoding: "async", referrerPolicy: "no-referrer" });
    img.onload = () => box.classList.add("loaded");
    img.onerror = () => img.remove();
    img.src = i.image;
    box.append(img);
  }
  return box;
}

/** Look through what the speaker of a room offers. */
function browseMusic(r, done) {
  const box = $("music-dialog"), PAGE = 120;
  let path = [{ type: "", id: "", name: speakerName(r.speaker) }], here = null, state = "load", shown = PAGE, searchable = false;
  const has = s => r.music.some(x => sameSource(x, s));
  const flip = s => {
    if (has(s)) r.music = r.music.filter(x => !sameSource(x, s));
    else if (r.music.length < 50) r.music.push({ name: s.name, type: s.type, id: s.id });
    changed(); renderLive(); mark();
  };
  /** Only the marks change, so that the list does not jump. */
  const mark = () => {
    ready.textContent = r.music.length ? `${t("done")} (${r.music.length})` : t("done");
    box.querySelectorAll("[data-pick]").forEach(b => {
      const on = has(b.item);
      b.setAttribute("aria-pressed", on);
      b.textContent = b.dataset.pick === "big" ? t(on ? "music_chosen" : "music_choose_this") : on ? "✓" : "+";
      b.closest(".media, .hero").classList.toggle("chosen", on);
    });
  };
  const picker = (i, big) => {
    const b = el("button", { className: "pick", onclick: () => flip(i) });
    b.item = i; b.dataset.pick = big ? "big" : "small";
    if (!big) b.setAttribute("aria-label", t("music_pick", { name: i.name }));
    return b;
  };
  const enter = i => { path.push(i); load(); };
  const media = i => el("div", { className: "media" },
    el("button", { className: "enter", title: i.name, onclick: () => i.open ? enter(i) : flip(i) }, mediaPicture(i), el("span", { className: "name", textContent: i.name })),
    i.play ? picker(i) : "");
  const fill = () => {
    crumbs.replaceChildren(...path.flatMap((p, i) => [i ? el("span", { textContent: "›", "aria-hidden": "true" }) : "", i < path.length - 1
      ? el("button", { textContent: p.name, onclick: () => { path = path.slice(0, i + 1); load(); } }) : el("b", { textContent: p.name })]).filter(Boolean));
    if (state !== "ready") { list.replaceChildren(el("p", { className: "hint", textContent: state === "load" ? t(here?.search ? "music_searching" : "music_loading") : state })); mark(); return; }
    const words = here.search ? "" : search.value.trim().toLowerCase(), hits = here.items.filter(i => i.name.toLowerCase().includes(words)), page = hits.slice(0, shown);
    // Search results are sorted by kind, as they come: artists, albums, tracks ...
    const kinds = here.search ? [...new Set(page.map(i => i.kind))] : [null];
    list.replaceChildren(
      here.play && !words ? el("div", { className: "hero" }, mediaPicture(here), el("div", {}, el("b", { textContent: here.name }), picker(here, true))) : "",
      ...kinds.flatMap(kind => {
        const some = page.filter(i => kind === null || i.kind === kind), rows = some.length && some.every(i => ["track", "episode", "source"].includes(i.kind));
        return [kind !== null ? el("h3", { textContent: L.media[kind] ?? kind }) : "", el("div", { className: rows ? "media-rows" : "media-grid" }, ...some.map(media))];
      }),
      !hits.length && !manual.open ? el("p", { className: "hint", textContent: t(here.search ? "music_found_none" : words ? "no_match" : "music_empty") }) : "",
      hits.length > shown ? el("p", {}, el("button", { textContent: t("music_more", { n: hits.length - shown }), onclick: () => { shown += 2 * PAGE; fill(); } })) : "");
    mark();
  };
  const load = async () => {
    const at = here = path.at(-1);
    shown = PAGE; list.scrollTop = 0;
    if (!at.search) search.value = "";
    if (!at.items) {                     // going back needs no second look
      state = "load"; fill();
      try {
        const found = await api("GET", at.search ? "music/search?" + new URLSearchParams({ entity: r.speaker, query: at.search }) : "music/browse?" + new URLSearchParams({ entity: r.speaker, type: at.type, id: at.id }));
        at.items = found.items;
        if (path.length === 1) { searchable = found.search; everywhere.hidden = !searchable; search.placeholder = t(searchable ? "music_search" : "music_filter"); }
        if (found.manual) manual.open = true;
      } catch (e) { if (path.at(-1) === at) { state = t("failed", { e: e.message }); fill(); } return; }
      if (path.at(-1) !== at) return;
    }
    state = "ready"; fill();
  };
  const find = () => {
    const query = search.value.trim();
    if (!searchable || !query) return;
    path = [path[0], { name: `„${query}“`, search: query }];
    load();
  };
  const crumbs = el("div", { className: "crumbs" }), list = el("div", { className: "music-list" }), ready = el("button", { className: "primary", onclick: () => box.close() });
  const everywhere = el("button", { textContent: t("music_everywhere"), hidden: true, onclick: find });
  const search = el("input", { type: "search", placeholder: t("music_filter"), "aria-label": t("music_filter"), oninput: () => { if (!here.search) { shown = PAGE; fill(); } }, onkeydown: e => { if (e.key === "Enter") { e.preventDefault(); find(); } } });
  const inputs = { name: el("input", { type: "text", maxLength: 120 }), type: el("input", { type: "text", maxLength: 200, value: "music" }), id: el("input", { type: "text", maxLength: 2000 }) };
  const manual = el("details", { className: "copy" }, el("summary", { textContent: t("music_manual") }), el("p", { className: "hint", textContent: t("music_manual_h") }), field(t("name"), inputs.name), field(t("music_type"), inputs.type), field(t("music_id"), inputs.id),
    el("button", { textContent: t("music_add_this"), onclick: () => {
      const s = { name: inputs.name.value.trim() || inputs.id.value.trim(), type: inputs.type.value.trim(), id: inputs.id.value.trim() };
      if (!s.type || !s.id) { toast(t("music_incomplete")); return; }
      if (!has(s)) flip(s);
      inputs.name.value = inputs.id.value = ""; toast(t("music_added", { source: s.name }));
    } }));
  box.replaceChildren(el("div", { className: "learn-head" }, el("h2", { textContent: t("music_add") }), ready), crumbs, el("div", { className: "music-bar" }, search, everywhere), list, manual);
  box.onclose = done;
  box.showModal();
  load();
}
