"use strict";
/* global t, applyI18n, LOCALE */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const fmtN = (n) => (n ?? 0).toLocaleString(LOCALE);
const fmtDate = (s) => (s ? new Date(s).toLocaleString(LOCALE, { dateStyle: "short", timeStyle: "short" }) : "");
// a value the dictionary doesn't know (a new server phase, say) shows as-is
const tv = (group, v) => { const k = `${group}.${v}`, s = t(k); return s === k ? String(v ?? "") : s; };
const angleName = (a) => tv("angle", a);
const statusName = (s) => tv("status", s);
const kindName = (k) => tv("kind", k);
const runStatus = (s) => tv("run", s);
const phaseName = (p) => tv("phase", p);
const blockerName = (b) => tv("blocker", b);
// stats results from before the English rename say "onbekend"
const isUnknownYear = (y) => !/^\d{4}$/.test(String(y));

async function api(path, body) {
  const opt = { headers: { "X-Autorotate": "1" }, credentials: "same-origin" };
  if (body !== undefined) {
    opt.method = "POST";
    opt.headers["Content-Type"] = "application/json";
    opt.body = JSON.stringify(body);
  }
  const r = await fetch(path, opt);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* text */ }
    if (r.status === 401) msg = t("err.session");
    throw new Error(msg);
  }
  return r.status === 204 ? null : r.json();
}

function flash(msg, kind = "ok") {
  const f = $("#flash");
  f.textContent = msg;
  f.className = `flash ${kind}`;
  f.hidden = false;
  clearTimeout(flash.t);
  flash.t = setTimeout(() => (f.hidden = true), kind === "error" ? 12000 : 5000);
}

async function guarded(fn) {
  try { return await fn(); } catch (e) { flash(e.message, "error"); }
}

// --- global state -----------------------------------------------------------

const S = { status: null, job: null, lastRunId: null, tab: "overview" };

function fmtEta(s) {
  if (s == null) return "";
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h ? t("eta.h", { h, m }) : m ? t("eta.m", { m }) : t("eta.s", { s: Math.round(s) });
}

async function refreshStatus(fresh = false) {
  const s = await guarded(() => api(`/api/status${fresh ? "?fresh=1" : ""}`));
  if (!s) return;
  S.status = s;
  $("#version").textContent = s.version ? `· Immich v${s.version}` : t("version.unreachable");
  $("#version").className = s.version_ok ? "muted" : "bad";
  $("#counts").innerHTML = Object.entries(s.counts)
    .filter(([, n]) => n > 0)
    .map(([k, n]) => `<span>${esc(statusName(k))} <b>${fmtN(n)}</b></span>`)
    .join("") || `<span>${esc(t("counts.none"))}</span>`;
  $("#album-label").textContent = t("apply.album", { name: s.album });
  updateGates();
  if (S.tab === "overview") renderOverview();
}

function updateGates() {
  const running = !!S.job;
  const ok = S.status && S.status.version_ok && S.status.key_ok;
  $$(".gated").forEach((b) => (b.disabled = running || !ok));
}

async function pollJob() {
  const r = await api("/api/job").catch(() => null);
  if (!r) return;
  const j = r.job;
  const wasRunning = !!S.job;
  S.job = j;
  const bar = $("#jobbar");
  if (j) {
    bar.hidden = false;
    $("#jobkind").textContent = kindName(j.kind);
    $("#jobphase").textContent = j.stopping ? t("job.stopping") : phaseName(j.phase);
    const tot = j.total ? ` / ${fmtN(j.total)}` : "";
    const cand = j.kind === "scan" && j.candidates != null ? ` · ${t("n.candidates", { n: j.candidates })}` : "";
    const err = j.error_count ? ` · ${t("n.errors", { n: j.error_count })}` : "";
    $("#jobnums").textContent = `${fmtN(j.processed)}${tot}${cand}${err} ${fmtEta(j.eta_seconds)} ${j.detail || ""}`;
    $("#jobfill").style.width = j.total ? `${Math.min(100, (100 * j.processed) / j.total)}%` : "0";
    $("#jobstop").hidden = !j.stoppable;
    $("#jobstop").disabled = j.stopping;
  } else {
    bar.hidden = true;
  }
  updateGates();
  renderScanProgress(j, r.last);
  if (wasRunning && !j) onJobFinished(r.last);
}

