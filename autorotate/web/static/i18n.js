"use strict";

// UI strings. English is the fallback for any key a translation lacks. A key with an
// "_one" variant uses it when vars.n === 1. Numbers in vars are formatted for the
// locale. Strings whose key ends in "Html" are inserted as HTML: their vars must be
// numbers or already escaped.
const I18N = {
  en: {
    "lang.label": "Language",
    "job.stop": "Stop",
    "job.stopping": "stopping after this batch…",
    "job.failed": "{name} failed: {err}",
    "job.stopped": "{name} stopped.",
    "job.done": "{name} done.",
    "n.candidates": "{n} candidates",
    "n.candidates_one": "1 candidate",
    "n.errors": "{n} errors",
    "n.errors_one": "1 error",
    "eta.h": "{h} h {m} min left",
    "eta.m": "{m} min left",
    "eta.s": "{s} s left",
    "err.session": "Session expired. Restart autorotate web and open the new link.",

    "tab.overview": "Overview",
    "tab.scope": "Scope",
    "tab.scan": "Scan",
    "tab.review": "Review",
    "tab.apply": "Apply",
    "tab.applied": "Applied",

    "kind.stats": "Count",
    "kind.scan": "Scan",
    "kind.apply": "Apply",
    "kind.undo": "Undo",

    "phase.starting": "starting",
    "phase.done": "done",
    "phase.counting": "counting",
    "phase.downloading model": "downloading model",
    "phase.loading model": "loading model",
    "phase.searching": "searching",
    "phase.scanning": "scanning",
    "phase.applying": "applying",
    "phase.undoing": "undoing",
    "phase.running (CLI)": "running (CLI)",

    "status.upright": "upright",
    "status.candidate": "candidate",
    "status.accepted": "accepted",
    "status.rejected": "rejected",
    "status.applied": "applied",
    "status.undone": "undone",
    "status.skipped_edited": "already edited",
    "status.error": "error",

    "run.done": "done",
    "run.stopped": "stopped",
    "run.failed": "failed",
    "run.running": "running",
    "run.interrupted": "interrupted",

    "angle.90": "90° clockwise",
    "angle.180": "180°",
    "angle.270": "90° counter-clockwise",
    "original": "original",
    "rotated": "rotated",
    "rejected": "rejected",
    "unknown": "unknown",
    "none": "None.",

    "counts.none": "nothing scanned yet",
    "version.unreachable": "· Immich unreachable",
    "ov.runs": "Recent runs",
    "ov.version": "Version",
    "ov.apiKey": "API key",
    "ov.model": "Model",
    "ov.otherMajor": "v{v}: a major version other than 3. Scan, apply and undo are disabled; check /api/spec first.",
    "ov.unreachable": "unreachable: {err}",
    "ov.keyOk": "works",
    "ov.modelPresent": "present",
    "ov.modelMissing": "not downloaded yet (80 MB, happens on the first scan)",
    "ov.perms": "Required permissions: asset.read, asset.view, asset.edit.get, asset.edit.create, asset.edit.delete, and for the album album.create and albumAsset.create.",
    "runs.kind": "Kind",
    "runs.start": "Start",
    "runs.end": "End",
    "runs.status": "Status",
    "runs.processed": "Processed",
    "runs.params": "Parameters",

    "scope.intro": "Count all photos in Immich per year and per camera. Tick rows to fill in the scan.",
    "scope.count": "Count",
    "scope.use": "Use selection for scan",
    "scope.perYear": "Per year",
    "scope.perCamera": "Per camera",
    "scope.gap": "Years are not contiguous: the scan covers the whole range from the first to the last year.",
    "stats.none": "Not counted yet.",
    "stats.meta": "{n} photos, counted {date}",
    "stats.incomplete": " (incomplete, stopped)",
    "col.year": "Year",
    "col.photos": "Photos",
    "col.scanned": "Scanned",
    "col.make": "Make",
    "col.model": "Model",

    "scan.after": "Taken after",
    "scan.before": "Taken before",
    "scan.make": "Make",
    "scan.makeEg": "e.g. samsung",
    "scan.model": "Model",
    "scan.modelEg": "e.g. GT-I9300",
    "scan.unknownMake": "Only photos without a make in EXIF",
    "scan.threshold": "Threshold",
    "scan.rescan": "Scan again",
    "scan.rescanHint": "Scanning again still skips photos that were reviewed, applied or undone.",
    "scan.start": "Start scan",
    "scan.started": "Scan started.",
    "scan.soFarHtml": "Candidates so far: <b>{n}</b>. You can already <a href=\"#review\">review</a> while the scan runs.",
    "scan.lastErrors": "Latest errors ({n} in total):",
    "scan.failed": "Scan failed: {err}",
    "scan.doneTitle": "Scan done.",
    "scan.stoppedTitle": "Scan stopped.",
    "scan.summary": "{found} found, {scanned} scanned, {skipped} skipped (already edited), {errors} errors.",
    "scan.reviewLink": "Review {n} new candidates →",
    "scan.reviewLink_one": "Review 1 new candidate →",

    "review.filter": "Filter",
    "filter.all": "All candidates",
    "review.size": "Size",
    "size.s": "Small",
    "size.m": "Medium",
    "size.l": "Large",
    "review.help": "Original on the left, rotated on the right. Every choice is saved straight away and the photo leaves the list. Accepted photos wait on the Apply tab; nothing reaches Immich before that. Enter or ✓ accepts; X, Space or ✗ rejects. 1 / 2 / 3 set 90° / 180° / 270° clockwise before you accept. Backspace (or Ctrl/⌘-Z) undoes the last choice. Arrow keys move the selection; Z or a double-click opens the photo large. More photos load as you scroll.",
    "review.meta": "{n} to review",
    "review.none": "Nothing to review.",
    "review.adjusted": " (changed)",
    "zoom.hint": "← → browse without deciding · Backspace undoes · Esc closes",
    "review.undo": "↶ Undo",
    "review.undoN": "↶ Undo ({n})",
    "review.undone": "Back in review.",
    "review.nothingToUndo": "Nothing to undo.",
    "review.allDone": "All reviewed. Accepted photos wait on the Apply tab.",
    "review.toCantFix": "Accepted, but Immich won't edit this one: it went to Can't fix.",
    "zoom.close": "Close",
    "zoom.reject": "✗ Reject",
    "zoom.accept": "✓ Accept",
    "zoom.rotatedAs": "rotated: {angle}",

    "apply.waitingHtml": "<b>{n}</b> accepted photos are waiting. The tiles below show what will happen.",
    "apply.waitingHtml_one": "<b>1</b> accepted photo is waiting. The tile below shows what will happen.",
    "apply.max": "At most",
    "apply.album": "Add to album '{name}'",
    "apply.rotateN": "Rotate {n} photos",
    "apply.rotateN_one": "Rotate 1 photo",
    "apply.sure": "Are you sure? {n} photos will be rotated in Immich.",
    "apply.sure_one": "Are you sure? 1 photo will be rotated in Immich.",
    "apply.yes": "Yes, rotate {n} photos",
    "apply.yes_one": "Yes, rotate 1 photo",
    "apply.cancel": "Cancel",
    "apply.started": "Apply started.",
    "apply.failed": "Failed: {err}",
    "apply.resultHtml": "<b>{applied} rotated</b>, {skipped} skipped (already had edits), {errors} errors.",
    "apply.check": "Check them in Immich and in the app on your phone.",
    "applied.lag": "Immich makes the rotated previews afterwards in a background job, one photo at a time. Until it gets to a photo, Immich still shows it crooked, while its editor already shows it straight. Reload the photo in Immich a little later.",

    "applied.introHtml": "<b>{n}</b> photos rotated by this tool.",
    "applied.introHtml_one": "<b>1</b> photo rotated by this tool.",
    "applied.typeToUndo": "Type the number to undo everything",
    "applied.undoAll": "Undo everything",
    "applied.undo": "Undo",
    "applied.none": "Nothing applied yet.",
    "applied.skippedTitle": "Skipped: already edited in Immich",
    "applied.skippedHint": "These photos already had edits. Rotate them by hand in the Immich editor.",
    "undo.started": "Undo started.",
    "undo.allStarted": "Undoing everything.",

    "tab.cantfix": "Can't fix",
    "status.cant_fix": "can't fix",
    "blocker.live": "Live photo",
    "blocker.panorama": "Panorama",
    "blocker.format": "GIF/SVG",
    "review.blocked": "{reason}: Immich won't rotate this. Accepting it puts it in Can't fix.",
    "apply.cantFixHtml": "<b>{n}</b> photos can't be edited by Immich and moved to <a href=\"#cantfix\">Can't fix</a>.",
    "apply.cantFixHtml_one": "<b>1</b> photo can't be edited by Immich and moved to <a href=\"#cantfix\">Can't fix</a>.",
    "cantfix.introHtml": "<b>{n}</b> photos need a rotation that Immich refuses to apply. The right-hand image shows the angle you chose.",
    "cantfix.introHtml_one": "<b>1</b> photo needs a rotation that Immich refuses to apply. The right-hand image shows the angle you chose.",
    "cantfix.hint.live": "Live photos (including Pixel motion photos): Immich won't edit a photo with a motion video attached. You can unlink the video in Immich, which turns it into a separate, still-sideways clip, then press Try again here and run Apply.",
    "cantfix.hint.other": "Panoramas, GIFs and SVGs can't be edited in Immich at all. Fix the file elsewhere and re-upload it, or leave it.",
    "cantfix.retry": "Try again",
    "cantfix.retryTitle": "Back to the Apply queue. If Immich still refuses, it returns here.",
    "cantfix.reject": "Not crooked",
    "cantfix.none": "Nothing here.",
    "cantfix.retried": "Back in the Apply queue.",
    "cantfix.rejected": "Marked as rejected.",
  },

  nl: {
    "lang.label": "Taal",
    "job.stop": "Stoppen",
    "job.stopping": "stopt na deze batch…",
    "job.failed": "{name} mislukt: {err}",
    "job.stopped": "{name} gestopt.",
    "job.done": "{name} klaar.",
    "n.candidates": "{n} kandidaten",
    "n.candidates_one": "1 kandidaat",
    "n.errors": "{n} fouten",
    "n.errors_one": "1 fout",
    "eta.h": "nog {h} u {m} min",
    "eta.m": "nog {m} min",
    "eta.s": "nog {s} s",
    "err.session": "Sessie verlopen. Start autorotate web opnieuw en open de nieuwe link.",

    "tab.overview": "Overzicht",
    "tab.apply": "Toepassen",
    "tab.applied": "Toegepast",

    "kind.stats": "Tellen",
    "kind.apply": "Toepassen",
    "kind.undo": "Terugdraaien",

    "phase.starting": "starten",
    "phase.done": "klaar",
    "phase.counting": "tellen",
    "phase.downloading model": "model downloaden",
    "phase.loading model": "model laden",
    "phase.searching": "zoeken",
    "phase.scanning": "scannen",
    "phase.applying": "toepassen",
    "phase.undoing": "terugdraaien",
    "phase.running (CLI)": "loopt (CLI)",

    "status.upright": "goed",
    "status.candidate": "kandidaat",
    "status.accepted": "geaccepteerd",
    "status.rejected": "afgewezen",
    "status.applied": "toegepast",
    "status.undone": "teruggedraaid",
    "status.skipped_edited": "al bewerkt",
    "status.error": "fout",

    "run.done": "klaar",
    "run.stopped": "gestopt",
    "run.failed": "mislukt",
    "run.running": "loopt",
    "run.interrupted": "onderbroken",

    "angle.90": "90° rechtsom",
    "angle.270": "90° linksom",
    "original": "origineel",
    "rotated": "gedraaid",
    "rejected": "afgewezen",
    "unknown": "onbekend",
    "none": "Geen.",

    "counts.none": "nog niets gescand",
    "version.unreachable": "· Immich onbereikbaar",
    "ov.runs": "Laatste runs",
    "ov.version": "Versie",
    "ov.apiKey": "API-key",
    "ov.otherMajor": "v{v}: andere major dan 3. Scan, toepassen en terugdraaien staan uit; controleer eerst /api/spec.",
    "ov.unreachable": "onbereikbaar: {err}",
    "ov.keyOk": "werkt",
    "ov.modelPresent": "aanwezig",
    "ov.modelMissing": "nog niet gedownload (80 MB, gebeurt bij de eerste scan)",
    "ov.perms": "Benodigde permissies: asset.read, asset.view, asset.edit.get, asset.edit.create, asset.edit.delete, en voor het album album.create en albumAsset.create.",
    "runs.kind": "Soort",
    "runs.end": "Einde",
    "runs.processed": "Verwerkt",

    "scope.intro": "Tel alle foto's in Immich per jaar en per camera. Vink rijen aan om de scan te vullen.",
    "scope.count": "Tellen",
    "scope.use": "Gebruik selectie voor scan",
    "scope.perYear": "Per jaar",
    "scope.gap": "Niet-aaneengesloten jaren: de scan neemt de hele reeks van eerste tot laatste jaar.",
    "stats.none": "Nog niet geteld.",
    "stats.meta": "{n} foto's, geteld {date}",
    "stats.incomplete": " (onvolledig, gestopt)",
    "col.year": "Jaar",
    "col.photos": "Foto's",
    "col.scanned": "Gescand",
    "col.make": "Merk",

    "scan.after": "Genomen na",
    "scan.before": "Genomen voor",
    "scan.make": "Merk",
    "scan.makeEg": "bijv. samsung",
    "scan.modelEg": "bijv. GT-I9300",
    "scan.unknownMake": "Alleen zonder merk in EXIF",
    "scan.threshold": "Drempel",
    "scan.rescan": "Opnieuw scannen",
    "scan.rescanHint": "Opnieuw scannen slaat foto's over die al beoordeeld, toegepast of teruggedraaid zijn.",
    "scan.start": "Scan starten",
    "scan.started": "Scan gestart.",
    "scan.soFarHtml": "Kandidaten tot nu toe: <b>{n}</b>. Je kunt al <a href=\"#review\">beoordelen</a> terwijl de scan loopt.",
    "scan.lastErrors": "Laatste fouten ({n} totaal):",
    "scan.failed": "Scan mislukt: {err}",
    "scan.doneTitle": "Scan klaar.",
    "scan.stoppedTitle": "Scan gestopt.",
    "scan.summary": "{found} gevonden, {scanned} gescand, {skipped} overgeslagen (al bewerkt), {errors} fouten.",
    "scan.reviewLink": "{n} nieuwe kandidaten beoordelen →",
    "scan.reviewLink_one": "1 nieuwe kandidaat beoordelen →",

    "filter.all": "Alle kandidaten",
    "review.size": "Grootte",
    "size.s": "Klein",
    "size.m": "Middel",
    "size.l": "Groot",
    "review.help": "Links het origineel, rechts na draaien. Elke keuze wordt meteen opgeslagen en de foto verdwijnt uit de lijst. Goedgekeurde foto's wachten op het tabblad Toepassen; Immich verandert pas daar. Enter of ✓ = goed; X, spatie of ✗ = afwijzen. 1 / 2 / 3 = 90° / 180° / 270° rechtsom, vóór het goedkeuren. Backspace (of Ctrl/⌘-Z) maakt de laatste keuze ongedaan. Pijltjes = selectie; Z of dubbelklik = groot bekijken. Bij scrollen laden er meer foto's.",
    "review.meta": "{n} te beoordelen",
    "review.none": "Niets te beoordelen.",
    "review.adjusted": " (aangepast)",
    "zoom.hint": "← → bladeren zonder te kiezen · Backspace = ongedaan maken · Esc sluiten",
    "review.undo": "↶ Ongedaan maken",
    "review.undoN": "↶ Ongedaan maken ({n})",
    "review.undone": "Terug in de lijst.",
    "review.nothingToUndo": "Niets om ongedaan te maken.",
    "review.allDone": "Alles beoordeeld. Goedgekeurde foto's wachten op het tabblad Toepassen.",
    "review.toCantFix": "Goedgekeurd, maar Immich bewerkt deze niet: hij staat nu bij Kan niet.",
    "zoom.close": "Sluiten",
    "zoom.reject": "✗ Afwijzen",
    "zoom.accept": "✓ Goed",
    "zoom.rotatedAs": "gedraaid: {angle}",

    "apply.waitingHtml": "<b>{n}</b> geaccepteerde foto's wachten. Hieronder staat wat er gaat gebeuren.",
    "apply.waitingHtml_one": "<b>1</b> geaccepteerde foto wacht. Hieronder staat wat er gaat gebeuren.",
    "apply.max": "Maximaal",
    "apply.album": "Toevoegen aan album '{name}'",
    "apply.rotateN": "Draai {n} foto's",
    "apply.rotateN_one": "Draai 1 foto",
    "apply.sure": "Weet je het zeker? {n} foto's worden in Immich gedraaid.",
    "apply.sure_one": "Weet je het zeker? 1 foto wordt in Immich gedraaid.",
    "apply.yes": "Ja, draai {n} foto's",
    "apply.yes_one": "Ja, draai 1 foto",
    "apply.cancel": "Annuleren",
    "apply.started": "Toepassen gestart.",
    "apply.failed": "Mislukt: {err}",
    "apply.resultHtml": "<b>{applied} gedraaid</b>, {skipped} overgeslagen (had al edits), {errors} fouten.",
    "apply.check": "Controleer ze in Immich én in de app op je telefoon.",
    "applied.lag": "Immich maakt de gedraaide voorbeelden daarna in een achtergrondtaak, één foto tegelijk. Tot die bij een foto is, toont Immich hem nog scheef, terwijl de editor hem al recht laat zien. Laad de foto in Immich iets later opnieuw.",

    "applied.introHtml": "<b>{n}</b> foto's gedraaid door deze tool.",
    "applied.introHtml_one": "<b>1</b> foto gedraaid door deze tool.",
    "applied.typeToUndo": "Typ het aantal om alles terug te draaien",
    "applied.undoAll": "Alles terugdraaien",
    "applied.undo": "Terugdraaien",
    "applied.none": "Nog niets toegepast.",
    "applied.skippedTitle": "Overgeslagen: al bewerkt in Immich",
    "applied.skippedHint": "Deze foto's hadden al edits. Draai ze met de hand in de Immich-editor.",
    "undo.started": "Terugdraaien gestart.",
    "undo.allStarted": "Alles terugdraaien gestart.",

    "tab.cantfix": "Kan niet",
    "status.cant_fix": "kan niet",
    "blocker.live": "Livefoto",
    "blocker.panorama": "Panorama",
    "blocker.format": "GIF/SVG",
    "review.blocked": "{reason}: Immich draait deze niet. Goedkeuren zet hem bij Kan niet.",
    "apply.cantFixHtml": "<b>{n}</b> foto's kan Immich niet bewerken; ze staan nu bij <a href=\"#cantfix\">Kan niet</a>.",
    "apply.cantFixHtml_one": "<b>1</b> foto kan Immich niet bewerken; hij staat nu bij <a href=\"#cantfix\">Kan niet</a>.",
    "cantfix.introHtml": "<b>{n}</b> foto's moeten gedraaid worden, maar Immich weigert dat. Rechts zie je de hoek die je koos.",
    "cantfix.introHtml_one": "<b>1</b> foto moet gedraaid worden, maar Immich weigert dat. Rechts zie je de hoek die je koos.",
    "cantfix.hint.live": "Livefoto's (ook Pixel-bewegingsfoto's): Immich bewerkt geen foto met een gekoppelde video. Je kunt de video in Immich ontkoppelen; die wordt dan een losse clip die nog steeds scheef staat. Druk daarna hier op Opnieuw proberen en start Toepassen.",
    "cantfix.hint.other": "Panorama's, GIF's en SVG's kan Immich helemaal niet bewerken. Pas het bestand ergens anders aan en upload het opnieuw, of laat het zo.",
    "cantfix.retry": "Opnieuw proberen",
    "cantfix.retryTitle": "Terug in de wachtrij van Toepassen. Weigert Immich nog steeds, dan komt hij hier terug.",
    "cantfix.reject": "Staat goed",
    "cantfix.none": "Niets hier.",
    "cantfix.retried": "Terug in de wachtrij van Toepassen.",
    "cantfix.rejected": "Gemarkeerd als afgewezen.",
  },
};

