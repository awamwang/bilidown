"use strict";

const S = {
  strings: {},
  tasks: [],
  auth: null,
  settings: null,
  ws: null,
  pollTimer: null,
  preview: null,
  previewUrl: "",
  fav: { folders: [], folderId: 0, pn: 1, total: 0, bvids: [] },
  uploads: { mid: 0, pn: 1, total: 0, bvids: [] },
  qualityOptions: [127, 126, 125, 120, 116, 112, 80, 74, 64, 32, 16],
  lastTaskSig: "",
  filter: "all",
  rowsTaskId: "",
  rowsTimer: null,
  lastRowsSig: "",
  clipMonitor: false,
  expanded: new Set(),
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];

function t(key, vars) {
  let s = S.strings[key] || key;
  if (vars) for (const [k, v] of Object.entries(vars)) s = s.replaceAll("{" + k + "}", v);
  return s;
}

function fmtBytes(n) {
  if (!n || n < 0) return "0 B";
  const units = ["B", "KiB", "MiB", "GiB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return n.toFixed(n >= 100 || i === 0 ? 0 : 1) + " " + units[i];
}

function fmtSpeed(n) { return fmtBytes(n); }

function fmtEta(sec) {
  if (!sec || sec <= 0 || sec > 359999) return "";
  sec = Math.round(sec);
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function fmtDate(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function originUrl(task) {
  const k = task.root_key || "";
  if (task.kind === "video") return `https://www.bilibili.com/video/${k}`;
  if (task.kind === "bangumi") return `https://www.bilibili.com/bangumi/play/${k}`;
  if (task.kind === "collection") {
    const sid = k.replace(/^col/, "");
    return `https://space.bilibili.com/${task.up_mid}/channel/collectiondetail?sid=${sid}`;
  }
  return "";
}

const ICON_CHEVRON = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 6l6 6-6 6"/></svg>';
const ICON_COPY = '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>';

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (e) {
    // 桌面壳或非安全上下文下 navigator.clipboard 可能不可用，继续回退
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    if (ok) return true;
  } catch (e2) {
    // 继续回退到主进程写入
  }
  try {
    await api("POST", "/api/clipboard/copy", { text });
    return true;
  } catch (e3) {
    return false;
  }
}

// 桌面壳里 window.open 不可靠，统一交给主进程用系统浏览器打开
async function openExternal(url) {
  if (!url) return;
  try {
    await api("POST", "/api/open-url", { url });
  } catch (e) {
    window.open(url, "_blank");
  }
}

async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const resp = await fetch(path, opts);
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.error || resp.statusText);
  return data;
}

function toast(msg, isError) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.toggle("error", !!isError);
  el.classList.remove("hidden");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.add("hidden"), 2600);
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

async function init() {
  const i18n = await api("GET", "/api/i18n");
  S.strings = i18n.strings;
  S.settings = await api("GET", "/api/settings");
  applyStaticI18n();
  bindDialogs();
  bindTopbar();
  await initClipMonitor();
  await refreshAuth();
  await refreshTasks();
  connectWs();
  S.pollTimer = setInterval(refreshTasks, 2000);
}

function applyStaticI18n() {
  $$("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  $("#subtitle").textContent = t("app.subtitle");
  $("#btn-new").textContent = t("nav.new");
  $("#btn-clip").textContent = t("nav.clipboard");
  $("#btn-sources").textContent = t("nav.sources");
  $("#btn-settings").textContent = t("nav.settings");
  $("#dlg-new-title").textContent = t("nav.new");
  $("#in-url").placeholder = t("dialog.url_placeholder");
  $("#in-mid").placeholder = t("sources.mid_placeholder");
  $("#btn-enqueue").textContent = t("dialog.enqueue");
  $("#btn-load-uploads").textContent = t("sources.load");
  $("#btn-enqueue-selected").textContent = t("sources.enqueue_selected");
  $("#btn-save-settings").textContent = t("action.save");
  $("#btn-edit-save").textContent = t("action.save");
  $("#empty-state").textContent = t("task.empty");
  $("#dlg-rows-title").textContent = t("row.title");
  $("#btn-theme").setAttribute("aria-label", t("nav.theme"));
  $("#btn-theme").title = t("nav.theme");
  $("#btn-pause-all").textContent = t("action.pause_all");
  $("#btn-resume-all").textContent = t("action.resume_all");
}

function toggleTheme() {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("theme", next);
}

function bindTopbar() {
  $("#btn-new").onclick = () => openNewDialog();
  $("#btn-clip").onclick = () => toggleClipMonitor();
  $("#btn-sources").onclick = () => openSources();
  $("#btn-settings").onclick = () => openSettings();
  $("#btn-login").onclick = () => openLogin();
  $("#btn-theme").onclick = () => toggleTheme();
  $("#btn-pause-all").onclick = async () => {
    try { await api("POST", "/api/pause-all"); toast(t("toast.paused_all")); refreshTasks(); }
    catch (e) { toast(t("common.error", { reason: e.message }), true); }
  };
  $("#btn-resume-all").onclick = async () => {
    try {
      await api("POST", "/api/resume-all");
      $("#risk-banner").classList.add("hidden");
      toast(t("toast.resumed_all"));
      refreshTasks();
    } catch (e) { toast(t("common.error", { reason: e.message }), true); }
  };
  $("#btn-clear").onclick = () => bulkClear();
}

function updateListActions() {
  const active = S.tasks.filter((x) => ACTIVE_STATUSES.includes(x.status));
  const pausable = active.some((x) => ["downloading", "queued", "merging"].includes(x.status));
  const resumable = active.some((x) => x.status === "paused");
  $("#btn-pause-all").disabled = !pausable;
  $("#btn-resume-all").disabled = !resumable;
  const totalSpeed = S.tasks.reduce((sum, x) => sum + (x.speed || 0), 0);
  $("#total-speed").textContent = totalSpeed > 0 ? "↓ " + fmtSpeed(totalSpeed) + "/s" : "";
  const clear = $("#btn-clear");
  if (S.filter === "done") { clear.classList.remove("hidden"); clear.textContent = t("action.clear_done"); }
  else if (S.filter === "failed") { clear.classList.remove("hidden"); clear.textContent = t("action.clear_failed"); }
  else if (S.filter === "all") { clear.classList.remove("hidden"); clear.textContent = t("action.clear_all"); }
  else { clear.classList.add("hidden"); }
}

async function bulkClear() {
  const scope = S.filter === "done" || S.filter === "failed" || S.filter === "all" ? S.filter : "";
  if (!scope) return;
  if (!confirm(t("action.confirm_clear_" + scope))) return;
  try {
    const data = await api("DELETE", "/api/tasks?scope=" + scope);
    S.lastTaskSig = "";
    toast(t("toast.cleared", { n: data.removed ?? 0 }));
    refreshTasks();
  } catch (e) {
    toast(t("common.error", { reason: e.message }), true);
  }
}

function bindDialogs() {
  $$(".dlg-close").forEach((btn) => {
    btn.onclick = () => btn.closest("dialog").close();
  });
  // 点击弹窗周边空白（backdrop）关闭；坐标判定 + mousedown 追踪，
  // 避免误关：从弹窗内拖拽选择文字到空白处松开不应关闭
  const outsideDlg = (dlg, e) => {
    const r = dlg.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  $$("dialog.dlg").forEach((dlg) => {
    let downOnBackdrop = false;
    dlg.addEventListener("mousedown", (e) => {
      downOnBackdrop = e.target === dlg && outsideDlg(dlg, e);
    });
    dlg.addEventListener("click", (e) => {
      if (downOnBackdrop && e.target === dlg && outsideDlg(dlg, e)) dlg.close();
      downOnBackdrop = false;
    });
  });
  $("#dlg-rows").addEventListener("close", () => {
    if (S.rowsTimer) { clearInterval(S.rowsTimer); S.rowsTimer = null; }
  });
  $("#in-url").addEventListener("input", schedulePreview);
  $("#in-url").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); doPreview(); }
  });
  $("#btn-preview-all").onclick = () => setPreviewChecks(true);
  $("#btn-preview-none").onclick = () => setPreviewChecks(false);
  $("#btn-enqueue").onclick = submitNewTask;