function onJobFinished(last) {
  refreshStatus(true);
  if (!last) return;
  const name = kindName(last.kind);
  if (last.status === "failed") flash(t("job.failed", { name, err: last.result?.error || "" }), "error");
  else flash(t(last.status === "stopped" ? "job.stopped" : "job.done", { name }));
  if (last.kind === "stats") loadStats();
  if (last.kind === "apply") { renderApplyResult(last); loadApply(); }
  if (last.kind === "undo") loadApplied();
  if (S.tab === "review") loadReview();
}

// --- tabs -------------------------------------------------------------------

const loaders = {
  overview: renderOverview,
  scope: loadStats,
  scan: () => {},
  review: () => loadReview(),
  apply: loadApply,
  applied: loadApplied,
  cantfix: loadCantFix,
};

function showTab() {
  const h = (location.hash || "#overview").slice(1);
  S.tab = loaders[h] ? h : "overview";
  $$(".tab").forEach((s) => s.classList.toggle("active", s.id === `tab-${S.tab}`));
  $$("#tabs a").forEach((a) => a.classList.toggle("active", a.hash === `#${S.tab}`));
  loaders[S.tab]();
}

// --- overview ---------------------------------------------------------------

async function renderOverview() {
  const s = S.status;
  if (s) {
    const ver = s.version
      ? s.version_ok
        ? `<span class="good">v${esc(s.version)}</span>`
        : `<span class="bad">${esc(t("ov.otherMajor", { v: s.version }))}</span>`
      : `<span class="bad">${esc(t("ov.unreachable", { err: s.version_error }))}</span>`;
    const key = s.key_ok
      ? `<span class="good">${esc(t("ov.keyOk"))}</span>`
      : `<span class="bad">${esc(s.key_error || t("unknown"))}</span>`;
    const mdl = s.model_present ? `<span class="good">${esc(t("ov.modelPresent"))}</span>` : esc(t("ov.modelMissing"));
    $("#statuscard").innerHTML = `
      <table>
        <tr><th>Immich</th><td><a href="${esc(s.immich_url)}" target="_blank" rel="noopener">${esc(s.immich_url)}</a></td></tr>
        <tr><th>${esc(t("ov.version"))}</th><td>${ver}</td></tr>
        <tr><th>${esc(t("ov.apiKey"))}</th><td>${key}</td></tr>
        <tr><th>${esc(t("ov.model"))}</th><td>${mdl}</td></tr>
      </table>
      <p class="muted small">${esc(t("ov.perms"))}</p>`;
  }
  const runs = await guarded(() => api("/api/runs"));
  if (!runs) return;
  const th = (k, cls = "") => `<th${cls ? ` class=${cls}` : ""}>${esc(t(k))}</th>`;
  $("#runs").innerHTML =
    `<tr><th>#</th>${th("runs.kind")}${th("runs.start")}${th("runs.end")}${th("runs.status")}${th("runs.processed", "num")}<th>Immich</th>${th("runs.params")}</tr>` +
    runs.map((r) => `<tr>
      <td>${r.id}</td><td>${esc(kindName(r.kind))}</td>
      <td>${fmtDate(r.started_at)}</td><td>${fmtDate(r.finished_at)}</td>
      <td class="${r.status === "failed" ? "bad" : ""}" title="${esc(r.result?.error || "")}">${esc(runStatus(r.status))}</td>
      <td class=num>${fmtN(r.processed)}${r.total ? " / " + fmtN(r.total) : ""}</td>
      <td>${esc(r.immich_version || "")}</td>
      <td class="muted small">${esc(paramsText(r.params))}</td></tr>`).join("");
}

function paramsText(p) {
  if (!p) return "";
  return Object.entries(p).filter(([, v]) => v !== null && v !== false && v !== "")
    .map(([k, v]) => `${k}=${typeof v === "string" ? v.replace("T00:00:00.000Z", "") : v}`).join(" ");
}

