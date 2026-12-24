"use strict";
/* The texts are in lang/<language>.json. To add a language, copy lang/en.json and translate it; the app finds the new file by itself. */
let L = {};                                 // texts of the current language, English where a translation is missing
const texts = {};                           // language -> texts already loaded
async function loadTexts(language) {
  const res = await fetch(`static/lang/${language}.json`);
  if (!res.ok) throw new Error(res.statusText);
  return res.json();
}
async function useLanguage(wanted) {
  const language = D.languages.includes(wanted) ? wanted : "en";
  const [english, own] = await Promise.all(["en", language].map(l => texts[l] ??= loadTexts(l).catch(e => { delete texts[l]; throw e; })));
  L = { ...english, ...own };
  for (const [key, value] of Object.entries(english)) if (typeof value === "object") L[key] = { ...value, ...own[key] };
  document.documentElement.lang = language;
  document.querySelectorAll("[data-t]").forEach(n => { n.textContent = t(n.dataset.t); });
}
/** Every language in its own words, e.g. "Français". */
function languageName(language) {
  let name = language;
  try { name = new Intl.DisplayNames([language], { type: "language" }).of(language); } catch { /* old browser */ }
  return name.charAt(0).toUpperCase() + name.slice(1);
}
function languageSetting() {
  const s = C.settings;
  return field(t("language"), select(["auto", ...D.languages].map(l => [l, l === "auto" ? t("language_auto") : languageName(l)]), s.language, async v => {
    s.language = v;
    changed();
    try { await showLanguage(); render(); } catch (e) { toast(t("failed", { e: e.message })); }
  }), t("language_h"));
}

// Guess the room type from an area name (several languages do no harm).
const TYPE_HINTS = [
  ["bathroom", /\bbad|bath|dusche|shower|salle de bain|salle d.eau|douche|bañ|\bducha|bagno|doccia/i], ["toilet", /\bwc\b|toilet|klo\b|\baseo/i],
  ["kids", /enfant|niñ|\binfantil|bambin|cameretta/i], ["bedroom", /schlafz|bedroom|gästez|guest|chambre|dormitorio|habitaci|\bcamera\b|slaapk|logeerk/i],
  ["dining", /salle à manger|comedor|pranzo|eetk/i], ["living", /wohnz|\bwohn\b|living|lounge|salon|salón|séjour|sala de estar|^sala$|soggiorno|salotto|woonk/i],
  ["kitchen", /küche|\bkoch|kitchen|cuisine|cocina|cucina|(^|[^j])keuken/i], ["dining", /essz|\bess\b|essber|essplatz|dining/i],
  ["office", /arbeitsz|büro|office|study|bureau|despacho|oficina|estudio|\bstudio\b|werkk|kantoor/i],
  ["kids", /kinder|kids|child|nursery/i], ["stairs", /trepp|stair|escalier|escalera|\bscal[ae]\b|\btrap(penhuis)?\b/i],
  ["hallway", /flur|diele|hall|corridor|eingang|entry|entrance|couloir|entrée|palier|pasillo|entrada|recibidor|corridoio|ingresso|disimpegno|\bgang\b|\bhal\b|overloop/i],
  ["laundry", /wasch|laundry|utility|buanderie|lavadero|lavander|wasruimte|washok|bijkeuken/i], ["garage", /garage|carport|garaje|autorimessa/i],
  ["outdoor", /garten|garden|balkon|balcony|terras|patio|outdoor|außen|\bhof\b|jardin|jardín|giardino|\btuin|balcon|balcó|terraz|extérieur|exterior|esterno|\bbuiten/i],
  ["hobby", /hobby|werkstatt|workshop|gym|3d|atelier|\btaller\b|werkplaats|palestra/i],
  ["storage", /abstell|keller|storage|basement|cellar|attic|speicher|dachboden|débarras|cellier|\bcave\b|grenier|trastero|sótano|desván|ripostiglio|cantina|soffitta|berging|zolder|kelder/i],
];