bindDiskInfo($("#in-save-dir"), $("#new-disk"));
$("#in-save-dir").addEventListener("input", renderDirChips);
$("#btn-edit-save").onclick = submitEdit;
bindDiskInfo($("#ed-save-dir"), $("#ed-disk"));
$("#ed-naming").addEventListener("input", () => {
  if (namingPreviewTimer) clearTimeout(namingPreviewTimer);
  namingPreviewTimer = setTimeout(updateEditNamingPreview, 250);
});
  $("#btn-save-settings").onclick = saveSettings;
  $("#btn-cookie-import").onclick = importCookie;
  $("#btn-load-uploads").onclick = () => loadUploads(0);
  $("#in-mid").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); loadUploads(0); }
  });
  $("#btn-enqueue-selected").onclick = enqueueSelected;
bindPickAll("#fav-all", "#fav-items");
bindPickAll("#uploads-all", "#uploads-items");
  $("#preview-items").addEventListener("change", updatePreviewCount);
  $("#fav-items").addEventListener("change", updateSourcesCount);
  $("#uploads-items").addEventListener("change", updateSourcesCount);
  $$("#sources-tabs .tab").forEach((tab) => {
    tab.onclick = () => switchSourceTab(tab.dataset.tab);
  });
}

function connectWs() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(proto + "//" + location.host + "/ws");
  ws.onmessage = (ev) => {
    try {
      const msg = JSON.parse(ev.data);
      handleEvent(msg);
    } catch (e) { /* ignore */ }
  };
  ws.onclose = () => setTimeout(connectWs, 2000);
  S.ws = ws;
}

function handleEvent(msg) {
  if (msg.type === "risk_control") {
    $("#risk-banner").textContent = t("risk.paused");
    $("#risk-banner").classList.remove("hidden");
    refreshTasks();
  } else if (msg.type === "auth") {
    refreshAuth();
  } else if (msg.type === "clipboard") {
    if (!$("#dlg-new").open && msg.url) {
      openNewDialog(msg.url);
      toast(t("toast.clipboard_detected"));
    }
  } else if (msg.type === "task" || msg.type === "row" || msg.type === "tasks") {
    refreshTasks();
  }
}

async function refreshAuth() {
  try {
    S.auth = await api("GET", "/api/auth/status");
    const btn = $("#btn-login");
    if (S.auth.logged_in) {
      btn.textContent = (S.auth.uname || t("login.logged_short")) + (S.auth.vip ? " " + t("login.vip") : "");
    } else {
      btn.textContent = t("login.guest");
    }
    btn.title = S.auth.guest_tip || "";
  } catch (e) { /* ignore */ }
}

async function refreshTasks() {
  try {
    const data = await api("GET", "/api/tasks");
    S.tasks = data.tasks;
    renderTasks();
  } catch (e) { /* ignore */ }
}

function statusBadge(status) {
  return `<span class="badge ${esc(status)}">${esc(t("status." + status))}</span>`;
}

const ACTIVE_STATUSES = ["downloading", "queued", "merging", "paused"];

function taskMatchesFilter(task, filter) {
  if (filter === "active") return ACTIVE_STATUSES.includes(task.status);
  if (filter === "done") return task.status === "done";
  if (filter === "failed") return task.status === "failed";
  return true;
}

function renderFilterTabs(counts) {
  const tabs = [
    { key: "all", label: t("filter.all"), count: S.tasks.length },
    { key: "active", label: t("filter.active"), count: counts.active },
    { key: "done", label: t("filter.done"), count: counts.done },
    { key: "failed", label: t("filter.failed"), count: counts.failed },
  ];
  $("#filter-tabs").innerHTML = tabs.map((tab) => `
    <button class="filter-tab ${S.filter === tab.key ? "active" : ""}" data-filter="${tab.key}">
      ${esc(tab.label)}<span class="filter-count">${tab.count}</span>
    </button>`).join("");
  $$("#filter-tabs .filter-tab").forEach((btn) => {
    btn.onclick = () => { S.filter = btn.dataset.filter; renderTasks(); };
  });
}