// --- scope ------------------------------------------------------------------

async function loadStats() {
  const r = await guarded(() => api("/api/stats"));
  if (!r) {
    $("#stats-meta").textContent = t("stats.none");
    $("#years").innerHTML = $("#cameras").innerHTML = "";
    return;
  }
  $("#stats-meta").textContent = t("stats.meta", { n: r.total, date: fmtDate(r.finished_at) }) +
    (r.complete === false ? t("stats.incomplete") : "");
  const th = (k, cls = "") => `<th${cls ? ` class=${cls}` : ""}>${esc(t(k))}</th>`;
  const unknown = `(${esc(t("unknown"))})`;
  $("#years").innerHTML = `<tr><th></th>${th("col.year")}${th("col.photos", "num")}${th("col.scanned", "num")}</tr>` +
    r.years.map((y) => `<tr><td><input type=checkbox data-year="${esc(y.year)}" ${isUnknownYear(y.year) ? "disabled" : ""}></td>
      <td>${isUnknownYear(y.year) ? unknown : esc(y.year)}</td><td class=num>${fmtN(y.count)}</td><td class=num>${fmtN(y.scanned)}</td></tr>`).join("");
  $("#cameras").innerHTML = `<tr><th></th>${th("col.make")}${th("col.model")}${th("col.photos", "num")}${th("col.scanned", "num")}</tr>` +
    r.cameras.map((c, i) => `<tr><td><input type=radio name=cam data-i="${i}"></td>
      <td>${c.make ? esc(c.make) : unknown}</td><td>${c.model ? esc(c.model) : unknown}</td>
      <td class=num>${fmtN(c.count)}</td><td class=num>${fmtN(c.scanned)}</td></tr>`).join("");
  S.cameras = r.cameras;
  $$("#years input, #cameras input").forEach((i) =>
    i.addEventListener("change", () => $$("#years tr, #cameras tr").forEach((tr) =>
      tr.classList.toggle("sel", !!tr.querySelector("input:checked")))));
  // a second click on a selected radio clears it
  $$("#cameras input").forEach((i) => i.addEventListener("click", () => {
    if (i.dataset.was === "1") { i.checked = false; i.dispatchEvent(new Event("change")); }
    $$("#cameras input").forEach((o) => (o.dataset.was = o.checked ? "1" : "0"));
  }));
}

function useScope() {
  const years = $$("#years input:checked").map((i) => +i.dataset.year).sort();
  const f = $("#scanform");
  f.taken_after.value = years.length ? `${years[0]}-01-01` : "";
  f.taken_before.value = years.length ? `${years[years.length - 1] + 1}-01-01` : "";
  const cam = $("#cameras input:checked");
  const c = cam ? S.cameras[+cam.dataset.i] : null;
  f.make.value = c?.make || "";
  f.model.value = c?.model || "";
  f.unknown_make.checked = !!c && !c.make;
  if (years.length > 1 && years[years.length - 1] - years[0] + 1 !== years.length) flash(t("scope.gap"));
  location.hash = "#scan";
}

// --- scan -------------------------------------------------------------------

async function startScan(ev) {
  ev.preventDefault();
  const f = ev.target;
  const body = {
    taken_after: f.taken_after.value || null,
    taken_before: f.taken_before.value || null,
    make: f.make.value || null,
    model: f.model.value || null,
    unknown_make: f.unknown_make.checked,
    threshold: parseFloat(f.threshold.value) || 0.6,
    rescan: f.rescan.checked,
  };
  if (await guarded(() => api("/api/scan", body))) { flash(t("scan.started")); pollJob(); }
}

const errorList = (errs) => `<ul class="errors">${errs.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>`;

