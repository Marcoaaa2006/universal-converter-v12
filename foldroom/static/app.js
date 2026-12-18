// 合頁 Foldroom 本機原型（v0.3.1-draft：設計優化版）
// 設計概念：由「傾過」變成「有成果」。聊天係草稿，成果板係要交收嘅嘢；房間有限期。
// 注意：畫面隱藏按鈕只係為咗易用；真正權限全部由伺服器判斷（核心機制冇改）。
// 所有用戶輸入都用 textContent 顯示，唔會當 HTML 執行。
"use strict";

const COLS = [
  { key: "idea", label: "構思", hint: "諗法、未拍板" },
  { key: "todo", label: "待辦", hint: "有人跟、有限期" },
  { key: "decided", label: "已定", hint: "拍板，可以交收" },
];
const COL = Object.fromEntries(COLS.map(c => [c.key, c]));
const FIELDS = ["title", "why", "column", "assignee", "due", "link_url"];
const FIELD_LABEL = { title: "決定／成果", why: "點解重要", column: "欄位", assignee: "負責人", due: "限期", link_url: "外部文件連結" };
const POLL_MS = 2000;

const app = document.getElementById("app");
const S = {                       // 每個瀏覽器分頁各自一個身份（sessionStorage）
  token: sessionStorage.getItem("fr_token"),
  me: JSON.parse(sessionStorage.getItem("fr_me") || "null"),
  timer: null, room: null, messages: [], lastId: 0, cards: [], cardSig: "", pending: new Map(),
  editing: null, conflictMine: null, requests: [], invites: [], tab: "chat", ui: null,
};