function renderTasks() {
  const list = $("#task-list");
  const empty = $("#empty-state");
  const header = $("#list-header");
  const hasTasks = S.tasks.length > 0;
  header.classList.toggle("hidden", !hasTasks);
  if (!hasTasks) {
    list.innerHTML = "";
    empty.classList.remove("hidden");
    empty.textContent = t("task.empty");
    S.lastTaskSig = "";
    return;
  }
  const counts = {
    active: S.tasks.filter((x) => taskMatchesFilter(x, "active")).length,
    done: S.tasks.filter((x) => x.status === "done").length,
    failed: S.tasks.filter((x) => x.status === "failed").length,
  };
  renderFilterTabs(counts);
  updateListActions();
  const shown = S.tasks.filter((x) => taskMatchesFilter(x, S.filter));
  if (!shown.length) {
    list.innerHTML = "";
    empty.classList.remove("hidden");
    empty.textContent = t("task.filter_empty");
    S.lastTaskSig = "";
    return;
  }
  empty.classList.add("hidden");
  // 数据没变就不重建 DOM：轮询每 2s 一次，全量 innerHTML 会重插封面 img
  // （加载间隙占位闪烁 → 布局抖动）并打断按钮悬停/焦点。签名一致直接返回。
  const sig = S.filter + "|" + JSON.stringify(S.tasks);
  if (sig === S.lastTaskSig && list.children.length === shown.length) return;
  S.lastTaskSig = sig;
  const riskPaused = !$("#risk-banner").classList.contains("hidden");
  list.innerHTML = shown.map((task) => {
    const c = task.counts || {};
    const expanded = S.expanded.has(task.id);
    const origin = originUrl(task);
    const total = c.total || 0;
    const done = c.done || 0;
    const failed = c.failed || 0;
    const pct = total ? Math.round((done / total) * 100) : 0;
    const barCls = task.status === "done" ? "done"
      : (task.status === "paused" ? "paused"
        : (failed && task.status === "failed" ? "failed" : ""));
    const remaining = (task.total_bytes || 0) - (task.done_bytes + task.active_bytes);
    const eta = task.speed > 0 && remaining > 0 && (task.total_bytes || 0) > 0
      ? fmtEta(remaining / task.speed) : "";
    const etaStr = eta ? t("task.eta", { eta }) : "";
    const cover = task.cover
      ? `<img class="task-cover" loading="lazy" referrerpolicy="no-referrer" src="${esc(task.cover)}" onerror="this.style.visibility='hidden'">`
      : `<div class="task-cover placeholder">${esc(t("dialog.attach_cover"))}</div>`;
    const actions = [];
    if (task.status === "downloading" || task.status === "queued" || task.status === "merging") {
      actions.push(`<button class="btn ghost small" data-act="pause">${esc(t("action.pause"))}</button>`);
    }
    if (task.status === "paused" || (riskPaused && task.status !== "done")) {
      actions.push(`<button class="btn ghost small" data-act="resume">${esc(t("action.resume"))}</button>`);
    }
    if (failed) {
      actions.push(`<button class="btn ghost small" data-act="retry">${esc(t("action.retry"))}</button>`);
    }
    actions.push(`<button class="btn ghost small" data-act="rows">${esc(t("action.rows"))} (${total})</button>`);
    actions.push(`<button class="btn ghost small" data-act="edit">${esc(t("action.edit"))}</button>`);
    if (task.save_dir) {
      actions.push(`<button class="btn ghost small" data-act="copy-path">${esc(t("action.copy_path"))}</button>`);
      actions.push(`<button class="btn ghost small" data-act="open-dir">${esc(t("action.open_dir"))}</button>`);
    }
    if (origin) {
      actions.push(`<button class="btn ghost small" data-act="open-origin">${esc(t("action.open_origin"))}</button>`);
    }
    actions.push(`<button class="btn danger small" data-act="delete">${esc(t("action.delete"))}</button>`);
    const detailPairs = [
      [t("task.d_save_dir"), task.save_dir || "—"],
      [t("task.d_created"), fmtDate(task.created_at) || "—"],
      [t("task.d_quality"), `${task.quality || "—"} / ${task.codec || "—"}`],
    ];
    if (task.audio_only) detailPairs.push([t("task.d_audio"), task.audio_format || "—"]);
    if (task.collection_name) detailPairs.push([t("task.d_collection"), task.collection_name]);
    if (task.season_title) detailPairs.push([t("task.d_season"), task.season_title]);
    const detailsHtml = detailPairs.map(([label, value], idx) => `
      <dt>${esc(label)}</dt>
      <dd>${idx === 0 && task.save_dir
        ? `${esc(value)} <button class="mini-btn" data-act="copy-path" title="${esc(t("action.copy_path"))}">${ICON_COPY}</button>`
        : esc(value)}</dd>`).join("");
    return `
    <div class="task" data-id="${esc(task.id)}">
      <div class="task-top">
        ${cover}
        <div class="task-main">
          <div class="task-title">${esc(task.title)} ${statusBadge(task.status)}</div>
          <div class="task-sub">
            <a href="https://space.bilibili.com/${task.up_mid}" target="_blank">${esc(task.up_name)}</a>
            ${task.audio_only ? `<span class="sep">·</span><span>${esc(t("dialog.audio_only"))}</span>` : ""}
            <span class="sep">·</span><span>${esc(t("task.rows", { done, total }))}</span>
          </div>
          <div class="progress ${barCls}"><i style="width:${pct}%"></i></div>
          <div class="task-stats">
            <span>${esc(fmtBytes(task.done_bytes + task.active_bytes))}</span>
            <span class="sep">·</span><span>${pct}%</span>
            ${task.speed ? `<span class="sep">·</span><span>${esc(fmtSpeed(task.speed) + "/s")}</span>` : ""}
            ${etaStr ? `<span class="sep">·</span><span>${esc(etaStr)}</span>` : ""}
          </div>
          <div class="task-actions">${actions.join("")}</div>
        </div>
        <button class="chevron${expanded ? " open" : ""}" data-act="toggle-details" aria-label="${esc(t("task.details"))}" title="${esc(t("task.details"))}">${ICON_CHEVRON}</button>
      </div>
      <div class="task-details${expanded ? " open" : ""}">
        <div class="details-inner"><dl class="detail-grid">${detailsHtml}</dl></div>
      </div>
    </div>`;
  }).join("");
  $$("#task-list .task").forEach((el) => {
    const id = el.dataset.id;
    el.querySelectorAll("[data-act]").forEach((btn) => {
      btn.onclick = () => taskAction(id, btn.dataset.act, btn);
    });
  });
}

let confirmResolve = null;

function askConfirm(msg, opts) {
  const withFiles = !!(opts && opts.files);
  return new Promise((resolve) => {
    const dlg = $("#dlg-confirm");
    const chk = $("#confirm-files");
    $("#confirm-msg").textContent = msg;
    $("#confirm-files-wrap").classList.toggle("hidden", !withFiles);
    chk.checked = false;
    confirmResolve = (val) => {
      confirmResolve = null;
      dlg.close();
      resolve(val);
    };
    dlg.onclose = () => {
      if (confirmResolve) confirmResolve(false);
    };
    $("#btn-confirm-ok").onclick = () => confirmResolve && confirmResolve(chk.checked ? "files" : true);
    $("#btn-confirm-cancel").onclick = () => confirmResolve && confirmResolve(false);
    dlg.showModal();
  });
}

async function taskAction(id, act, btn) {
  const task = S.tasks.find((x) => x.id === id);
  try {
    if (act === "pause") { await api("POST", `/api/tasks/${id}/pause`); toast(t("toast.paused")); }
    else if (act === "resume") { await api("POST", `/api/tasks/${id}/resume`); $("#risk-banner").classList.add("hidden"); toast(t("toast.resumed")); }
    else if (act === "retry") { await api("POST", `/api/tasks/${id}/retry`); toast(t("toast.retried")); }
    else if (act === "edit") { openEditDialog(id); return; }
    else if (act === "toggle-details") {
      const card = btn.closest(".task");
      const det = card.querySelector(".task-details");
      const chev = card.querySelector(".chevron");
      if (S.expanded.has(id)) {
        S.expanded.delete(id);
        det.classList.remove("open");
        chev.classList.remove("open");
      } else {
        S.expanded.add(id);
        det.classList.add("open");
        chev.classList.add("open");
      }
      return;
    }
    else if (act === "copy-path") {
      const ok = await copyText(task.save_dir || "");
      toast(ok ? t("toast.copied") : t("toast.copy_failed"), !ok);
      return;
    }
    else if (act === "open-origin") {
      openExternal(originUrl(task));
      return;
    }
    else if (act === "delete") {
      const choice = await askConfirm(t("action.confirm_delete"), { files: true });
      if (!choice) return;
      await api("DELETE", `/api/tasks/${id}${choice === "files" ? "?with_files=1" : ""}`);
      toast(t("toast.deleted"));
    } else if (act === "rows") { openRows(id); return; }
    else if (act === "open-dir") { revealPath(task.save_dir, false); return; }
    refreshTasks();
  } catch (e) {
    toast(t("common.error", { reason: e.message }), true);
  }
}

async function revealPath(path, select) {
  try {
    await api("GET", `/api/reveal?path=${encodeURIComponent(path)}${select ? "&select=1" : ""}`);
  } catch (e) {
    if (e.message === "path not found") {
      toast(t("toast.reveal_failed"), true);
    } else {
      toast(t("common.error", { reason: e.message }), true);
    }
  }
}

async function openRows(taskId) {
  S.rowsTaskId = taskId;
  S.lastRowsSig = "";
  // 标题带上任务名，否则多个任务的文件弹窗看起来一模一样
  const task = S.tasks.find((x) => x.id === taskId);
  const head = $("#dlg-rows-title");
  head.textContent = task
    ? `${t("row.title")} · ${task.title}`
    : t("row.title");
  head.title = task ? task.title : "";
  await refreshRows();
  $("#dlg-rows").showModal();
  // 打开期间 1s 拉一次行状态：形状没变就只改 data-mark 元素，不重建 DOM（不打断按钮悬停）
  if (S.rowsTimer) clearInterval(S.rowsTimer);
  S.rowsTimer = setInterval(() => {
    if ($("#dlg-rows").open) refreshRows();
    else if (S.rowsTimer) { clearInterval(S.rowsTimer); S.rowsTimer = null; }
  }, 1000);
}