function renderScanProgress(j, last) {
  const box = $("#scanprogress");
  if (j && j.kind === "scan") {
    const tot = j.total ? ` / ${fmtN(j.total)}` : "";
    box.hidden = false;
    box.innerHTML = `<b>${esc(phaseName(j.phase))}</b> ${fmtN(j.processed)}${tot} · ${esc(fmtEta(j.eta_seconds))}
      <div class="muted">${esc(j.detail || "")}</div>
      ${j.candidates != null ? `<p>${t("scan.soFarHtml", { n: j.candidates })}</p>` : ""}
      ${j.errors?.length ? `<div>${esc(t("scan.lastErrors", { n: j.error_count }))}${errorList(j.errors)}</div>` : ""}`;
  } else if (last && last.kind === "scan") {
    const r = last.result || {};
    box.hidden = false;
    box.innerHTML = last.status === "failed"
      ? `<span class="bad">${esc(t("scan.failed", { err: r.error }))}</span>`
      : `<b>${esc(t(last.status === "stopped" ? "scan.stoppedTitle" : "scan.doneTitle"))}</b>
         ${esc(t("scan.summary", { found: r.found ?? 0, scanned: r.scanned ?? 0, skipped: r.skipped_edited ?? 0, errors: r.errors ?? 0 }))}
         <p><a href="#review">${esc(t("scan.reviewLink", { n: r.candidates ?? 0 }))}</a></p>
         ${last.errors?.length ? errorList(last.errors) : ""}`;
  } else {
    box.hidden = true;
  }
}

// --- review -----------------------------------------------------------------

const R = { items: [], sel: 0, decisions: new Map(), page: 0, zoom: false };

// Tile width and the image size the server renders for it.
const SIZES = { s: { tile: "320px", img: 400 }, m: { tile: "520px", img: 800 }, l: { tile: "820px", img: 1440 } };
function store(fn, fallback) { try { return fn(); } catch { return fallback; } }
let sizeKey = store(() => localStorage.getItem("review-size"), null) || "s";
if (!SIZES[sizeKey]) sizeKey = "s";
const imgUrl = (id, angle, size = SIZES[sizeKey].img) => `/img/${id}?angle=${angle}&size=${size}`;

function applySize() {
  $("#review-size").value = sizeKey;
  $("#review-grid").style.setProperty("--tile-min", SIZES[sizeKey].tile);
}

function setSize(k) {
  sizeKey = k;
  store(() => localStorage.setItem("review-size", k));
  applySize();
  R.items.forEach((it, i) => {
    const el = tile(i);
    if (el) $(".orig img", el).src = imgUrl(it.id, 0);
    paint(i);
  });
}

// Decisions not yet confirmed live only in the browser. They are kept in localStorage
// so a reload or a server restart doesn't lose them; confirming the page clears them.
const DRAFT = "review-draft";
const readDraft = () => store(() => JSON.parse(localStorage.getItem(DRAFT) || "{}"), {});
function writeDraft(id, val) {
  const all = readDraft();
  if (val) all[id] = val;
  else Reflect.deleteProperty(all, id);
  store(() => localStorage.setItem(DRAFT, JSON.stringify(all)));
}
function saveDraft(i) {
  const it = R.items[i], d = R.decisions.get(it.id);
  const isDefault = d.accept && d.angle === it.pred_angle;
  writeDraft(it.id, isDefault ? null : { accept: d.accept, angle: d.angle });
}
function clearDraft(ids) {
  const all = readDraft();
  ids.forEach((id) => Reflect.deleteProperty(all, id));
  store(() => localStorage.setItem(DRAFT, JSON.stringify(all)));
}

