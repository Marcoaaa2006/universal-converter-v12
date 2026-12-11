// 合頁 Foldroom 本機原型（v0.3.0-draft）
// 注意：畫面上隱藏某啲按鈕只係為咗易用；真正權限全部由伺服器判斷。
// 所有用戶輸入都用 textContent 顯示，唔會當 HTML 執行。
"use strict";

const COLS = [["idea", "構思"], ["todo", "待辦"], ["decided", "已定"]];
const app = document.getElementById("app");
const S = {                       // 每個分頁各自一個身份（sessionStorage）
  token: sessionStorage.getItem("fr_token"),
  me: JSON.parse(sessionStorage.getItem("fr_me") || "null"),
  timer: null, room: null, messages: [], lastId: 0, cards: [], pending: new Map(),
  editing: null,
};

// ---------- 小工具 ----------
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) {
    if (k === null || k === undefined || k === false) continue;
    e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return e;
}
function toast(msg, isError) {
  const t = document.getElementById("toast");
  t.textContent = msg; t.className = "toast" + (isError ? " error" : ""); t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => { t.hidden = true; }, 3500);
}
function fmtTime(sec) {
  return new Date(sec * 1000).toLocaleString("zh-HK", { month: "numeric", day: "numeric",
    hour: "2-digit", minute: "2-digit" });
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
  const w = document.getElementById("whoami"); w.replaceChildren();
  if (S.me) w.append("目前身份：", el("b", {}, S.me.display_name),
    el("button", { class: "ghost small", onclick: () => logout() }, "轉身份"));
}

// ---------- 路由 ----------
function route() {
  stopPolling(); renderWho();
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
  const input = el("input", { maxlength: 30, placeholder: "例如：阿明（測試）", required: true });
  async function go(name) {
    try {
      const r = await api("POST", "/api/login", { display_name: name });
      S.token = r.token; S.me = r.user;
      sessionStorage.setItem("fr_token", r.token); sessionStorage.setItem("fr_me", JSON.stringify(r.user));
      route();
    } catch (e) { toast(e.message, true); }
  }
  app.replaceChildren(el("section", { class: "panel narrow" },
    el("h1", {}, "揀一個測試身份"),
    el("p", { class: "muted" }, "呢個係本機假登入，唔使密碼、唔收真名或電郵。每個瀏覽器分頁係一個獨立身份，"
      + "所以可以開兩個分頁扮兩個人。真正驗證登入要等 Marco 揀服務（W3.1／W3.2）。"),
    el("form", { onsubmit: e => { e.preventDefault(); go(input.value); } },
      el("label", {}, "顯示名稱", input), el("button", { type: "submit" }, "用呢個名入")),
    el("p", { class: "muted" }, "快速揀："),
    el("div", { class: "row" }, ["阿明（測試）", "阿Bea（測試）", "外人（測試）"].map(n =>
      el("button", { class: "ghost", onclick: () => go(n) }, n)))));
}

// ---------- 大堂：我的房 + 開房 ----------
async function viewLobby() {
  const title = el("input", { maxlength: 60, required: true, placeholder: "假資料：市場學小組報告" });
  const hours = el("select", {}, [[24, "1 日"], [72, "3 日"], [168, "7 日"], [336, "14 日"]]
    .map(([v, t]) => el("option", { value: v, selected: v === 72 }, t)));
  const list = el("ul", { class: "list" }, el("li", { class: "muted" }, "載入中…"));
  app.replaceChildren(
    el("section", { class: "panel" }, el("h1", {}, "開新房"),
      el("form", { onsubmit: async e => {
        e.preventDefault();
        try {
          const r = await api("POST", "/api/rooms", { title: title.value, hours: Number(hours.value) });
          location.hash = "#/room/" + r.id;
        } catch (err) { toast(err.message, true); }
      } },
        el("div", { class: "row" }, el("label", {}, "房名（任務名）", title), el("label", {}, "房間時限", hours)),
        el("p", { class: "muted" }, "每房最多 10 人。預設時限只係原型設定，正式數值待 Marco 決定。"),
        el("button", { type: "submit" }, "開房"))),
    el("section", { class: "panel" }, el("h2", {}, "我有份嘅房"), list),
    el("section", { class: "panel" }, el("h2", {}, "有邀請連結？"),
      el("p", { class: "muted" }, "將房主畀你嘅連結貼喺瀏覽器網址列打開，就會去到申請頁。")));
  try {
    const r = await api("GET", "/api/rooms");
    list.replaceChildren(...(r.rooms.length ? r.rooms.map(room => el("li", {},
      el("a", { href: "#/room/" + room.id }, room.title),
      el("span", { class: "muted" }, room.member_count + "/" + room.max_members + " 人",
        room.is_owner ? "・房主" : "",
        room.expired ? el("span", { class: "badge locked" }, "已鎖") : "・到期 " + fmtTime(room.expires_at))))
      : [el("li", { class: "muted" }, "暫時未有房。")]));
  } catch (e) { toast(e.message, true); }
}