async function refreshRows() {
  try {
    const data = await api("GET", `/api/tasks/${S.rowsTaskId}/targets`);
    const sig = JSON.stringify(data.targets);
    if (sig === S.lastRowsSig) return;
    const rowsEl = $("#rows-list");
    const sameShape = rowsEl.children.length === data.targets.length
      && data.targets.length > 0
      && data.targets.every((row) => {
        const el = rowsEl.querySelector(`[data-row-id="${row.id}"]`);
        return el && el.dataset.status === row.status
          && el.dataset.hasPath === (row.file_path ? "1" : "0");
      });
    if (sameShape) {
      updateRowsInPlace(data.targets);
    } else {
      buildRows(data.targets);
    }
    S.lastRowsSig = sig;
  } catch (e) { /* 任务被删除等场景：静默 */ }
}

function rowPct(row) {
  // done 行的 total_size 是音视频流总和，与成品文件大小不一致，直接视为 100%
  if (row.status === "done") return 100;
  const total = row.total_size || row.file_size || 0;
  const done = row.bytes_done || 0;
  return total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
}

function buildRows(targets) {
  const rowsEl = $("#rows-list");
  rowsEl.innerHTML = targets.map((row) => `
    <div class="row-item" data-row-id="${row.id}" data-status="${esc(row.status)}" data-has-path="${row.file_path ? "1" : "0"}">
      <span class="mark-status">${statusBadge(row.status)}</span>
      <span class="row-name" title="${esc(row.file_path || "")}">
        ${esc(row.part && row.part !== row.title ? row.part : row.title)}
      </span>
      <div class="row-progress ${row.status === "done" ? "done" : row.status === "failed" ? "failed" : ""}">
        <i class="mark-progress" style="width:${rowPct(row)}%"></i>
      </div>
      <span class="row-size mark-bytes">${esc(fmtBytes(row.bytes_done || row.file_size || 0))}</span>
      <span class="row-size mark-speed">${row.speed ? esc(fmtSpeed(row.speed)) + "/s" : ""}</span>
      ${row.status === "failed" ? `<button class="btn ghost small" data-retry="${row.id}">${esc(t("action.retry"))}</button>` : ""}
      ${row.file_path ? `<button class="btn ghost small" data-copy="${esc(row.file_path)}">${esc(t("action.copy_path"))}</button>` : ""}
      ${row.file_path ? `<button class="btn ghost small" data-reveal="${esc(row.file_path)}">${esc(t("action.reveal"))}</button>` : ""}
      ${row.bvid ? `<button class="btn ghost small" data-video="${esc(row.bvid)}" data-page="${row.page_no || 1}">${esc(t("action.open_origin"))}</button>` : ""}
      ${row.error ? `<span class="row-error" title="${esc(row.error)}">!</span>` : ""}
    </div>`).join("");
  bindRowButtons();
}

function updateRowsInPlace(targets) {
  const rowsEl = $("#rows-list");
  targets.forEach((row) => {
    const el = rowsEl.querySelector(`[data-row-id="${row.id}"]`);
    if (!el) return;
    el.querySelector(".mark-progress").style.width = rowPct(row) + "%";
    el.querySelector(".mark-bytes").textContent = fmtBytes(row.bytes_done || row.file_size || 0);
    el.querySelector(".mark-speed").textContent = row.speed ? fmtSpeed(row.speed) + "/s" : "";
  });
}

function bindRowButtons() {
  const rowsEl = $("#rows-list");
  rowsEl.querySelectorAll("[data-retry]").forEach((btn) => {
    btn.onclick = async () => {
      await api("POST", `/api/targets/${btn.dataset.retry}/retry`);
      S.lastRowsSig = "";
      refreshRows();
    };
  });
  rowsEl.querySelectorAll("[data-reveal]").forEach((btn) => {
    btn.onclick = () => revealPath(btn.dataset.reveal, true);
  });
  rowsEl.querySelectorAll("[data-copy]").forEach((btn) => {
    btn.onclick = async () => {
      const ok = await copyText(btn.dataset.copy);
      toast(ok ? t("toast.copied") : t("toast.copy_failed"), !ok);
    };
  });
  rowsEl.querySelectorAll("[data-video]").forEach((btn) => {
    btn.onclick = () => {
      const page = parseInt(btn.dataset.page, 10) || 1;
      const url = `https://www.bilibili.com/video/${btn.dataset.video}` + (page > 1 ? `?p=${page}` : "");
      openExternal(url);
    };
  });
}

let previewTimer = null;

async function initClipMonitor() {
  try {
    const data = await api("GET", "/api/clipboard/monitor");
    S.clipMonitor = !!data.enabled;
  } catch (e) {
    S.clipMonitor = false;
  }
  updateClipButton();
}

function updateClipButton() {
  const btn = $("#btn-clip");
  btn.classList.toggle("active", S.clipMonitor);
  btn.setAttribute("aria-pressed", S.clipMonitor ? "true" : "false");
  btn.title = t(S.clipMonitor ? "clipboard.monitor_on_tip" : "clipboard.monitor_off_tip");
}

async function toggleClipMonitor() {
  try {
    const data = await api("POST", "/api/clipboard/monitor", { enabled: !S.clipMonitor });
    S.clipMonitor = !!data.enabled;
    updateClipButton();
    toast(t(S.clipMonitor ? "clipboard.monitor_on" : "clipboard.monitor_off"));
  } catch (e) {
    toast(t("common.error", { reason: e.message }), true);
  }
}

function openNewDialog(prefillUrl) {
  const q = $("#in-quality");
  q.innerHTML = `<option value="max">${esc(t("dialog.quality_max"))}</option>` +
    S.qualityOptions.map((v) => `<option value="${v}">${esc(t("quality." + v))}</option>`).join("");
  q.value = S.settings.preferred_quality || "max";
  if (q.selectedIndex < 0) q.value = "max";
  $("#in-url").value = prefillUrl || "";
  S.newDirBase = S.settings.save_dir || "";
  $("#in-save-dir").value = S.newDirBase;
  $("#in-save-dir").dispatchEvent(new Event("input"));
  $("#in-audio-format").value = S.settings.audio_format || "m4a";
  $("#in-audio-only").checked = false;
  $("#in-cover").checked = S.settings.cover !== false;
  $("#in-danmaku").checked = S.settings.danmaku !== false;
  $("#in-subtitle").checked = S.settings.subtitle !== false;
  S.preview = null;
  S.previewUrl = "";
  hidePreview();
  $("#dlg-new").showModal();
  $("#in-url").focus();
  if (prefillUrl) doPreview();
}

function hidePreview() {
  $("#preview-area").classList.add("hidden");
  $("#preview-meta").innerHTML = "";
  $("#preview-items").innerHTML = "";
}

function schedulePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(doPreview, 700);
}

async function doPreview() {
  clearTimeout(previewTimer);
  const url = $("#in-url").value.trim();
  if (!url) { S.preview = null; S.previewUrl = ""; hidePreview(); return; }
  if (S.preview && S.previewUrl === url) return;
  try {
    const data = await api("POST", "/api/preview", { url });
    if ($("#in-url").value.trim() !== url) return;
    S.preview = data;
    S.previewUrl = url;
    renderPreview();
  } catch (e) {
    S.preview = null;
    S.previewUrl = "";
    hidePreview();
  }
}