async function loadReview() {
  applySize();
  const flt = $("#review-filter").value;
  const r = await guarded(() => api(`/api/review?page=${R.page}&filter=${encodeURIComponent(flt)}`));
  if (!r) return;
  const draft = readDraft();
  R.items = r.items;
  R.sel = 0;
  R.decisions = new Map(r.items.map((it) => [it.id, draft[it.id] || { accept: true, angle: it.pred_angle }]));
  const restored = r.items.filter((it) => draft[it.id]).length;
  $("#review-meta").textContent = (r.total
    ? t("review.meta", { n: r.total }) + (R.page ? t("review.page", { p: R.page + 1 }) : "")
    : t("review.none")) + (restored ? t("review.restored", { n: restored }) : "");
  $("#review-confirm").disabled = !r.items.length;
  const g = $("#review-grid");
  const cap = { orig: esc(t("original")), fixed: esc(t("rotated")) };
  g.innerHTML = r.items.map((it, i) => `
    <div class="tile" data-i="${i}">
      <div class="pair">
        <figure class="imgbox orig"><img loading="lazy" alt="" src="${imgUrl(it.id, 0)}"><figcaption>${cap.orig}</figcaption></figure>
        <figure class="imgbox fixed"><img loading="lazy" alt="" src="${imgUrl(it.id, R.decisions.get(it.id).angle)}"><figcaption>${cap.fixed}</figcaption></figure>
      </div>
      <div class="meta"><span class="ang"></span>
        <span>${Math.round(it.confidence * 100)}%</span></div>
      <div class="meta muted"><span>${esc(it.make || "")} ${esc(it.model || "")}</span><span>${esc((it.taken_at || "").slice(0, 10))}</span></div>
      ${it.blocker ? `<div class="warn">${esc(t("review.blocked", { reason: blockerName(it.blocker) }))}</div>` : ""}
    </div>`).join("");
  $$(".tile", g).forEach((el) => {
    const i = +el.dataset.i;
    // the second click of a double-click opens the big view instead of toggling back
    el.addEventListener("click", (e) => { if (e.detail < 2) { select(i); toggle(i); } });
    el.addEventListener("dblclick", () => { toggle(i); openZoom(i); });
    el.addEventListener("mouseenter", () => { if (!R.zoom) select(i); });
  });
  paintAll();
}

function tile(i) { return $(`#review-grid .tile[data-i="${i}"]`); }

function paint(i) {
  const it = R.items[i], d = R.decisions.get(it.id), el = tile(i);
  if (!el) return;
  el.classList.toggle("rejected", !d.accept);
  el.classList.toggle("selected", i === R.sel);
  $(".ang", el).textContent = angleName(d.angle) + (d.angle !== it.pred_angle ? t("review.adjusted") : "");
  const img = $(".fixed img", el), src = imgUrl(it.id, d.angle);
  if (img.getAttribute("src") !== src) img.src = src;
  if (R.zoom && i === R.sel) paintZoom();
}
function paintAll() { R.items.forEach((_, i) => paint(i)); }

function select(i) {
  if (i < 0 || i >= R.items.length) return;
  const prev = R.sel;
  R.sel = i;
  paint(prev);
  paint(i);
}

function toggle(i) {
  const d = R.decisions.get(R.items[i].id);
  d.accept = !d.accept;
  saveDraft(i);
  paint(i);
}

function setAngle(i, a) {
  const d = R.decisions.get(R.items[i].id);
  d.angle = a;
  d.accept = true;
  saveDraft(i);
  paint(i);
}

// --- full-screen compare ---

function openZoom(i) {
  R.zoom = true;
  select(i);
  $("#zoom").hidden = false;
  paintZoom();
}
function closeZoom() {
  R.zoom = false;
  $("#zoom").hidden = true;
  tile(R.sel)?.scrollIntoView({ block: "nearest" });
}
function paintZoom() {
  const it = R.items[R.sel];
  if (!it) return closeZoom();
  const d = R.decisions.get(it.id);
  const set = (el, src) => { if (el.getAttribute("src") !== src) el.src = src; };
  set($("#zoom-orig"), imgUrl(it.id, 0, 1440));
  set($("#zoom-fixed"), imgUrl(it.id, d.angle, 1440));
  $("#zoom").classList.toggle("rejected", !d.accept);
  $("#zoom-fixed-cap").textContent = d.accept ? t("zoom.rotatedAs", { angle: angleName(d.angle) }) : t("rejected");
  $$(".zoom-angles button").forEach((b) => b.classList.toggle("current", +b.dataset.angle === d.angle));
  const bits = [`${R.sel + 1} / ${R.items.length}`, `${Math.round(it.confidence * 100)}%`];
  if (it.make || it.model) bits.push(`${it.make || ""} ${it.model || ""}`.trim());
  if (it.taken_at) bits.push(it.taken_at.slice(0, 10));
  $("#zoom-info").textContent = bits.join(" · ");
  $("#zoom-blocker").textContent = it.blocker ? t("review.blocked", { reason: blockerName(it.blocker) }) : "";
  // warm the browser cache for the next photo
  const nx = R.items[R.sel + 1];
  if (nx) for (const a of [0, R.decisions.get(nx.id).angle]) new Image().src = imgUrl(nx.id, a, 1440);
}

