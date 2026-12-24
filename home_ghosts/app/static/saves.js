"use strict";
/* Setups kept under a name, also as files. Shares the helpers of app.js. */
/** Waits until everything that was entered has arrived. */
async function settled() {
  for (let i = 0; i < 60 && (dirty || saving); i++) { clearTimeout(saveTimer); await save(); if (saving) await new Promise(r => setTimeout(r, 100)); }
  if (dirty || saving) throw new Error(t("st_server"));
}
function saveSettings() {
  const box = el("div", { id: "saves" }), name = el("input", { type: "text", maxLength: 80, placeholder: t("save_name"), "aria-label": t("save_name") });
  const problem = e => toast(t("failed", { e: e.message === "invalid" ? t("save_invalid") : e.message === "full" ? t("save_full") : e.message }));
  let items = [];
  const show = list => {
    items = list;
    box.replaceChildren(...items.map(s => el("div", { className: "saved" }, el("span", {}, el("b", { textContent: s.auto ? t("save_auto") : s.name }), s.current ? el("span", { className: "now", textContent: t("save_current") }) : "",
      el("span", { className: "hint", textContent: `${new Date(s.time).toLocaleString(document.documentElement.lang, { dateStyle: "short", timeStyle: "short", timeZone: D.time_zone })} · ${t("save_content", s)}` })),
      el("div", { className: "chips uses" }, el("button", { textContent: t("save_load"), disabled: s.current, "aria-label": `${t("save_load")}: ${s.name}`, onclick: () => use(s) }),
        el("a", { className: "button", href: `api/saves/${s.id}/file`, download: "", textContent: t("save_export"), "aria-label": `${t("save_export")}: ${s.name}` }),
        el("button", { className: "danger", textContent: t("remove"), "aria-label": `${t("remove")}: ${s.name}`, onclick: async () => { if (confirm(t("save_delete_q", s))) try { show(await api("DELETE", `saves/${s.id}`)); } catch (e) { problem(e); } } })))),
      items.length ? "" : el("p", { className: "hint", textContent: t("save_none") }));
  };
  const known = n => items.find(s => !s.auto && s.name.toLowerCase() === n.toLowerCase());
  const refresh = async () => { try { show(await api("GET", "saves")); } catch (e) { problem(e); } };
  const keep = async () => {
    const wanted = name.value.trim().replace(/\s+/g, " ");
    if (!wanted) { name.focus(); return; }
    if (known(wanted) && !confirm(t("save_replace_q", { name: wanted }))) return;
    try { await settled(); show(await api("POST", "saves", { name: wanted, rev: D.rev })); name.value = ""; toast(t("save_done", { name: wanted })); } catch (e) { problem(e); }
  };
  name.onkeydown = e => { if (e.key === "Enter") keep(); };
  async function use(s) {
    if (!confirm([t("save_load_q", { name: s.auto ? t("save_auto") : s.name }), live.enabled ? t("save_load_on") : "", s.new_zones.length ? t("save_load_zones", { zones: s.new_zones.join(", ") }) : ""].filter(Boolean).join("\n\n"))) return;
    try {
      await settled();
      await api("POST", `saves/${s.id}/load`, { rev: D.rev });
      planHistory.length = 0; $("undo").disabled = true;       // the steps belong to the other plan
      await load(); toast(t("save_loaded", { name: s.auto ? t("save_auto") : s.name }));
    } catch (e) { problem(e); }
  }
  const file = el("input", { type: "file", accept: ".json,application/json", hidden: true, onchange: async () => {
    const chosen = file.files[0];
    if (!chosen) return;
    file.value = "";
    try {
      let data;
      try { data = JSON.parse(await chosen.text()); } catch { throw new Error("invalid"); }
      const config = data?.config ?? data;
      if (!config || !Array.isArray(config.rooms)) throw new Error("invalid");
      await refresh();
      let wanted = String(data.name || chosen.name.replace(/\.json$/i, "")).trim().slice(0, 70) || t("save_import"), base = wanted;
      for (let n = 2; known(wanted); n++) wanted = `${base} (${n})`;       // never replaces another one
      show(await api("POST", "saves", { name: wanted, config }));
      toast(t("save_imported", { name: wanted }));
    } catch (e) { problem(e); }
  } });
  settled().then(refresh, refresh);
  return [el("h3", { textContent: t("saves") }), el("p", { className: "hint", textContent: t("saves_h") }), el("div", { className: "save-new" }, name, el("button", { textContent: t("save_now"), onclick: keep })), box,
    file, el("p", {}, el("button", { textContent: t("save_import"), onclick: () => file.click() }))];
}