function renderPreview() {
  const p = S.preview;
  if (!p) return;
  const area = $("#preview-area");
  if (p.kind === "favlist" || p.kind === "space" || p.kind === "unknown") {
    hidePreview();
    return;
  }
  const meta = $("#preview-meta");
  meta.innerHTML = `
    ${p.cover ? `<img class="preview-cover" src="${esc(p.cover)}" onerror="this.style.display='none'">` : ""}
    <div class="preview-info">
      <div class="preview-title">${esc(p.title)}</div>
      <div class="preview-sub">${esc(p.up_name || "")}${p.duration ? " · " + esc(fmtDuration(p.duration)) : ""}</div>
    </div>`;
  const items = $("#preview-items");
  if (p.multi && p.items && p.items.length > 1) {
    $("#preview-selectbar").classList.remove("hidden");
    items.innerHTML = p.items.map((it) => `
      <label class="pick-item">
        <input type="checkbox" data-key="${esc(it.key)}" checked>
        <span class="pick-name">${esc(it.label)}</span>
        <span class="pick-sub">${it.duration ? esc(fmtDuration(it.duration)) : ""}</span>
      </label>`).join("");
    if (p.kind === "video" && p.default_page > 0) {
      items.querySelectorAll("input[data-key]").forEach((cb) => {
        cb.checked = Number(cb.dataset.key) === p.default_page;
      });
    }
  } else {
    $("#preview-selectbar").classList.add("hidden");
    items.innerHTML = "";
  }
  updatePreviewCount();
  applySavePath();
  area.classList.remove("hidden");
}

function setPreviewChecks(on) {
  $$("#preview-items input[data-key]").forEach((cb) => { cb.checked = on; });
  updatePreviewCount();
}

function updatePreviewCount() {
  const boxes = $$("#preview-items input[data-key]");
  const checked = boxes.filter((cb) => cb.checked).length;
  $("#preview-count").textContent = t("sources.selected", { n: checked, total: boxes.length });
}

function checkedPreviewKeys() {
  return $$("#preview-items input[data-key]").filter((cb) => cb.checked)
    .map((cb) => cb.dataset.key);
}

async function submitNewTask() {
  const url = $("#in-url").value.trim();
  if (!url) return;
  const options = {
    save_dir: $("#in-save-dir").value.trim() || undefined,
    quality: $("#in-quality").value,
    audio_only: $("#in-audio-only").checked,
    audio_format: $("#in-audio-format").value,
    cover: $("#in-cover").checked,
    danmaku: $("#in-danmaku").checked,
    subtitle: $("#in-subtitle").checked,
    skip_existing: $("#in-skip-existing").checked,
  };
  const selected = S.preview && S.previewUrl === url ? checkedPreviewKeys() : [];
  const btn = $("#btn-enqueue");
  btn.disabled = true;
  try {
    const result = await api("POST", "/api/enqueue", { url, options, selected });
    let msg;
    if (result.added === 0 && result.skipped > 0) {
      msg = t("toast.all_skipped", { n: result.skipped });
    } else if (result.skipped > 0) {
      msg = t("toast.task_added_skipped", { added: result.added, dup: result.duplicate, skipped: result.skipped });
    } else {
      msg = result.merged
        ? t("toast.task_merged")
        : t("toast.task_added", { added: result.added, dup: result.duplicate });
    }
    toast(msg);
    $("#dlg-new").close();
    refreshTasks();
  } catch (e) {
    toast(t("common.error", { reason: e.message }), true);
  } finally {
    btn.disabled = false;
  }
}

function fmtDuration(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  const mm = String(m).padStart(2, "0");
  const ss = String(s).padStart(2, "0");
  return h ? `${h}:${mm}:${ss}` : `${m}:${ss}`;
}

let editingTaskId = null;
let namingPreviewTimer = null;

function effectiveNamingTemplate(kind) {
  const key = {
    video: "naming_video",
    collection: "naming_collection",
    bangumi: "naming_bangumi",
  }[kind];
  return (key && S.settings[key]) || S.settings.naming_video || "";
}

async function updateEditNamingPreview() {
  const input = $("#ed-naming");
  const out = $("#ed-naming-preview");
  const task = S.tasks.find((x) => x.id === editingTaskId);
  const tpl = input.value.trim() || effectiveNamingTemplate(task ? task.kind : "video");
  try {
    const r = await api("POST", "/api/naming/preview", { template: tpl });
    if (out) out.textContent = r.preview || "\u00a0";
  } catch (e) {
    if (out) out.textContent = t("common.error", { reason: e.message });
  }
}

function openEditDialog(taskId) {
  const task = S.tasks.find((x) => x.id === taskId);
  if (!task) return;
  editingTaskId = taskId;
  const q = $("#ed-quality");
  q.innerHTML = `<option value="max">${esc(t("dialog.quality_max"))}</option>` +
    S.qualityOptions.map((v) => `<option value="${v}">${esc(t("quality." + v))}</option>`).join("");
  q.value = String(task.quality || "max");
  if (q.selectedIndex < 0) q.value = "max";
  $("#ed-title").value = task.title || "";
  const dir = $("#ed-save-dir");
  dir.value = task.save_dir || "";
  dir.dispatchEvent(new Event("input"));
  $("#ed-naming").value = task.naming_template || effectiveNamingTemplate(task.kind);
  $("#ed-codec").value = ["avc", "hevc", "av1"].includes(task.codec) ? task.codec : "avc";
  $("#ed-audio-format").value = ["m4a", "mp3"].includes(task.audio_format) ? task.audio_format : "m4a";
  $("#ed-audio-only").checked = !!task.audio_only;
  $("#ed-cover").checked = task.attach_cover !== false;
  $("#ed-danmaku").checked = task.attach_danmaku !== false;
  $("#ed-subtitle").checked = task.attach_subtitle !== false;
  const doneCount = (task.counts && task.counts.done) || 0;
  const hint = $("#ed-files-stay");
  hint.classList.toggle("hidden", doneCount === 0);
  hint.textContent = t("edit.files_stay", { n: doneCount });
  updateEditNamingPreview();
  $("#dlg-edit").showModal();
}

async function submitEdit() {
  if (!editingTaskId) return;
  const task = S.tasks.find((x) => x.id === editingTaskId);
  const btn = $("#btn-edit-save");
  btn.disabled = true;
  try {
    const naming = $("#ed-naming").value;
    await api("PATCH", `/api/tasks/${editingTaskId}`, {
      title: $("#ed-title").value.trim(),
      save_dir: $("#ed-save-dir").value.trim(),
      // identical to the effective template -> keep "follow settings"
      naming_template: naming.trim() === effectiveNamingTemplate(task ? task.kind : "video") ? "" : naming,
      quality: $("#ed-quality").value,
      codec: $("#ed-codec").value,
      audio_only: $("#ed-audio-only").checked,
      audio_format: $("#ed-audio-format").value,
      attach_cover: $("#ed-cover").checked,
      attach_danmaku: $("#ed-danmaku").checked,
      attach_subtitle: $("#ed-subtitle").checked,
    });
    toast(t("toast.task_updated"));
    $("#dlg-edit").close();
    refreshTasks();
  } catch (e) {
    toast(t("common.error", { reason: e.message }), true);
  } finally {
    btn.disabled = false;
  }
}