// Decide the photo in the big view and move on. After the last one, go back to the
// grid so the whole page can be checked once more before confirming it.
function decideAndNext(accept) {
  const d = R.decisions.get(R.items[R.sel].id);
  if (d.accept !== accept) toggle(R.sel);
  if (R.sel < R.items.length - 1) {
    select(R.sel + 1);
    return;
  }
  closeZoom();
  flash(t("review.last"));
}

async function confirmPage() {
  if (!R.items.length) return;
  if (R.zoom) closeZoom();
  const decisions = R.items.map((it) => ({ id: it.id, ...R.decisions.get(it.id) }));
  const r = await guarded(() => api("/api/review", { decisions }));
  if (!r) return;
  clearDraft(decisions.map((d) => d.id));
  const acc = decisions.filter((d) => d.accept).length;
  flash(t("review.saved", { acc, rej: decisions.length - acc }) +
    (r.cant_fix ? t("review.savedCantFix", { n: r.cant_fix }) : ""));
  R.page = 0; // decided items leave the candidate list, so the next batch is page 0
  await loadReview();
  refreshStatus();
  window.scrollTo({ top: 0 });
}

function reviewKeys(e) {
  if (S.tab !== "review" || e.target.closest("input, select, textarea") || e.metaKey || e.ctrlKey) return;
  const cols = Math.max(1, Math.round($("#review-grid").clientWidth / (tile(0)?.offsetWidth || 200)));
  const k = e.key;
  if (R.zoom && (k === "Enter" || k === "a")) { e.preventDefault(); decideAndNext(true); return; }
  if (R.zoom && (k === "x" || k === "Backspace")) { e.preventDefault(); decideAndNext(false); return; }
  if (k === "Enter") { e.preventDefault(); confirmPage(); }
  else if (k === "1" || k === "2" || k === "3") setAngle(R.sel, { 1: 90, 2: 180, 3: 270 }[k]);
  else if (k === " " || k === "x") { e.preventDefault(); toggle(R.sel); }
  else if (k === "z" || k === "Z") { e.preventDefault(); if (R.zoom) closeZoom(); else openZoom(R.sel); }
  else if (k === "Escape" && R.zoom) { e.preventDefault(); closeZoom(); }
  else if (k === "ArrowRight") { e.preventDefault(); select(R.sel + 1); }
  else if (k === "ArrowLeft") { e.preventDefault(); select(R.sel - 1); }
  else if (R.zoom) return;
  else if (k === "ArrowDown") { e.preventDefault(); select(Math.min(R.items.length - 1, R.sel + cols)); }
  else if (k === "ArrowUp") { e.preventDefault(); select(Math.max(0, R.sel - cols)); }
  else return;
  if (!R.zoom) tile(R.sel)?.scrollIntoView({ block: "nearest" });
}

// --- apply ------------------------------------------------------------------

async function loadApply() {
  const r = await guarded(() => api("/api/apply/preview"));
  if (!r) return;
  S.acceptedCount = r.count;
  $("#apply-intro").innerHTML = t("apply.waitingHtml", { n: r.count });
  updateApplyButton();
  $("#apply-grid").innerHTML = r.items.map((it, i) => `
    <div class="tile" title="${esc(it.id)}"${i >= applyLimit() ? ' style="opacity:.4"' : ""}>
      <div class="imgbox"><img loading="lazy" alt="" src="/img/${it.id}?angle=${it.angle}"></div>
      <div class="meta"><span>${esc(angleName(it.angle))}</span>${it.error ? '<span class="bad">!</span>' : ""}</div>
      ${it.error ? `<div class="err">${esc(it.error)}</div>` : ""}
    </div>`).join("");
}

function applyLimit() { return Math.max(1, parseInt($("#apply-limit").value, 10) || 20); }

function updateApplyButton() {
  const n = Math.min(applyLimit(), S.acceptedCount || 0);
  $("#apply-start").textContent = t("apply.rotateN", { n });
  $("#apply-start").dataset.n = n;
  if (!n) $("#apply-start").disabled = true;
}