// ---------- 小工具 ----------
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") e.className = v;
    // 網頁安全規則（CSP）唔准行內 style 屬性，所以逐項經 CSSOM 設定（呢個係容許嘅）
    else if (k === "style") for (const decl of String(v).split(";")) {
      const i = decl.indexOf(":"); if (i > 0) e.style.setProperty(decl.slice(0, i).trim(), decl.slice(i + 1).trim());
    }
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) {
    if (k === null || k === undefined || k === false) continue;
    e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return e;
}
const $ = id => document.getElementById(id);
function toast(msg, isError) {
  const t = $("toast");
  t.textContent = msg; t.className = "toast" + (isError ? " error" : ""); t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => { t.hidden = true; }, 3600);
}
const nowSec = () => Math.floor(Date.now() / 1000);
function fmtTime(sec) {
  return new Date(sec * 1000).toLocaleString("zh-HK", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
function fmtClock(sec) {
  const d = new Date(sec * 1000), t = new Date();
  const same = d.toDateString() === t.toDateString();
  return d.toLocaleString("zh-HK", same ? { hour: "2-digit", minute: "2-digit" }
    : { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
// 房間仲有幾耐：限時係產品嘅核心，所以處處用「剩幾耐」而唔係日期
function timeLeft(expiresAt) {
  const s = expiresAt - nowSec();
  if (s <= 0) return { text: "已鎖房", cls: "locked" };
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.max(1, Math.floor((s % 3600) / 60));
  const text = d ? "剩 " + d + " 日" + (h ? " " + h + " 小時" : "") : h ? "剩 " + h + " 小時" + (m ? " " + m + " 分" : "") : "剩 " + m + " 分鐘";
  return { text, cls: s < 6 * 3600 ? "soon" : "" };
}
function dueInfo(due) {
  if (!due) return null;
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const [y, mo, d] = due.split("-").map(Number);
  const diff = Math.round((new Date(y, mo - 1, d) - today) / 86400000);
  const label = mo + "月" + d + "日";
  if (diff < 0) return { text: label + "・過咗 " + (-diff) + " 日", cls: "overdue" };
  if (diff === 0) return { text: label + "・今日", cls: "soon" };
  if (diff <= 2) return { text: label + "・" + diff + " 日後", cls: "soon" };
  return { text: label, cls: "" };
}
function shortName(name) { return (name || "").replace(/（測試）|\(測試\)/g, "").trim() || name; }
function avatar(name, id, small) {
  const n = shortName(name);
  const ch = Array.from(n.replace(/^阿/, ""))[0] || "?";
  return el("span", { class: "avatar" + (small ? " sm" : ""), style: "--h:" + ((id * 67) % 360), "aria-hidden": "true" }, ch.toUpperCase());
}
function newClientId() {
  const a = new Uint8Array(9); crypto.getRandomValues(a);
  return "c" + Array.from(a, b => b.toString(16).padStart(2, "0")).join("");
}
async function api(method, path, body) {
  const headers = { "Content-Type": "application/json" };
  if (S.token) headers.Authorization = "Bearer " + S.token;
  let res;
  try {
    res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  } catch (e) {
    const err = new Error("連唔到本機伺服器（係咪已經關咗？）"); err.status = 0; throw err;
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401) logout(true);
    const err = new Error(data.message || ("出錯（" + res.status + "）"));
    err.status = res.status; err.data = data; throw err;
  }
  return data;
}
function stopPolling() { clearInterval(S.timer); S.timer = null; }
function logout(silent) {
  sessionStorage.removeItem("fr_token"); sessionStorage.removeItem("fr_me");
  S.token = null; S.me = null; stopPolling();
  if (!silent) location.hash = "#/";
  route();
}
function renderWho() {
  const w = $("whoami"); w.replaceChildren();
  if (S.me) w.append(avatar(S.me.display_name, S.me.id, true),
    el("span", { class: "name", title: "目前測試身份" }, S.me.display_name),
    el("button", { class: "btn quiet small", onclick: () => logout() }, "轉身份"));
}
function closeDialogs() { for (const d of document.querySelectorAll("dialog[open]")) d.close(); }

// ---------- 路由 ----------
function route() {
  stopPolling(); closeDialogs(); renderWho(); S.ui = null;
  const h = location.hash || "#/";
  if (!S.token) return viewLogin();
  let m;
  if ((m = h.match(/^#\/join\/([\w-]+)$/))) return viewJoin(m[1]);
  if ((m = h.match(/^#\/room\/([\w-]+)$/))) return viewRoom(m[1]);
  return viewLobby();
}
window.addEventListener("hashchange", route);

// ---------- 假登入 ----------
function viewLogin() {
  const input = el("input", { maxlength: 30, placeholder: "例如：阿Cat（測試）", autocomplete: "off" });
  async function go(name) {
    try {
      const r = await api("POST", "/api/login", { display_name: name });
      S.token = r.token; S.me = r.user;
      sessionStorage.setItem("fr_token", r.token); sessionStorage.setItem("fr_me", JSON.stringify(r.user));
      route();
    } catch (e) { toast(e.message, true); }
  }
  const ids = [["阿明（測試）", "扮房主", 1], ["阿Bea（測試）", "扮組員", 2], ["外人（測試）", "扮冇權限嘅人", 3]];
  app.replaceChildren(el("section", { class: "panel narrow hero" },
    el("h1", {}, "今次你係邊個？"),
    el("p", { class: "lead" }, "揀一個測試身份就可以開始。唔使密碼、唔收真名或電郵。"),
    el("div", { class: "id-grid" }, ids.map(([n, role, id]) =>
      el("button", { class: "id-card", onclick: () => go(n) }, avatar(n, id), el("b", {}, shortName(n)), el("small", {}, role)))),
    el("div", { class: "or" }, "或者自訂名稱"),
    el("form", { class: "inline-form", onsubmit: e => { e.preventDefault(); go(input.value); } },
      el("label", { class: "field compact" }, "顯示名稱", input), el("button", { class: "btn", type: "submit" }, "用呢個名入")),
    el("p", { class: "callout info small", style: "margin-top:18px" },
      "每個瀏覽器分頁係一個獨立身份：開兩個分頁就可以扮兩個人。呢個係本機假登入，真正驗證登入要等 Marco 揀服務。")));
}

// ---------- 大堂 ----------
async function viewLobby() {
  const title = el("input", { maxlength: 60, required: true, placeholder: "例如：市場學小組報告（假資料）" });
  const hours = el("select", {}, [[24, "1 日"], [72, "3 日"], [168, "7 日"], [336, "14 日"]]
    .map(([v, t]) => el("option", { value: v, selected: v === 72 }, t)));
  const list = el("div", {}, el("p", { class: "muted small" }, "載入中…"));
  app.replaceChildren(el("div", { class: "lobby" },
    el("div", { class: "stack" },
      el("section", { class: "panel hero" },
        el("h1", {}, "傾完，要有成果。"),
        el("p", { class: "lead" }, "為短期合作而設嘅限時房：邀請組員、聊天，將重要嘅一句變成成果卡，到期就鎖房。"),
        el("ol", { class: "steps" },
          el("li", {}, el("b", {}, "開房同邀請"), "限時連結，房主批准先入得，最多 10 人。"),
          el("li", {}, el("b", {}, "聊天變成果"), "重要訊息撳「＋成果」，寫低負責人、限期、文件。"),
          el("li", {}, el("b", {}, "整理同交收"), "構思 → 待辦 → 已定；到期鎖房，原訊息唔會被改。"))),
      el("section", { class: "panel" }, el("h2", {}, "我有份嘅房"), list)),
    el("aside", { class: "stack" },
      el("section", { class: "panel" }, el("h2", {}, "開新房"),
        el("form", { onsubmit: async e => {
          e.preventDefault();
          try {
            const r = await api("POST", "/api/rooms", { title: title.value, hours: Number(hours.value) });
            location.hash = "#/room/" + r.id;
          } catch (err) { toast(err.message, true); }
        } },
          el("label", { class: "field" }, "房名（任務名）", title),
          el("label", { class: "field" }, "幾耐之後自動鎖房", hours),
          el("p", { class: "muted small", style: "margin:10px 0 14px" }, "每房上限 10 人。預設時限只係原型設定，正式數值待 Marco 決定。"),
          el("button", { class: "btn", type: "submit", style: "width:100%" }, "開房"))),
      el("section", { class: "panel" }, el("h2", {}, "收到邀請連結？"),
        el("p", { class: "muted small", style: "margin-top:6px" }, "喺瀏覽器網址列貼上連結打開，就會去到申請頁。")))));
  try {
    const r = await api("GET", "/api/rooms");
    if (!r.rooms.length) {
      list.replaceChildren(el("div", { class: "empty" }, el("b", {}, "暫時未有房"), "喺右邊開第一間，或者用組長畀你嘅邀請連結加入。"));
      return;
    }
    const live = r.rooms.filter(x => !x.expired), done = r.rooms.filter(x => x.expired);
    list.replaceChildren(el("div", { class: "room-list" }, [...live, ...done].map(room => {
      const left = timeLeft(room.expires_at);
      return el("a", { class: "room-item" + (room.expired ? " is-locked" : ""), href: "#/room/" + room.id },
        el("span", { class: "t" }, room.title),
        el("span", { class: "pill " + left.cls }, room.expired ? "🔒 已鎖房" : "⏳ " + left.text),
        el("span", { class: "sub" }, room.member_count + "/" + room.max_members + " 人",
          room.is_owner ? "・你係房主" : "・組員", room.expired ? "" : "・" + fmtTime(room.expires_at) + " 鎖房"));
    })));
  } catch (e) { toast(e.message, true); }
}

// ---------- 申請加入 ----------
async function viewJoin(token) {
  const box = el("section", { class: "panel narrow" }, el("p", { class: "muted" }, "檢查邀請中…"));
  app.replaceChildren(box);
  const steps = (n) => el("ol", { class: "progress-steps", "aria-label": "加入步驟" },
    ["申請加入", "等房主批准", "入房"].map((t, i) => el("li", { class: i < n ? "done" : i === n ? "now" : "" }, t)));
  async function refresh() {
    let info;
    try { info = await api("GET", "/api/invite/" + token); }
    catch (e) {
      stopPolling();
      box.replaceChildren(el("h1", {}, "加入唔到"), el("p", { class: "callout warn", style: "margin-top:12px" }, e.message),
        el("p", { class: "muted small", style: "margin-top:12px" }, "請叫房主重新發一條邀請連結畀你。"),
        el("p", { style: "margin-top:16px" }, el("a", { class: "btn quiet", href: "#/" }, "返大堂")));
      return;
    }
    if (info.is_member) { location.hash = "#/room/" + info.room_id; return; }
    const pending = info.my_request === "pending";
    const kids = [el("p", { class: "muted small" }, "你收到一個邀請"), el("h1", {}, info.room_title), steps(pending ? 1 : 0)];
    if (pending) kids.push(el("p", { class: "callout info" }, "⏳ 已送出申請。房主批准之後，呢頁會自動帶你入房。"));
    else {
      if (info.my_request === "rejected") kids.push(el("p", { class: "callout warn" }, "上次申請被房主拒絕。"));
      if (info.my_request === "cancelled") kids.push(el("p", { class: "callout warn" }, "上次申請已作廢（房主撤銷咗嗰條連結）。"));
      if (info.full) kids.push(el("p", { class: "callout warn" }, "房間已滿 10 人，暫時加入唔到。"));
      kids.push(el("p", { class: "muted small", style: "margin:10px 0 14px" },
        "連結只可以提交申請。房主批准之前，你只會見到房名，見唔到聊天或成果。房主唔會見到你嘅電郵或電話。"),
      el("button", { class: "btn", style: "width:100%", disabled: info.full, onclick: async () => {
        try { await api("POST", "/api/invite/" + token + "/request"); refresh(); }
        catch (e) { toast(e.message, true); refresh(); }
      } }, "申請加入"));
    }
    box.replaceChildren(...kids);
  }
  await refresh();
  S.timer = setInterval(refresh, 2500);
}

// ---------- 房間 ----------
async function viewRoom(rid) {
  Object.assign(S, { room: null, messages: [], lastId: 0, cards: [], cardSig: "", pending: new Map(), requests: [], invites: [] });
  const ui = S.ui = { rid };
  ui.bar = el("div", { class: "room-bar" });
  ui.alerts = el("div");
  ui.handover = el("div", { class: "handover", "aria-live": "polite" });
  ui.log = el("div", { class: "chat-log", id: "chatLog", role: "log", "aria-label": "聊天訊息" });
  ui.input = el("input", { maxlength: 2000, placeholder: "打字…（假資料）", autocomplete: "off", "aria-label": "訊息" });
  ui.sendBtn = el("button", { class: "btn", type: "submit" }, "傳送");
  ui.board = el("div", { class: "board" }, COLS.map(c => el("section", { class: "column " + c.key, "data-col": c.key, "aria-label": c.label },
    el("div", { class: "col-head" }, el("h3", {}, c.label), el("span", { class: "hint" }, c.hint), el("span", { class: "count" }, "0")),
    el("div", { class: "cards" }))));
  ui.tabChat = el("button", { role: "tab", onclick: () => setTab("chat") }, "聊天");
  ui.tabBoard = el("button", { role: "tab", onclick: () => setTab("board") }, "成果板");
  ui.grid = el("div", { class: "room-grid" },
    el("section", { class: "panel chat-pane" },
      el("div", { class: "pane-head" }, el("h2", {}, "聊天"), el("span", { class: "muted small" }, "重要嘅一句 → ＋成果")),
      ui.log,
      el("form", { class: "composer", onsubmit: e => { e.preventDefault(); sendMsg(); } }, ui.input, ui.sendBtn)),
    el("section", { class: "panel board-pane" },
      el("div", { class: "pane-head", style: "padding:0;border:0" }, el("h2", {}, "成果板"),
        el("span", { class: "muted small" }, "同一條訊息只會有一張卡")),
      ui.board));
  ui.root = el("div", { class: "room" }, ui.bar, ui.alerts, ui.handover, el("div", { class: "tabs", role: "tablist" }, ui.tabChat, ui.tabBoard), ui.grid);
  app.replaceChildren(ui.root);
  setTab(S.tab);
  renderMessages(); renderBoard();
  const tick = async () => {
    if (S.ui !== ui) return;
    try { await Promise.all([loadRoom(rid), loadMessages(rid), loadCards(rid)]); }
    catch (e) {
      if (e.status === 404 && S.ui === ui) {
        stopPolling(); closeDialogs();
        app.replaceChildren(el("section", { class: "panel narrow" }, el("h1", {}, "入唔到呢間房"),
          el("p", { class: "callout warn", style: "margin-top:12px" }, e.message),
          el("p", { class: "muted small", style: "margin-top:12px" }, "你可能未獲批准、已經退出或被移除。"),
          el("p", { style: "margin-top:16px" }, el("a", { class: "btn quiet", href: "#/" }, "返大堂"))));
      }
    }
  };
  await tick();
  S.timer = setInterval(tick, POLL_MS);
}
function setTab(tab) {
  S.tab = tab;
  if (!S.ui) return;
  S.ui.grid.dataset.tab = tab;
  S.ui.tabChat.setAttribute("aria-selected", String(tab === "chat"));
  S.ui.tabBoard.setAttribute("aria-selected", String(tab === "board"));
  if (tab === "chat") S.ui.log.scrollTop = S.ui.log.scrollHeight;
}

async function loadRoom(rid) {
  const room = await api("GET", "/api/rooms/" + rid);
  const lockChanged = !S.room || S.room.expired !== room.expired;
  S.room = room;
  if (room.is_owner) {
    const [inv, req] = await Promise.all([api("GET", "/api/rooms/" + rid + "/invites"), api("GET", "/api/rooms/" + rid + "/requests")]);
    S.invites = inv.invites; S.requests = req.requests;
  }
  renderRoomBar();
  if ($("manageDrawer").open) renderManage();
  if (lockChanged) { renderMessages(); renderBoard(); }
}
function renderRoomBar() {
  const { room, ui } = { room: S.room, ui: S.ui };
  const left = timeLeft(room.expires_at);
  const shown = room.members.slice(0, 5);
  ui.root.classList.toggle("is-locked", room.expired);
  ui.bar.replaceChildren(
    el("a", { class: "back", href: "#/", "aria-label": "返大堂" }, "←"),
    el("div", { class: "titles" }, el("h1", {}, room.title),
      el("div", { class: "room-meta" },
        el("span", { class: "pill " + left.cls, title: "鎖房時間：" + fmtTime(room.expires_at) }, room.expired ? "🔒 已鎖房" : "⏳ " + left.text),
        el("span", { class: "avatars", title: room.members.map(m => m.display_name).join("、") },
          shown.map(m => avatar(m.display_name, m.user_id, true)),
          room.members.length > shown.length ? el("span", { class: "avatar sm more" }, "+" + (room.members.length - shown.length)) : null),
        el("span", {}, room.member_count + "/" + room.max_members + " 人"),
        room.is_owner ? el("span", {}, "・你係房主") : null)),
    el("div", { class: "room-actions" },
      room.is_owner
        ? el("button", { class: "btn quiet", onclick: openManage }, "邀請及管理",
          S.requests.length ? el("span", { class: "count hot", "aria-label": S.requests.length + " 個待批申請" }, S.requests.length) : null)
        : el("button", { class: "btn quiet small", onclick: leaveRoom }, "退出房間")));
  const alerts = [];
  if (room.expired) alerts.push(el("p", { class: "callout warn alert-bar" },
    "🔒 呢間房已鎖：唔可以再傳訊息、加卡或改卡，只可以睇。到期後保留幾耐、可唔可以匯出，待 Marco 決定（W6）。"));
  else if (room.is_owner && S.requests.length) alerts.push(el("div", { class: "callout info alert-bar" },
    el("span", {}, "👋 " + S.requests.map(r => r.display_name).join("、") + " 申請加入"),
    el("button", { class: "btn small", onclick: openManage }, "去批准")));
  ui.alerts.replaceChildren(...alerts);
  ui.input.disabled = ui.sendBtn.disabled = room.expired;
  ui.input.placeholder = room.expired ? "已鎖房，唔可以再傳訊息" : "打字…（假資料）";
  $("memberList").replaceChildren(...room.members.map(m => el("option", { value: m.display_name })));
}
async function leaveRoom() {
  if (!confirm("確定退出？退出後要重新申請先入得返。")) return;
  try { await api("POST", "/api/rooms/" + S.ui.rid + "/leave"); location.hash = "#/"; } catch (e) { toast(e.message, true); }
}

// ---------- 房主管理（抽屜） ----------
function openManage() { renderManage(); const d = $("manageDrawer"); if (!d.open) d.showModal(); }
$("manageClose").addEventListener("click", () => $("manageDrawer").close());
async function ownerAct(fn) {
  try { await fn(); await loadRoom(S.ui.rid); } catch (e) { toast(e.message, true); }
}
function renderManage() {
  const { room } = S; if (!room || !S.ui) return;
  const base = "/api/rooms/" + S.ui.rid;
  $("reqCount").textContent = S.requests.length;
  $("reqCount").className = "count" + (S.requests.length ? " hot" : "");
  $("reqList").replaceChildren(...(S.requests.length ? S.requests.map(r => el("li", {},
    avatar(r.display_name, r.user_id, true), el("span", { class: "grow" }, el("b", {}, r.display_name), el("br"), el("span", { class: "muted small" }, fmtClock(r.created_at) + " 申請")),
    el("button", { class: "btn small", disabled: room.expired, onclick: () => ownerAct(() => api("POST", base + "/requests/" + r.id + "/approve")) }, "批准"),
    el("button", { class: "btn quiet small", onclick: () => ownerAct(() => api("POST", base + "/requests/" + r.id + "/reject")) }, "拒絕")))
    : [el("li", { class: "none" }, "暫時冇人申請。")]));
  $("inviteCreate").disabled = room.expired;
  const statusText = { active: "有效", revoked: "已撤銷", expired: "已過期" };
  $("inviteList").replaceChildren(...(S.invites.length ? S.invites.map(i => el("li", {},
    el("span", { class: "grow" }, el("span", { class: "status " + i.status }, statusText[i.status]),
      i.status === "active" ? el("span", { class: "muted small" }, "　至 " + fmtTime(i.expires_at)) : null,
      el("div", { class: "invite-link" }, linkFor(i.token))),
    i.status === "active" ? el("button", { class: "btn quiet small", onclick: () => copyLink(i.token) }, "複製") : null,
    i.status === "active" ? el("button", { class: "btn quiet small", onclick: () => ownerAct(() => api("POST", base + "/invites/" + i.id + "/revoke")) }, "撤銷") : null))
    : [el("li", { class: "none" }, "未有連結。")]));
  $("memCount").textContent = room.member_count + "/" + room.max_members;
  $("memberRows").replaceChildren(...room.members.map(m => el("li", {},
    avatar(m.display_name, m.user_id, true), el("span", { class: "grow" }, m.display_name, m.role === "owner" ? el("span", { class: "muted small" }, "（房主）") : null),
    m.role === "owner" ? null : el("button", { class: "btn quiet small", onclick: () => ownerAct(async () => {
      if (confirm("移除 " + m.display_name + "？佢會即刻睇唔到房。")) await api("POST", base + "/members/" + m.user_id + "/remove");
    }) }, "移除"))));
  $("lockNow").disabled = room.expired;
}
$("inviteCreate").addEventListener("click", () => ownerAct(async () => {
  const r = await api("POST", "/api/rooms/" + S.ui.rid + "/invites", { hours: Number($("inviteHours").value) });
  copyLink(r.token);
}));
$("lockNow").addEventListener("click", () => ownerAct(async () => {
  if (confirm("立即鎖房？鎖咗之後所有人都唔可以再改（原型冇得解鎖）。")) {
    await api("POST", "/api/rooms/" + S.ui.rid + "/lock");
    $("manageDrawer").close();
  }
}));
function linkFor(token) { return location.origin + "/#/join/" + token; }
async function copyLink(token) {
  try { await navigator.clipboard.writeText(linkFor(token)); toast("已複製邀請連結。喺另一個分頁貼上打開就得。"); }
  catch (e) { toast("自動複製唔到，請手動選取連結文字複製。", true); }
}

// ---------- 交收進度 ----------
// 根據 01：一份好嘅成果要有「決定、負責人、外部文件」。呢度只係提示，唔會擋住任何操作。
function renderHandover() {
  const ui = S.ui; if (!ui) return;
  const n = { idea: 0, todo: 0, decided: 0 };
  for (const c of S.cards) n[c.column]++;
  const total = S.cards.length;
  const noOwner = S.cards.filter(c => c.column !== "idea" && !c.assignee).length;
  const noDoc = S.cards.filter(c => c.column === "decided" && !c.link_url).length;
  let next;
  if (!total) next = el("span", { class: "next" }, "第一步：喺聊天將重要嘅一句撳「＋成果」");
  else if (noOwner) next = el("span", { class: "next nudge" }, noOwner + " 張待辦／已定卡未有負責人");
  else if (!n.decided) next = el("span", { class: "next" }, "未有「已定」：拍板咗嘅就移去已定");
  else if (noDoc) next = el("span", { class: "next" }, noDoc + " 張已定卡未連外部文件（可選）");
  else next = el("span", { class: "next good" }, "✓ 已定嘅成果都有負責人同文件");
  ui.handover.replaceChildren(
    el("b", {}, "交收進度"),
    el("span", { class: "meter", role: "img", "aria-label": "構思 " + n.idea + "、待辦 " + n.todo + "、已定 " + n.decided },
      COLS.map(c => total ? el("span", { class: c.key, style: "width:" + (n[c.key] / total * 100) + "%" }) : null)),
    el("span", { class: "tally" }, COLS.map(c => el("span", {}, c.label + " ", el("b", {}, n[c.key])))),
    next);
  ui.tabBoard.textContent = "成果板（" + total + "）";
}

// ---------- 聊天 ----------
async function loadMessages(rid) {
  const r = await api("GET", "/api/rooms/" + rid + "/messages?after=" + S.lastId);
  if (!r.messages.length) return;
  for (const m of r.messages) { S.messages.push(m); S.lastId = Math.max(S.lastId, m.id); S.pending.delete(m.client_msg_id); }
  renderMessages();
}
function renderMessages() {
  const ui = S.ui; if (!ui) return;
  const log = ui.log;
  const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
  const cardByMsg = new Map(S.cards.filter(c => c.source).map(c => [c.source.message_id, c]));
  const locked = S.room && S.room.expired;
  const items = [];
  let prev = null;
  for (const m of S.messages) {
    const card = cardByMsg.get(m.id);
    const mine = S.me && m.user_id === S.me.id;
    const cont = prev && prev.user_id === m.user_id && m.created_at - prev.created_at < 300;
    items.push(el("div", { class: "msg" + (mine ? " mine" : "") + (cont ? " cont" : "") + (card ? " has-card" : ""), id: "msg-" + m.id },
      cont ? null : el("div", { class: "msg-head" }, mine ? null : avatar(m.display_name, m.user_id, true),
        el("b", {}, mine ? "你" : m.display_name), el("span", {}, fmtClock(m.created_at))),
      el("div", { class: "bubble" }, m.body),
      el("div", { class: "msg-actions" }, card
        ? el("button", { class: "chip is-card", onclick: () => openCard(card.id, true), title: "打開同一張成果卡", "aria-label": "打開成果卡（" + COL[card.column].label + "）" }, "▣ 已成卡・" + COL[card.column].label)
        : el("button", { class: "chip", disabled: locked, onclick: () => addCard(m.id), "aria-label": "加入成果" }, "＋成果"))));
    prev = m;
  }
  for (const [cid, p] of S.pending) {
    items.push(el("div", { class: "msg mine " + (p.failed ? "failed" : "pending") },
      el("div", { class: "bubble" }, p.body),
      el("div", { class: "state" }, p.failed ? "⚠ 未送到" : "傳送中…",
        p.failed ? el("button", { class: "chip", onclick: () => trySend(cid) }, "重試") : null)));
  }
  if (!items.length) items.push(el("div", { class: "chat-empty" }, el("b", {}, "未有訊息"), el("br"),
    "講低第一個決定，例如「引言由阿Bea寫，週四前交」，再撳「＋成果」收落成果板。"));
  log.replaceChildren(...items);
  if (atBottom) log.scrollTop = log.scrollHeight;
}
function sendMsg() {
  const body = S.ui.input.value.trim();
  if (!body) return;
  const cid = newClientId();          // 重試時用返同一個編號，伺服器唔會重複存
  S.pending.set(cid, { body, failed: false });
  S.ui.input.value = "";
  renderMessages(); S.ui.log.scrollTop = S.ui.log.scrollHeight;
  trySend(cid);
}
async function trySend(cid) {
  const p = S.pending.get(cid); if (!p || !S.ui) return;
  p.failed = false; renderMessages();
  try {
    await api("POST", "/api/rooms/" + S.ui.rid + "/messages", { client_msg_id: cid, body: p.body });
    await loadMessages(S.ui.rid);
  } catch (e) {
    if (e.status === 0 || e.status >= 500 || e.status === 429) p.failed = true;
    else S.pending.delete(cid);
    toast(e.message, true); renderMessages();
  }
}

// ---------- 成果板 ----------
async function loadCards(rid) {
  const r = await api("GET", "/api/rooms/" + rid + "/cards");
  const sig = JSON.stringify(r.cards.map(c => [c.id, c.version]));
  S.cards = r.cards;
  if (sig !== S.cardSig) { S.cardSig = sig; renderBoard(); renderMessages(); }
}
function renderBoard() {
  const ui = S.ui; if (!ui) return;
  const locked = S.room && S.room.expired;
  for (const c of COLS) {
    const colEl = ui.board.querySelector('[data-col="' + c.key + '"]');
    const cards = S.cards.filter(x => x.column === c.key);
    colEl.querySelector(".count").textContent = cards.length;
    colEl.querySelector(".cards").replaceChildren(...(cards.length ? cards.map(card => cardEl(card, locked))
      : [el("p", { class: "col-empty" }, c.key === "idea" ? "喺聊天撳「＋成果」，新卡會放喺呢度" : c.key === "todo" ? "有人跟、有限期嘅事移嚟呢度" : "拍板咗、可以交收嘅成果")]));
  }
  renderHandover();
}
function cardEl(card, locked) {
  const idx = COLS.findIndex(x => x.key === card.column);
  const due = dueInfo(card.due);
  const needOwner = card.column !== "idea" && !card.assignee;
  return el("article", { class: "card", id: "card-" + card.id, "aria-label": "成果卡：" + card.title },
    el("button", { class: "card-title", onclick: () => openCard(card.id) }, card.title),
    card.why ? el("p", { class: "why" }, card.why) : null,
    el("div", { class: "facts" },
      card.assignee ? el("span", { class: "fact" }, "👤 負責：" + card.assignee)
        : el("span", { class: "fact" + (needOwner ? " missing" : "") }, needOwner ? "👤 未有負責人" : "👤 負責：未定"),
      due ? el("span", { class: "fact " + due.cls }, "📅 " + due.text) : null,
      card.link_url ? el("a", { class: "fact kind", href: card.link_url, target: "_blank", rel: "noopener noreferrer", title: "喺原平台打開（唔會改分享權限）" }, card.link_kind + " ↗") : null),
    el("div", { class: "card-foot" },
      card.source ? el("button", { class: "link-btn src", onclick: () => jumpToMessage(card.source.message_id), title: "睇返原訊息" },
        "來源：" + shortName(card.source.display_name)) : el("span", { class: "src" }),
      el("button", { class: "icon-btn", disabled: locked || idx === 0, "aria-label": "移去" + (idx > 0 ? COLS[idx - 1].label : ""), title: idx > 0 ? "移去" + COLS[idx - 1].label : "", onclick: () => moveCard(card, COLS[idx - 1].key) }, "◀"),
      el("button", { class: "icon-btn", "aria-label": "編輯", title: "編輯", onclick: () => openCard(card.id) }, "✎"),
      el("button", { class: "icon-btn", disabled: locked || idx === 2, "aria-label": "移去" + (idx < 2 ? COLS[idx + 1].label : ""), title: idx < 2 ? "移去" + COLS[idx + 1].label : "", onclick: () => moveCard(card, COLS[idx + 1].key) }, "▶")));
}
function flash(id) {
  const n = $(id); if (!n) return;
  n.scrollIntoView({ behavior: "smooth", block: "center" });
  const target = n.querySelector(".bubble") || n;
  target.classList.remove("flash"); void target.offsetWidth; target.classList.add("flash");
}
function jumpToMessage(messageId) { $("cardDialog").close(); setTab("chat"); setTimeout(() => flash("msg-" + messageId), 60); }
async function addCard(messageId) {
  try {
    const r = await api("POST", "/api/rooms/" + S.ui.rid + "/cards", { message_id: messageId });
    toast(r.created ? "已加入成果板（構思欄）。補埋負責人同限期？" : "呢條訊息已經有成果卡，幫你打開同一張");
    await loadCards(S.ui.rid); openCard(r.card.id, true);
  } catch (e) { toast(e.message, true); }
}
async function moveCard(card, col) {
  try {
    await api("PATCH", "/api/rooms/" + S.ui.rid + "/cards/" + card.id, { version: card.version, column: col });
    toast("已移去「" + COL[col].label + "」");
  } catch (e) { toast(e.status === 409 ? "有人啱啱改過呢張卡，已更新畫面，請再試一次" : e.message, true); }
  await loadCards(S.ui.rid);
}

// ---------- 成果卡編輯 ----------
const dlg = $("cardDialog");
const form = $("cardForm");
function formValues() { const v = {}; for (const k of FIELDS) v[k] = form.elements[k].value || ""; return v; }
function fillCard(card) {
  S.editing = card;
  $("cardIdLabel").textContent = "ID " + card.id;
  $("cardVersion").textContent = card.version;
  const src = card.source;
  $("cardSource").hidden = !src;
  if (src) {
    $("cardSourceMeta").textContent = shortName(src.display_name) + "・" + fmtTime(src.created_at) + "・原訊息（唔會被改）";
    $("cardSourceBody").textContent = src.body;
    $("cardSourceJump").onclick = () => jumpToMessage(src.message_id);
  }
  for (const k of FIELDS) form.elements[k].value = card[k] || "";
  const locked = S.room && S.room.expired;
  for (const e of form.elements) if (e.name) e.disabled = locked;
  $("cardSave").disabled = locked;
  $("cardSave").textContent = locked ? "已鎖房，只可以睇" : "儲存";
}
async function openCard(cardId, fromChat) {
  try {
    const card = await api("GET", "/api/rooms/" + S.ui.rid + "/cards/" + cardId);
    $("cardConflict").hidden = true; S.conflictMine = null;
    fillCard(card);
    if (fromChat) { const n = $("card-" + card.id); if (n) n.classList.add("flash"); }
    if (!dlg.open) dlg.showModal();
  } catch (e) { toast(e.message, true); }
}
$("cardCancel").addEventListener("click", () => dlg.close());
$("cardReapply").addEventListener("click", () => {
  for (const [k, v] of Object.entries(S.conflictMine || {})) form.elements[k].value = v;
  $("cardConflict").hidden = true;
  toast("已套用你嘅改動，睇清楚再撳儲存");
});
form.addEventListener("submit", async e => {
  e.preventDefault();
  const c = S.editing; if (!c) return;
  const mine = formValues();
  const body = Object.assign({ version: c.version }, mine);
  try {
    await api("PATCH", "/api/rooms/" + S.ui.rid + "/cards/" + c.id, body);
    dlg.close(); toast("已儲存"); await loadCards(S.ui.rid);
  } catch (err) {
    if (err.status === 409 && err.data && err.data.card) {
      // 唔靜靜覆蓋：換成最新版本，同時列出你頭先改過嘅欄位，畀你自己決定要唔要再套用
      const changed = {};
      for (const k of FIELDS) if ((mine[k] || "") !== (c[k] || "")) changed[k] = mine[k];
      fillCard(err.data.card);
      S.conflictMine = changed;
      $("cardConflictText").textContent = "⚠ 有人啱啱改過呢張卡（而家係第 " + err.data.card.version + " 版）。下面已換成最新內容，你嘅改動未儲存。";
      $("cardConflictMine").replaceChildren(...Object.entries(changed).map(([k, v]) =>
        el("li", {}, FIELD_LABEL[k] + "：" + (k === "column" ? COL[v].label : (v || "（清空）")))));
      $("cardReapply").hidden = !Object.keys(changed).length;
      $("cardConflict").hidden = false;
      dlg.querySelector("form").scrollTop = 0;
      await loadCards(S.ui.rid);
    } else toast(err.message, true);
  }
});

route();