// ---------- 邀請連結：申請加入 ----------
async function viewJoin(token) {
  const box = el("section", { class: "panel narrow" }, el("p", {}, "檢查邀請中…"));
  app.replaceChildren(box);
  async function refresh() {
    let info;
    try { info = await api("GET", "/api/invite/" + token); }
    catch (e) {
      stopPolling();
      box.replaceChildren(el("h1", {}, "加入唔到"), el("p", {}, e.message),
        el("a", { href: "#/" }, "返大堂"));
      return;
    }
    if (info.is_member) { location.hash = "#/room/" + info.room_id; return; }
    const kids = [el("h1", {}, "申請加入：" + info.room_title),
      el("p", { class: "muted" }, "連結只可以提交申請；房主批准之後先見到房入面嘅內容。")];
    if (info.my_request === "pending") kids.push(el("p", {}, "⏳ 已送出申請，等緊房主批准…（呢頁會自動更新）"));
    else {
      if (info.my_request === "rejected") kids.push(el("p", { class: "conflict" }, "上次申請被拒絕。"));
      if (info.my_request === "cancelled") kids.push(el("p", { class: "conflict" }, "上次申請已作廢（連結被撤銷）。"));
      if (info.full) kids.push(el("p", { class: "conflict" }, "房間已滿 10 人。"));
      kids.push(el("button", { onclick: async () => {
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
  S.room = null; S.messages = []; S.lastId = 0; S.cards = []; S.pending = new Map();
  const head = el("div", { class: "room-head" });
  const banner = el("div", { class: "locked-banner", hidden: true },
    "呢間房已到期鎖上：唔可以再傳訊息、加卡或改卡。到期後保留幾耐、可唔可以匯出，待 Marco 決定（W6）。");
  const owner = el("div");
  const log = el("div", { class: "chat-log", id: "chatLog" });
  const input = el("input", { maxlength: 2000, placeholder: "打字…（假資料）", autocomplete: "off" });
  const sendBtn = el("button", { type: "submit" }, "傳送");
  const form = el("form", { class: "chat-form", onsubmit: e => { e.preventDefault(); sendMsg(rid, input); } }, input, sendBtn);
  const board = el("div", { class: "board" }, COLS.map(([k, label]) =>
    el("div", { class: "column " + k, "data-col": k }, el("h3", {}, label), el("div", { class: "cards" }))));
  app.replaceChildren(head, banner, owner,
    el("div", { class: "room-grid" },
      el("section", { class: "panel chat" }, log, form),
      el("section", { class: "panel" }, el("h2", {}, "成果板"),
        el("p", { class: "muted" }, "喺聊天撳「加入成果」就會變成卡；同一條訊息只會有一張卡。"), board)));
  S.ui = { head, banner, owner, log, input, sendBtn, board, rid };
  const tick = async () => {
    try { await Promise.all([loadRoom(rid), loadMessages(rid), loadCards(rid)]); }
    catch (e) {
      if (e.status === 404) {
        stopPolling();
        app.replaceChildren(el("section", { class: "panel narrow" }, el("h1", {}, "入唔到呢間房"),
          el("p", {}, e.message), el("a", { href: "#/" }, "返大堂")));
      }
    }
  };
  await tick();
  S.timer = setInterval(tick, 2000);
}

async function loadRoom(rid) {
  const room = await api("GET", "/api/rooms/" + rid);
  const lockChanged = !S.room || S.room.expired !== room.expired;
  S.room = room;
  if (lockChanged) { renderMessages(); renderBoard(); }
  const { head, banner, sendBtn, input } = S.ui;
  head.replaceChildren(...[el("a", { href: "#/" }, "← 大堂"), el("h1", {}, room.title),
    el("span", { class: "badge" }, room.member_count + "/" + room.max_members + " 人"),
    room.expired ? el("span", { class: "badge locked" }, "已鎖房") : el("span", { class: "muted" }, "到期：" + fmtTime(room.expires_at)),
    el("span", { class: "spacer" }),
    room.is_owner ? null : el("button", { class: "ghost small", onclick: async () => {
      if (!confirm("確定退出？退出後要重新申請先入得返。")) return;
      try { await api("POST", "/api/rooms/" + rid + "/leave"); location.hash = "#/"; } catch (e) { toast(e.message, true); }
    } }, "退出房間")].filter(Boolean));
  banner.hidden = !room.expired;
  sendBtn.disabled = input.disabled = room.expired;
  const dl = document.getElementById("memberList");
  dl.replaceChildren(...room.members.map(m => el("option", { value: m.display_name })));
  if (room.is_owner) await renderOwnerPanel(rid, room);
  else S.ui.owner.replaceChildren();
}

// 房主面板（只係方便；組員直接打 API 都會被伺服器拒絕）
async function renderOwnerPanel(rid, room) {
  const panel = S.ui.owner;
  const wasOpen = panel.querySelector("details") ? panel.querySelector("details").open : true;
  const [inv, req] = await Promise.all([api("GET", "/api/rooms/" + rid + "/invites"),
    api("GET", "/api/rooms/" + rid + "/requests")]);
  const act = (fn) => async () => { try { await fn(); await loadRoom(rid); } catch (e) { toast(e.message, true); } };
  const hours = el("select", {}, [[1, "1 小時"], [24, "24 小時"], [72, "3 日"], [168, "7 日"]]
    .map(([v, t]) => el("option", { value: v, selected: v === 24 }, t)));
  const statusText = { active: "有效", revoked: "已撤銷", expired: "已過期" };
  const details = el("details", { class: "panel", open: wasOpen },
    el("summary", {}, "房主管理（待批 " + req.requests.length + "）"),
    el("div", { class: "row" },
      el("div", {},
        el("h3", {}, "待批准申請"),
        el("ul", { class: "list" }, req.requests.length ? req.requests.map(r => el("li", {},
          el("span", {}, r.display_name),
          el("span", {},
            el("button", { class: "small", disabled: room.expired, onclick: act(() => api("POST", "/api/rooms/" + rid + "/requests/" + r.id + "/approve")) }, "批准"), " ",
            el("button", { class: "small ghost", onclick: act(() => api("POST", "/api/rooms/" + rid + "/requests/" + r.id + "/reject")) }, "拒絕"))))
          : el("li", { class: "muted" }, "冇"))),
      el("div", {},
        el("h3", {}, "成員"),
        el("ul", { class: "list" }, room.members.map(m => el("li", {},
          el("span", {}, m.display_name, m.role === "owner" ? "（房主）" : ""),
          m.role === "owner" ? null : el("button", { class: "small ghost", onclick: act(async () => {
            if (confirm("移除 " + m.display_name + "？佢會即刻睇唔到房。"))
              await api("POST", "/api/rooms/" + rid + "/members/" + m.user_id + "/remove");
          }) }, "移除")))))),
    el("h3", {}, "邀請連結"),
    el("div", { class: "row" }, el("label", {}, "連結有效時間", hours),
      el("div", {}, el("button", { disabled: room.expired, onclick: act(async () => {
        const r = await api("POST", "/api/rooms/" + rid + "/invites", { hours: Number(hours.value) });
        copyLink(r.token);
      }) }, "產生並複製新連結"))),
    el("ul", { class: "list" }, inv.invites.length ? inv.invites.map(i => el("li", {},
      el("span", { class: "invite-link" }, linkFor(i.token)),
      el("span", {},
        el("span", { class: "badge " + i.status }, statusText[i.status]), " ",
        i.status === "active" ? el("span", { class: "muted" }, "至 " + fmtTime(i.expires_at) + " ") : null,
        i.status === "active" ? el("button", { class: "small ghost", onclick: () => copyLink(i.token) }, "複製") : null, " ",
        i.status === "active" ? el("button", { class: "small danger", onclick: act(() => api("POST", "/api/rooms/" + rid + "/invites/" + i.id + "/revoke")) }, "撤銷") : null)))
      : el("li", { class: "muted" }, "未有連結")),
    room.expired ? null : el("p", {}, el("button", { class: "danger small", onclick: act(async () => {
      if (confirm("立即鎖房？鎖咗之後所有人都唔可以再改（原型冇得解鎖）。"))
        await api("POST", "/api/rooms/" + rid + "/lock");
    }) }, "立即鎖房（測試到期用）")));
  panel.replaceChildren(details);
}
function linkFor(token) { return location.origin + "/#/join/" + token; }
async function copyLink(token) {
  try { await navigator.clipboard.writeText(linkFor(token)); toast("已複製邀請連結。喺另一個分頁貼上打開就得。"); }
  catch (e) { toast("自動複製唔到，請手動選取連結文字複製。", true); }
}

// ---------- 聊天 ----------
async function loadMessages(rid) {
  const r = await api("GET", "/api/rooms/" + rid + "/messages?after=" + S.lastId);
  let changed = false;
  for (const m of r.messages) {
    S.messages.push(m); S.lastId = Math.max(S.lastId, m.id); S.pending.delete(m.client_msg_id); changed = true;
  }
  // 已有訊息嘅「有冇卡」狀態可能變咗，用成果卡資料更新
  if (changed || S._cardsChanged) renderMessages();
}
function renderMessages() {
  const log = S.ui.log;
  const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
  const cardByMsg = new Map(S.cards.filter(c => c.source).map(c => [c.source.message_id, c.id]));
  const locked = S.room && S.room.expired;
  const items = S.messages.map(m => {
    const cardId = cardByMsg.get(m.id) || m.card_id;
    return el("div", { class: "msg" + (S.me && m.user_id === S.me.id ? " mine" : ""), id: "msg-" + m.id },
      el("div", { class: "meta" }, el("b", {}, m.display_name), fmtTime(m.created_at),
        cardId ? el("button", { class: "small ghost", onclick: () => openCard(cardId, true) }, "打開成果卡")
          : el("button", { class: "small", disabled: locked, onclick: () => addCard(m.id) }, "加入成果")),
      el("div", { class: "body" }, m.body));
  });
  for (const [cid, p] of S.pending) {
    items.push(el("div", { class: "msg mine " + (p.failed ? "failed" : "pending") },
      el("div", { class: "meta" }, p.failed ? "未送到" : "傳送中…",
        p.failed ? el("button", { class: "small", onclick: () => trySend(S.ui.rid, cid) }, "重試") : null),
      el("div", { class: "body" }, p.body)));
  }
  log.replaceChildren(...items);
  if (atBottom) log.scrollTop = log.scrollHeight;
}
function sendMsg(rid, input) {
  const body = input.value.trim();
  if (!body) return;
  const cid = newClientId();          // 同一條訊息重試時用返同一個編號，伺服器唔會重複存
  S.pending.set(cid, { body, failed: false });
  input.value = "";
  renderMessages();
  trySend(rid, cid);
}
async function trySend(rid, cid) {
  const p = S.pending.get(cid); if (!p) return;
  p.failed = false; renderMessages();
  try {
    await api("POST", "/api/rooms/" + rid + "/messages", { client_msg_id: cid, body: p.body });
    await loadMessages(rid);
  } catch (e) {
    if (e.status === 0 || e.status >= 500 || e.status === 429) { p.failed = true; }
    else S.pending.delete(cid);
    toast(e.message, true); renderMessages();
  }
}

// ---------- 成果卡 ----------
async function loadCards(rid) {
  const r = await api("GET", "/api/rooms/" + rid + "/cards");
  const sig = JSON.stringify(r.cards.map(c => [c.id, c.version]));
  S._cardsChanged = sig !== S._cardSig; S._cardSig = sig;
  S.cards = r.cards;
  if (S._cardsChanged) { renderBoard(); renderMessages(); S._cardsChanged = false; }
}
function renderBoard() {
  const locked = S.room && S.room.expired;
  for (const [k] of COLS) {
    const holder = S.ui.board.querySelector('[data-col="' + k + '"] .cards');
    const cards = S.cards.filter(c => c.column === k);
    holder.replaceChildren(...(cards.length ? cards.map(c => {
      const idx = COLS.findIndex(x => x[0] === c.column);
      return el("div", { class: "card", id: "card-" + c.id },
        el("div", { class: "title", onclick: () => openCard(c.id) }, c.title),
        el("div", { class: "facts" },
          c.assignee ? "負責：" + c.assignee : "負責：未定",
          c.due ? "・限期 " + c.due : "",
          c.link_url ? el("div", {}, el("span", { class: "badge" }, c.link_kind), " ",
            el("a", { href: c.link_url, target: "_blank", rel: "noopener noreferrer" }, "去原文件")) : null,
          c.source ? el("div", {}, "來源：" + c.source.display_name + " 嘅訊息 ",
            el("a", { href: "#", onclick: e => { e.preventDefault(); flash("msg-" + c.source.message_id); } }, "睇原文")) : null),
        el("div", { class: "moves" },
          el("button", { class: "small ghost", disabled: locked || idx === 0, "aria-label": "移去左邊欄", onclick: () => moveCard(c, COLS[idx - 1][0]) }, "◀"),
          el("button", { class: "small ghost", onclick: () => openCard(c.id) }, "編輯"),
          el("button", { class: "small ghost", disabled: locked || idx === 2, "aria-label": "移去右邊欄", onclick: () => moveCard(c, COLS[idx + 1][0]) }, "▶")));
    }) : [el("p", { class: "muted" }, "（空）")]));
  }
}
function flash(id) {
  const n = document.getElementById(id); if (!n) return;
  n.scrollIntoView({ behavior: "smooth", block: "center" });
  n.classList.add("flash"); setTimeout(() => n.classList.remove("flash"), 1600);
}
async function addCard(messageId) {
  try {
    const r = await api("POST", "/api/rooms/" + S.ui.rid + "/cards", { message_id: messageId });
    toast(r.created ? "已加入成果板（構思欄）" : "呢條訊息已經有成果卡，幫你打開同一張");
    await loadCards(S.ui.rid); openCard(r.card.id, true);
  } catch (e) { toast(e.message, true); }
}
async function moveCard(card, col) {
  try {
    await api("PATCH", "/api/rooms/" + S.ui.rid + "/cards/" + card.id, { version: card.version, column: col });
  } catch (e) { toast(e.message, true); }
  await loadCards(S.ui.rid);
}

const dlg = document.getElementById("cardDialog");
const form = document.getElementById("cardForm");
function fillCard(card) {
  S.editing = card;
  document.getElementById("cardIdLabel").textContent = "ID " + card.id;
  document.getElementById("cardVersion").textContent = card.version;
  document.getElementById("cardSource").textContent = card.source
    ? "來源訊息（" + card.source.display_name + "，" + fmtTime(card.source.created_at) + "）：\n" + card.source.body
    : "";
  for (const k of ["title", "why", "column", "assignee", "due", "link_url"]) form.elements[k].value = card[k] || "";
  const locked = S.room && S.room.expired;
  for (const e of form.elements) if (e.name) e.disabled = locked;
  document.getElementById("cardSave").disabled = locked;
}
async function openCard(cardId, fromChat) {
  try {
    const card = await api("GET", "/api/rooms/" + S.ui.rid + "/cards/" + cardId);
    document.getElementById("cardConflict").hidden = true;
    fillCard(card);
    if (fromChat) flash("card-" + card.id);
    if (!dlg.open) dlg.showModal();
  } catch (e) { toast(e.message, true); }
}
document.getElementById("cardCancel").addEventListener("click", () => dlg.close());
form.addEventListener("submit", async e => {
  e.preventDefault();
  const c = S.editing; if (!c) return;
  const body = { version: c.version };
  for (const k of ["title", "why", "column", "assignee", "due", "link_url"]) body[k] = form.elements[k].value;
  try {
    await api("PATCH", "/api/rooms/" + S.ui.rid + "/cards/" + c.id, body);
    dlg.close(); toast("已儲存"); await loadCards(S.ui.rid);
  } catch (err) {
    if (err.status === 409 && err.data && err.data.card) {
      // 唔靜靜覆蓋：顯示最新版本，叫用家睇完再改
      fillCard(err.data.card);
      const box = document.getElementById("cardConflict");
      box.textContent = "⚠ 有人啱啱改過呢張卡（而家係第 " + err.data.card.version + " 版）。下面已換成最新內容，你頭先打嘅改動未儲存，請睇清楚再改一次。";
      box.hidden = false;
      await loadCards(S.ui.rid);
    } else toast(err.message, true);
  }
});

route();