function askApply() {
  const n = +$("#apply-start").dataset.n;
  if (!n) return;
  $("#apply-confirm-text").textContent = t("apply.sure", { n });
  $("#apply-yes").textContent = t("apply.yes", { n });
  $("#apply-confirm").hidden = false;
}

async function doApply() {
  $("#apply-confirm").hidden = true;
  const body = { limit: applyLimit(), album: $("#apply-album").checked };
  if (await guarded(() => api("/api/apply", body))) { flash(t("apply.started")); pollJob(); }
}

function renderApplyResult(last) {
  const box = $("#apply-result");
  const r = last.result || {};
  box.hidden = false;
  if (last.status === "failed") { box.innerHTML = `<span class="bad">${esc(t("apply.failed", { err: r.error }))}</span>`; return; }
  const base = S.status?.immich_url || "";
  box.innerHTML = `${t("apply.resultHtml", { applied: r.applied?.length ?? 0, skipped: r.skipped_edited?.length ?? 0, errors: r.errors ?? 0 })}
    ${r.cant_fix?.length ? `<p>${t("apply.cantFixHtml", { n: r.cant_fix.length })}</p>` : ""}
    ${r.album_error ? `<div class="bad">Album: ${esc(r.album_error)}</div>` : ""}
    <p class="muted small">${esc(t("apply.check"))}</p>
    <ul class="links">${(r.applied || []).map((id) => `<li><a href="${esc(base)}/photos/${esc(id)}" target="_blank" rel="noopener">${esc(id)}</a></li>`).join("")}</ul>
    ${last.errors?.length ? errorList(last.errors) : ""}`;
}

// --- applied ----------------------------------------------------------------

async function loadApplied() {
  const r = await guarded(() => api("/api/applied"));
  if (!r) return;
  $("#applied-intro").innerHTML = t("applied.introHtml", { n: r.applied.length });
  $("#undo-confirm").placeholder = String(r.applied.length);
  const undo = esc(t("applied.undo"));
  $("#applied-grid").innerHTML = r.applied.map((it) => `
    <div class="tile" style="cursor:default">
      <a class="imgbox" href="${esc(it.url)}" target="_blank" rel="noopener"><img loading="lazy" alt="" src="/img/${it.id}?angle=${it.angle}"></a>
      <div class="meta"><span>${esc(angleName(it.angle))}</span><span class="muted">${esc(fmtDate(it.applied_at))}</span></div>
      ${it.error ? `<div class="err">${esc(it.error)}</div>` : ""}
      <div class="actions"><a href="${esc(it.url)}" target="_blank" rel="noopener">Immich</a><span class="spacer"></span>
        <button class="small secondary gated" data-undo="${esc(it.id)}">${undo}</button></div>
    </div>`).join("") || `<p class="muted">${esc(t("applied.none"))}</p>`;
  $$("[data-undo]").forEach((b) => b.addEventListener("click", async () => {
    if (await guarded(() => api("/api/undo", { asset: b.dataset.undo }))) { flash(t("undo.started")); pollJob(); }
  }));
  $("#skipped").innerHTML = r.skipped.map((it) => `<li><a href="${esc(it.url)}" target="_blank" rel="noopener">${esc(it.id)}</a>
    <span class="muted small">${esc(it.make || "")} ${esc(it.model || "")} ${esc((it.taken_at || "").slice(0, 10))}</span></li>`).join("")
    || `<li class="muted">${esc(t("none"))}</li>`;
  updateGates();
}

// --- can't fix --------------------------------------------------------------