function bindDiskInfo(inputEl, outEl) {
  let handle = null;
  const update = async () => {
    try {
      const r = await api("GET", "/api/disk?path=" + encodeURIComponent(inputEl.value.trim()));
      outEl.textContent = t("settings.disk_free", { size: fmtBytes(r.free) });
    } catch (e) {
      outEl.textContent = "";
    }
  };
  inputEl.addEventListener("input", () => {
    if (handle) clearTimeout(handle);
    handle = setTimeout(update, 300);
  });
  update();
}

function previewVars(p) {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  const vars = {
    date: "" + d.getFullYear() + pad(d.getMonth() + 1) + pad(d.getDate()),
    page: 1,
    ep_index: 1,
  };
  const first = p.items && p.items[0];
  if (p.kind === "video") {
    vars.up = p.up_name || "";
    vars.title = p.title || "";
    vars.part = (first && first.label) || p.title || "";
    vars.bvid = p.bvid || "";
  } else if (p.kind === "collection") {
    vars.up = p.up_name || "";
    vars.collection = p.title || "";
    vars.title = (first && first.label) || p.title || "";
    vars.part = vars.title;
    vars.bvid = first ? String(first.key) : "";
  } else if (p.kind === "bangumi") {
    vars.season = p.title || "";
    vars.ep_title = (first && first.label) || p.title || "";
    vars.ep = first ? Number(first.key) || "" : "";
  }
  return vars;
}

function setSaveDir(value) {
  const input = $("#in-save-dir");
  input.value = value;
  input.dispatchEvent(new Event("input"));
}

function renderDirChips() {
  const el = $("#dir-chips");
  const base = String(S.newDirBase || "").replace(/\\+$/, "");
  const val = String($("#in-save-dir").value || "").replace(/\\+$/, "");
  const bp = base.split("\\");
  const vp = val.split("\\");
  let segs = [];
  if (bp.length && vp.length > bp.length &&
      vp.slice(0, bp.length).join("\\").toLowerCase() === base.toLowerCase()) {
    segs = vp.slice(bp.length)
      .map((name, i) => ({ name, i: i + bp.length }))
      .filter((s) => s.name);
  }
  el.innerHTML = segs.map((s) => `
    <span class="dir-chip" data-i="${s.i}" title="${esc(s.name)}">
      <span class="dir-chip-name">${esc(s.name)}</span>
      <button class="dir-chip-x" title="${esc(t("action.delete"))}">&times;</button>
    </span>`).join("");
  el.classList.toggle("hidden", !segs.length);
  el.querySelectorAll(".dir-chip-x").forEach((btn) => {
    btn.onclick = () => {
      const i = Number(btn.parentElement.dataset.i);
      const parts = String($("#in-save-dir").value || "").replace(/\\+$/, "").split("\\");
      parts.splice(i, 1);
      setSaveDir(parts.join("\\"));
    };
  });
}

async function applySavePath() {
  const p = S.preview;
  if (!p || (p.kind !== "video" && p.kind !== "collection" && p.kind !== "bangumi")) return;
  const url = S.previewUrl;
  try {
    const r = await api("POST", "/api/naming/preview", {
      kind: p.kind,
      vars: previewVars(p),
      save_dir: String(S.newDirBase || ""),
    });
    if (S.previewUrl === url && r.dir) setSaveDir(r.dir);
  } catch (e) {
    /* keep current dir */
  }
}

let sourceTab = "fav";

function openSources() {
  sourceTab = "fav";
  S.fav = { folders: [], folderId: 0, pn: 1, total: 0, bvids: [] };
  S.uploads = { mid: 0, pn: 1, total: 0, bvids: [] };
  $("#fav-folders").innerHTML = "";
  $("#fav-items").innerHTML = "";
  $("#uploads-items").innerHTML = "";
  $("#fav-all-row").classList.add("hidden");
  $("#uploads-all-row").classList.add("hidden");
  $("#in-mid").value = "";
  $("#sources-count").textContent = "";
  switchSourceTab("fav");
  $("#dlg-sources").showModal();
  loadFavFolders();
}

function switchSourceTab(tab) {
  sourceTab = tab;
  $$("#sources-tabs .tab").forEach((el) =>
    el.classList.toggle("active", el.dataset.tab === tab));
  $("#sources-fav").classList.toggle("hidden", tab !== "fav");
  $("#sources-uploads").classList.toggle("hidden", tab !== "uploads");
  updateSourcesCount();
}

async function loadFavFolders() {
  const hint = $("#fav-hint");
  if (!S.auth || !S.auth.logged_in) {
    hint.textContent = t("sources.fav_login_required");
    hint.classList.remove("hidden");
    return;
  }
  hint.classList.add("hidden");
  try {
    const data = await api("GET", "/api/fav/folders");
    S.fav.folders = data.folders || [];
    renderFavFolders();
    if (S.fav.folders.length) loadFavItems(S.fav.folders[0].id);
  } catch (e) {
    hint.textContent = t("common.error", { reason: e.message });
    hint.classList.remove("hidden");
  }
}

function renderFavFolders() {
  const el = $("#fav-folders");
  el.innerHTML = S.fav.folders.map((f) =>
    `<button class="chip ${f.id === S.fav.folderId ? "active" : ""}" data-fid="${f.id}">${esc(f.title)} (${f.media_count})</button>`).join("");
  el.querySelectorAll(".chip").forEach((chip) => {
    chip.onclick = () => loadFavItems(Number(chip.dataset.fid));
  });
}

async function loadFavItems(folderId) {
  S.fav.folderId = folderId;
  S.fav.pn = 1;
  S.fav.total = 0;
  renderFavFolders();
  $("#fav-items").innerHTML = `<div class="meta">${esc(t("common.loading"))}</div>`;
  try {
    const data = await api("GET", `/api/fav/list?media_id=${folderId}&pn=1`);
    S.fav.total = data.total || 0;
    S.fav.pn = 1;
    renderPickList($("#fav-items"), (data.items || []).map((it) => ({
      key: it.bvid,
      label: it.title,
      sub: `${it.upper_name || ""} · ${fmtDuration(it.duration)}`,
      disabled: it.kind !== 2,
    })), S.fav.pn, S.fav.total, loadMoreFav);
    updateSourcesCount();
  } catch (e) {
    $("#fav-items").innerHTML = `<div class="meta">${esc(t("common.error", { reason: e.message }))}</div>`;
    updateSourcesCount();
  }
}

async function loadMoreFav() {
  S.fav.pn += 1;
  try {
    const data = await api("GET", `/api/fav/list?media_id=${S.fav.folderId}&pn=${S.fav.pn}`);
    appendPickList($("#fav-items"), (data.items || []).map((it) => ({
      key: it.bvid,
      label: it.title,
      sub: `${it.upper_name || ""} · ${fmtDuration(it.duration)}`,
      disabled: it.kind !== 2,
    })), S.fav.pn, S.fav.total, loadMoreFav);
    updateSourcesCount();
  } catch (e) {
    toast(t("common.error", { reason: e.message }), true);
  }
}