const LANG_NAMES = { en: "English", nl: "Nederlands" };

const LANG = (() => {
  let saved = null;
  try { saved = localStorage.getItem("lang"); } catch { /* storage blocked */ }
  if (saved && I18N[saved]) return saved;
  for (const l of navigator.languages || [navigator.language || "en"]) {
    const k = String(l).slice(0, 2).toLowerCase();
    if (I18N[k]) return k;
  }
  return "en";
})();

// Dutch formats numbers and dates the Dutch way; English follows the browser's own
// English variant (en-GB vs en-US), or plain "en" when the browser isn't English.
const LOCALE = LANG === "nl" ? "nl-NL" : /^en\b/i.test(navigator.language || "") ? navigator.language : "en";

function t(key, vars = {}) {
  const tr = I18N[LANG], en = I18N.en;
  const one = vars.n === 1 ? tr[`${key}_one`] ?? en[`${key}_one`] : undefined;
  const s = one ?? tr[key] ?? en[key] ?? key;
  return s.replace(/\{(\w+)\}/g, (m, k) => {
    if (!(k in vars)) return m;
    const v = vars[k];
    return typeof v === "number" ? v.toLocaleString(LOCALE) : String(v ?? "");
  });
}

// Fill the static page: data-i18n sets text, data-i18n-placeholder / -alt set attributes.
function applyI18n() {
  document.documentElement.lang = LANG;
  document.querySelectorAll("[data-i18n]").forEach((el) => (el.textContent = t(el.dataset.i18n)));
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => (el.placeholder = t(el.dataset.i18nPlaceholder)));
  document.querySelectorAll("[data-i18n-alt]").forEach((el) => (el.alt = t(el.dataset.i18nAlt)));
  // the "rejected" label on review tiles is a CSS ::after
  document.documentElement.style.setProperty("--rejected-label", JSON.stringify(t("rejected")));
  const sel = document.getElementById("lang");
  if (sel) {
    sel.innerHTML = Object.entries(LANG_NAMES).map(([k, name]) => `<option value="${k}">${name}</option>`).join("");
    sel.value = LANG;
    sel.setAttribute("aria-label", t("lang.label"));
    sel.addEventListener("change", () => {
      try { localStorage.setItem("lang", sel.value); } catch { /* storage blocked */ }
      location.reload(); // review drafts live in localStorage, so nothing is lost
    });
  }
}