async function loadCantFix() {
  const r = await guarded(() => api("/api/cantfix"));
  if (!r) return;
  $("#cantfix-intro").innerHTML = t("cantfix.introHtml", { n: r.items.length });
  const cap = { orig: esc(t("original")), fixed: esc(t("rotated")) };
  $("#cantfix-grid").innerHTML = r.items.map((it) => `
    <div class="tile" style="cursor:default">
      <a class="pair" href="${esc(it.url)}" target="_blank" rel="noopener">
        <figure class="imgbox orig"><img loading="lazy" alt="" src="/img/${it.id}?angle=0"><figcaption>${cap.orig}</figcaption></figure>
        <figure class="imgbox fixed"><img loading="lazy" alt="" src="/img/${it.id}?angle=${it.angle}"><figcaption>${cap.fixed}</figcaption></figure>
      </a>
      <div class="meta"><span>${esc(blockerName(it.blocker))} · ${esc(angleName(it.angle))}</span>
        <span class="muted">${esc((it.taken_at || "").slice(0, 10))}</span></div>
      <div class="meta muted"><span>${esc(it.make || "")} ${esc(it.model || "")}</span></div>
      <div class="actions"><a href="${esc(it.url)}" target="_blank" rel="noopener">Immich</a><span class="spacer"></span>
        <button class="small secondary" data-cf="reject" data-id="${esc(it.id)}">${esc(t("cantfix.reject"))}</button>
        <button class="small" data-cf="retry" data-id="${esc(it.id)}" title="${esc(t("cantfix.retryTitle"))}">${esc(t("cantfix.retry"))}</button></div>
    </div>`).join("") || `<p class="muted">${esc(t("cantfix.none"))}</p>`;
  $$("[data-cf]").forEach((b) => b.addEventListener("click", async () => {
    const action = b.dataset.cf;
    if (!(await guarded(() => api("/api/cantfix", { id: b.dataset.id, action })))) return;
    flash(t(action === "retry" ? "cantfix.retried" : "cantfix.rejected"));
    loadCantFix();
    refreshStatus(true);
  }));
}

async function undoAll() {
  const n = parseInt($("#undo-confirm").value, 10);
  if (await guarded(() => api("/api/undo", { all: true, confirm: Number.isNaN(n) ? null : n }))) {
    $("#undo-confirm").value = "";
    flash(t("undo.allStarted"));
    pollJob();
  }
}

// --- wiring -----------------------------------------------------------------

applyI18n();
// old bookmarks used the Dutch tab names
const OLD_TABS = { overzicht: "overview", toepassen: "apply", toegepast: "applied" };
if (OLD_TABS[location.hash.slice(1)]) location.replace(`#${OLD_TABS[location.hash.slice(1)]}`);

window.addEventListener("hashchange", showTab);
document.addEventListener("keydown", reviewKeys);
$("#jobstop").addEventListener("click", () => guarded(() => api("/api/job/stop", {})).then(pollJob));
$("#stats-start").addEventListener("click", async () => { if (await guarded(() => api("/api/stats", {}))) pollJob(); });
$("#scope-use").addEventListener("click", useScope);
$("#scanform").addEventListener("submit", startScan);
$("#review-filter").addEventListener("change", () => { R.page = 0; loadReview(); });
$("#review-confirm").addEventListener("click", confirmPage);
$("#review-size").addEventListener("change", (e) => { setSize(e.target.value); e.target.blur(); });
$("#zoom-close").addEventListener("click", closeZoom);
// blur after a click, so a later Enter/Space goes to the key handler and doesn't also
// re-press the focused button
const zoomClick = (el, fn) => el.addEventListener("click", (e) => { e.currentTarget.blur(); fn(); });
zoomClick($("#zoom-accept"), () => decideAndNext(true));
zoomClick($("#zoom-reject"), () => decideAndNext(false));
$$(".zoom-angles button").forEach((b) => zoomClick(b, () => setAngle(R.sel, +b.dataset.angle)));
$("#zoom").addEventListener("click", (e) => {
  if (e.target === e.currentTarget || e.target.classList.contains("zoom-pair")) closeZoom();
});
$("#apply-limit").addEventListener("input", () => { updateApplyButton(); loadApply(); });
$("#apply-start").addEventListener("click", askApply);
$("#apply-yes").addEventListener("click", doApply);
$("#apply-no").addEventListener("click", () => ($("#apply-confirm").hidden = true));
$("#undo-all").addEventListener("click", undoAll);

refreshStatus().then(showTab);
pollJob();
setInterval(pollJob, 2000);
setInterval(() => refreshStatus(), 30000);