async function loadUploads(reset) {
  const mid = Number($("#in-mid").value.trim());
  if (!mid) { toast(t("sources.mid_required"), true); return; }
  if (reset === 0 || !S.uploads.mid || S.uploads.mid !== mid) {
    S.uploads.mid = mid;
    S.uploads.pn = 1;
    S.uploads.total = 0;
  }
  const first = S.uploads.pn === 1;
  const el = $("#uploads-items");
  if (first) el.innerHTML = `<div class="meta">${esc(t("common.loading"))}</div>`;
  try {
    const data = await api("GET", `/api/uploads?mid=${mid}&pn=${S.uploads.pn}`);
    S.uploads.total = data.total || 0;
    const items = (data.items || []).map((it) => ({
      key: it.bvid,
      label: it.title,
      sub: `${it.length || ""}${it.created ? " · " + new Date(it.created * 1000).toISOString().slice(0, 10) : ""}`,
    }));
    if (first) {
      renderPickList(el, items, S.uploads.pn, S.uploads.total, loadMoreUploads);
    } else {
      appendPickList(el, items, S.uploads.pn, S.uploads.total, loadMoreUploads);
    }
    updateSourcesCount();
  } catch (e) {
    el.innerHTML = `<div class="meta">${esc(t("common.error", { reason: e.message }))}</div>`;
    updateSourcesCount();
  }
}

async function loadMoreUploads() {
  S.uploads.pn += 1;
  await loadUploads(-1);
}

function renderPickList(el, items, pn, total, moreFn) {
  el.innerHTML = items.map((it) => `
    <label class="pick-item ${it.disabled ? "disabled" : ""}">
      <input type="checkbox" data-key="${esc(it.key)}" ${it.disabled ? "disabled" : "checked"}>
      <span class="pick-name">${esc(it.label)}</span>
      <span class="pick-sub">${esc(it.sub || "")}</span>
    </label>`).join("");
  bindPickMore(el, pn, total, moreFn);
  updateSourcesCount();
}

function appendPickList(el, items, pn, total, moreFn) {
  const more = el.querySelector(".pick-more");
  if (more) more.remove();
  el.insertAdjacentHTML("beforeend", items.map((it) => `
    <label class="pick-item ${it.disabled ? "disabled" : ""}">
      <input type="checkbox" data-key="${esc(it.key)}" ${it.disabled ? "disabled" : "checked"}>
      <span class="pick-name">${esc(it.label)}</span>
      <span class="pick-sub">${esc(it.sub || "")}</span>
    </label>`).join(""));
  bindPickMore(el, pn, total, moreFn);
  updateSourcesCount();
}

function bindPickMore(el, pn, total, moreFn) {
  const loaded = el.querySelectorAll(".pick-item").length;
  const more = el.querySelector(".pick-more");
  if (more) more.remove();
  if (loaded < total) {
    const btn = document.createElement("button");
    btn.className = "btn ghost small pick-more";
    btn.textContent = t("sources.load_more", { loaded, total });
    btn.onclick = moreFn;
    el.appendChild(btn);
  } else if (!loaded) {
    el.innerHTML = `<div class="meta">${esc(t("sources.empty"))}</div>`;
  }
}

function sourcesBoxes() {
  const el = sourceTab === "fav" ? $("#fav-items") : $("#uploads-items");
  return [...el.querySelectorAll("input[data-key]")].filter((cb) => !cb.disabled);
}

function sourcesCheckedBvids() {
  return sourcesBoxes().filter((cb) => cb.checked).map((cb) => cb.dataset.key);
}

function updateSourcesCount() {
  const boxes = sourcesBoxes();
  const n = boxes.filter((cb) => cb.checked).length;
  $("#sources-count").textContent = n ? t("sources.selected", { n, total: boxes.length }) : "";
  const isFav = sourceTab === "fav";
  const all = $(isFav ? "#fav-all" : "#uploads-all");
  const row = $(isFav ? "#fav-all-row" : "#uploads-all-row");
  if (all && row) {
    row.classList.toggle("hidden", !boxes.length);
    all.checked = boxes.length > 0 && n === boxes.length;
    all.indeterminate = n > 0 && n < boxes.length;
  }
}

function bindPickAll(boxSel, listSel) {
  const box = $(boxSel);
  let wasIndet = false;
  // Chrome clears `indeterminate` in pre-click activation, before the click
  // event runs - capture the intent earlier so partial -> click -> select all.
  const note = () => { wasIndet = box.indeterminate; };
  box.addEventListener("pointerdown", note);
  box.addEventListener("keydown", note);
  box.addEventListener("change", () => {
    const target = wasIndet ? true : box.checked;
    $$(listSel + " input[data-key]").forEach((cb) => {
      if (!cb.disabled) cb.checked = target;
    });
    box.checked = target;
    updateSourcesCount();
  });
}

async function enqueueSelected() {
  const bvids = sourcesCheckedBvids();
  if (!bvids.length) { toast(t("sources.none_selected"), true); return; }
  const btn = $("#btn-enqueue-selected");
  btn.disabled = true;
  try {
    const r = await api("POST", "/api/enqueue-videos", {
      bvids,
      options: {
        save_dir: S.settings.save_dir || undefined,
        quality: S.settings.preferred_quality,
      },
    });
    toast(t("toast.videos_enqueued", { n: r.count }));
    $("#dlg-sources").close();
    refreshTasks();
  } catch (e) {
    toast(t("common.error", { reason: e.message }), true);
  } finally {
    btn.disabled = false;
  }
}

const SETTINGS_TABS = ["general", "download", "naming", "attach", "advanced"];

function openSettings() {
  const tabsEl = $("#settings-tabs");
  tabsEl.innerHTML = SETTINGS_TABS.map((k) =>
    `<div class="tab" data-tab="${k}">${esc(t("settings." + k))}</div>`).join("");
  const pagesEl = $("#settings-pages");
  const s = S.settings;
  const check = (key) => s[key] ? "checked" : "";
  pagesEl.innerHTML = `
    <div class="settings-page" data-page="general">
      <label><span>${esc(t("settings.save_dir"))}</span><input class="input" data-key="save_dir" value="${esc(s.save_dir)}"></label>
      <div class="disk-info" id="settings-disk"></div>
      <label><span>${esc(t("settings.language"))}</span>
        <select class="input" data-key="language"><option value="zh_CN">简体中文</option></select>
      </label>
    </div>
    <div class="settings-page hidden" data-page="download">
      <label><span>${esc(t("settings.concurrency"))}</span><input type="number" min="1" max="10" class="input" data-key="concurrency" value="${s.concurrency}"></label>
      <label><span>${esc(t("settings.connections"))}</span><input type="number" min="1" max="8" class="input" data-key="connections_per_file" value="${s.connections_per_file}"></label>
      <label><span>${esc(t("settings.retries"))}</span><input type="number" min="1" max="10" class="input" data-key="retries" value="${s.retries}"></label>
      <label><span>${esc(t("settings.quality"))}</span>
        <select class="input" data-key="preferred_quality">
          <option value="max">${esc(t("dialog.quality_max"))}</option>
          ${S.qualityOptions.map((v) => `<option value="${v}" ${s.preferred_quality === String(v) ? "selected" : ""}>${esc(t("quality." + v))}</option>`).join("")}
        </select>
      </label>
      <label><span>${esc(t("settings.codec"))}</span>
        <select class="input" data-key="video_codec">
          ${["avc", "hevc", "av1"].map((v) => `<option value="${v}" ${s.video_codec === v ? "selected" : ""}>${v.toUpperCase()}</option>`).join("")}
        </select>
      </label>
      <label><span>${esc(t("settings.audio_track"))}</span>
        <select class="input" data-key="audio_track">
          <option value="best" ${s.audio_track === "best" ? "selected" : ""}>${esc(t("settings.audio_track_best"))}</option>
          <option value="dolby" ${s.audio_track === "dolby" ? "selected" : ""}>${esc(t("settings.audio_track_dolby"))}</option>
        </select>
      </label>
    </div>
    <div class="settings-page hidden" data-page="naming">
      <div class="meta">${esc(t("settings.naming_vars"))}</div>
      ${["naming_video", "naming_collection", "naming_bangumi"].map((k) => `
      <label><span>${esc(t("settings." + k))}</span><input class="input" data-key="${k}" value="${esc(s[k])}"></label>
      <div class="tpl-preview" data-preview="${k}"></div>`).join("")}
    </div>
    <div class="settings-page hidden" data-page="attach">
      <label class="check"><input type="checkbox" data-key="cover" ${check("cover")}>${esc(t("settings.cover"))}</label>
      <label class="check"><input type="checkbox" data-key="danmaku" ${check("danmaku")}>${esc(t("settings.danmaku"))}</label>
      <label class="check"><input type="checkbox" data-key="keep_danmaku_xml" ${check("keep_danmaku_xml")}>${esc(t("settings.keep_xml"))}</label>
      <label class="check"><input type="checkbox" data-key="subtitle" ${check("subtitle")}>${esc(t("settings.subtitle"))}</label>
      <label><span>${esc(t("settings.audio_format"))}</span>
        <select class="input" data-key="audio_format">
          <option value="m4a" ${s.audio_format === "m4a" ? "selected" : ""}>m4a</option>
          <option value="mp3" ${s.audio_format === "mp3" ? "selected" : ""}>mp3</option>
        </select>
      </label>
    </div>
    <div class="settings-page hidden" data-page="advanced">
      <label><span>${esc(t("settings.proxy"))}</span><input class="input" data-key="proxy" value="${esc(s.proxy)}" placeholder="http://127.0.0.1:7890"></label>
      <label><span>${esc(t("settings.ffmpeg"))}</span><input class="input" data-key="ffmpeg_path" value="${esc(s.ffmpeg_path)}"></label>
      <label><span>${esc(t("settings.throttle"))}</span><input type="number" min="100" max="5000" class="input" data-key="api_throttle_ms" value="${s.api_throttle_ms}"></label>
      <label class="check"><input type="checkbox" data-key="check_updates" ${check("check_updates")}>${esc(t("settings.check_updates"))}</label>
      <div class="conn-row">
        <button class="btn ghost" id="btn-test-conn">${esc(t("settings.test_connection"))}</button>
        <span class="disk-info" id="conn-result"></span>
      </div>
    </div>`;
  tabsEl.querySelectorAll(".tab").forEach((tab) => {
    tab.onclick = () => {
      tabsEl.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
      tab.classList.add("active");
      pagesEl.querySelectorAll(".settings-page").forEach((p) =>
        p.classList.toggle("hidden", p.dataset.page !== tab.dataset.tab));
    };
  });
  pagesEl.querySelectorAll('input[data-key^="naming_"]').forEach((input) => {
    const out = pagesEl.querySelector(`[data-preview="${input.dataset.key}"]`);
    let handle = null;
    const update = async () => {
      try {
        const r = await api("POST", "/api/naming/preview", { template: input.value });
        if (out) out.textContent = r.preview || "\u00a0";
      } catch (e) {
        if (out) out.textContent = t("common.error", { reason: e.message });
      }
    };
    input.addEventListener("input", () => {
      if (handle) clearTimeout(handle);
      handle = setTimeout(update, 250);
    });
    update();
  });
  const testBtn = pagesEl.querySelector("#btn-test-conn");
  if (testBtn) {
    testBtn.onclick = async () => {
      const out = pagesEl.querySelector("#conn-result");
      testBtn.disabled = true;
      if (out) out.textContent = t("common.loading");
      try {
        const r = await api("POST", "/api/test-connection");
        if (out) out.textContent = r.ok
          ? t("settings.conn_ok", { ms: r.latency_ms })
          : t("settings.conn_fail", { reason: r.reason || "" });
      } catch (e) {
        if (out) out.textContent = t("settings.conn_fail", { reason: e.message });
      } finally {
        testBtn.disabled = false;
      }
    };
  }
  const saveDirInput = pagesEl.querySelector('input[data-key="save_dir"]');
  const diskOut = pagesEl.querySelector("#settings-disk");
  if (saveDirInput && diskOut) bindDiskInfo(saveDirInput, diskOut);
  tabsEl.querySelector(".tab").classList.add("active");
  $("#dlg-settings").showModal();
}

async function saveSettings() {
  const pagesEl = $("#settings-pages");
  const patch = {};
  pagesEl.querySelectorAll("[data-key]").forEach((el) => {
    const key = el.dataset.key;
    if (el.type === "checkbox") patch[key] = el.checked;
    else if (el.type === "number") patch[key] = parseInt(el.value || "0", 10);
    else patch[key] = el.value;
  });
  try {
    S.settings = await api("PATCH", "/api/settings", patch);
    toast(t("toast.settings_saved"));
    $("#dlg-settings").close();
  } catch (e) {
    toast(t("common.error", { reason: e.message }), true);
  }
}

let qrPollHandle = null;

function openLogin() {
  $("#qr-box").innerHTML = `<div style="color:#888;font-size:12px">...</div>`;
  $("#qr-status").textContent = t("login.waiting");
  $("#in-cookie").value = "";
  $("#dlg-login").showModal();
  startQrLogin();
  $("#dlg-login").addEventListener("close", () => {
    if (qrPollHandle) { clearTimeout(qrPollHandle); qrPollHandle = null; }
  }, { once: true });
}

async function startQrLogin() {
  try {
    const start = await api("POST", "/api/auth/qr/start");
    const blob = await (await fetch("/api/auth/qr/image", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: start.url }),
    })).blob();
    $("#qr-box").innerHTML = "";
    const img = document.createElement("img");
    img.src = URL.createObjectURL(blob);
    $("#qr-box").appendChild(img);
    pollQr(start.qrcode_key);
  } catch (e) {
    $("#qr-status").textContent = t("login.failed", { reason: e.message });
  }
}

function pollQr(key) {
  if (qrPollHandle) clearTimeout(qrPollHandle);
  qrPollHandle = setTimeout(async () => {
    try {
      const r = await api("GET", `/api/auth/qr/poll?qrcode_key=${encodeURIComponent(key)}`);
      if (r.status === "success") {
        $("#qr-status").textContent = t("login.success", { name: r.uname });
        setTimeout(() => $("#dlg-login").close(), 900);
        refreshAuth();
        return;
      }
      if (r.status === "expired") {
        $("#qr-status").textContent = t("login.failed", { reason: t("status.failed") });
        startQrLogin();
        return;
      }
      if (r.status === "scanned") $("#qr-status").textContent = t("login.scanned");
      else $("#qr-status").textContent = t("login.waiting");
      pollQr(key);
    } catch (e) {
      $("#qr-status").textContent = t("login.failed", { reason: e.message });
    }
  }, 1800);
}

async function importCookie() {
  const cookie = $("#in-cookie").value.trim();
  if (!cookie) return;
  try {
    const r = await api("POST", "/api/auth/cookie", { cookie });
    toast(t("login.success", { name: r.uname }));
    $("#dlg-login").close();
    refreshAuth();
  } catch (e) {
    toast(t("login.failed", { reason: e.message }), true);
  }
}

document.addEventListener("DOMContentLoaded", init);
