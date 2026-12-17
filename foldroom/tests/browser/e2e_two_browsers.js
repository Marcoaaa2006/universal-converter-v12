// 真瀏覽器端到端測試（選用；需要 Node + Playwright，Marco 部 Mac 唔使跑）。
// 用法：node e2e_two_browsers.js <port> <截圖資料夾>
const { chromium } = require("playwright");
const port = process.argv[2] || "8799";
const shots = process.argv[3] || ".";
const BASE = "http://127.0.0.1:" + port + "/";
const results = [];
function check(name, ok, detail) { results.push({ name, ok: !!ok, detail }); }

(async () => {
  const browser = await chromium.launch();
  const ctxA = await browser.newContext({ viewport: { width: 1280, height: 860 } });
  const ctxB = await browser.newContext({ viewport: { width: 390, height: 844 } }); // 手機闊度
  const ctxC = await browser.newContext();
  const errors = [];
  const A = await ctxA.newPage(), B = await ctxB.newPage(), C = await ctxC.newPage();
  for (const p of [A, B, C]) p.on("pageerror", e => errors.push(e.message));
  await ctxA.grantPermissions(["clipboard-read", "clipboard-write"]);

  // 1. 房主開房
  await A.goto(BASE);
  await A.screenshot({ path: shots + "/0-login.png" });
  await A.getByRole("button", { name: /阿明/ }).click();
  await A.getByPlaceholder("例如：市場學小組報告（假資料）").waitFor();
  await A.screenshot({ path: shots + "/1-lobby.png", fullPage: true });
  await A.getByPlaceholder("例如：市場學小組報告（假資料）").fill("假資料：市場學小組報告");
  await A.getByRole("button", { name: "開房", exact: true }).click();
  await A.waitForURL(/#\/room\//);
  const roomUrl = A.url();
  check("房主開到房", /#\/room\/r_/.test(roomUrl));

  // 2. 喺管理抽屜產生邀請連結
  await A.getByRole("button", { name: /邀請及管理/ }).click();
  await A.getByRole("button", { name: "產生並複製新連結" }).click();
  await A.locator("#inviteList .invite-link").first().waitFor();
  const link = (await A.locator("#inviteList .invite-link").first().textContent()).trim();
  check("產生邀請連結", link.includes("#/join/"));
  await A.locator("#manageClose").click();

  // 3. 組員用連結申請，未批前睇唔到房
  await B.goto(BASE);
  await B.getByRole("button", { name: /阿Bea/ }).click();
  await B.goto(link);
  await B.getByRole("button", { name: "申請加入" }).click();
  await B.getByText("已送出申請").waitFor();
  await B.screenshot({ path: shots + "/2-join-pending-390.png" });
  await B.goto(roomUrl);
  await B.getByText("入唔到呢間房").waitFor();
  check("未批准前直接開房網址被拒", true);

  // 4. 房主見到申請提示 → 批准
  await A.getByRole("button", { name: "去批准" }).waitFor({ timeout: 6000 });
  check("房主見到申請提示同數字", (await A.locator(".room-actions .count.hot").textContent()) === "1");
  await A.getByRole("button", { name: "去批准" }).click();
  await A.screenshot({ path: shots + "/3-manage-drawer.png" });
  await A.getByRole("button", { name: "批准", exact: true }).click();
  await A.locator("#reqList .none").waitFor();
  await A.locator("#manageClose").click();
  await B.goto(link);
  await B.waitForURL(/#\/room\//, { timeout: 8000 });
  check("批准後組員自動入房", true);

  // 5. 兩人聊天
  await A.getByPlaceholder("打字…（假資料）").fill("決定：引言由阿Bea寫 https://docs.google.com/document/d/FAKE/edit");
  await A.getByRole("button", { name: "傳送" }).click();
  await B.getByText("決定：引言由阿Bea寫").waitFor({ timeout: 6000 });
  await B.getByPlaceholder("打字…（假資料）").fill("收到，週四前交");
  await B.getByRole("button", { name: "傳送" }).click();
  await A.getByText("收到，週四前交").waitFor({ timeout: 6000 });
  check("兩人互相見到訊息", true);

  // 6. 一鍵加卡；另一邊撳同一條 → 打開同一張
  const msgA = A.locator(".msg", { hasText: "引言由阿Bea寫" });
  await msgA.hover();
  await msgA.getByRole("button", { name: "加入成果" }).click();
  await A.locator("#cardDialog[open]").waitFor();
  const idA = await A.locator("#cardIdLabel").textContent();
  await A.screenshot({ path: shots + "/4-card-dialog.png" });
  await A.locator("#cardCancel").click();
  const chipB = B.locator(".msg", { hasText: "引言由阿Bea寫" }).getByRole("button", { name: /打開成果卡/ });
  await chipB.waitFor({ timeout: 6000 });
  await chipB.click();
  await B.locator("#cardDialog[open]").waitFor();
  const idB = await B.locator("#cardIdLabel").textContent();
  check("聊天入口同成果板係同一張卡 ID", idA === idB && idA.startsWith("ID c_"), idA + " / " + idB);
  check("卡片辨識 Google Docs 連結", (await A.locator(".card .fact.kind").first().textContent()).startsWith("Google Docs"));

  // 7. 改卡版本衝突：B 開住舊版本，A 先改
  await A.locator(".card .card-title").first().click();
  await A.locator("#cardDialog[open]").waitFor();
  await A.locator('#cardForm [name="assignee"]').fill("阿明");
  await A.getByRole("button", { name: "儲存" }).click();
  await A.getByText("已儲存").waitFor();
  await B.locator('#cardForm [name="assignee"]').fill("阿Bea");
  await B.locator('label[for="col-decided"]').click();
  await B.getByRole("button", { name: "儲存" }).click();
  await B.locator("#cardConflict:not([hidden])").waitFor();
  const conflictVal = await B.locator('#cardForm [name="assignee"]').inputValue();
  check("舊版本儲存被擋、顯示最新內容（唔靜靜覆蓋）", conflictVal === "阿明", conflictVal);
  check("衝突時列出你頭先嘅改動", (await B.locator("#cardConflictMine li").count()) === 2);
  await B.screenshot({ path: shots + "/5-conflict-390.png" });
  await B.getByRole("button", { name: "將我嘅改動套用落最新版本" }).click();
  check("套用我嘅改動後仍要自己撳儲存", (await B.locator('#cardForm [name="assignee"]').inputValue()) === "阿Bea"
    && await B.locator("#cardDialog[open]").count() === 1);
  await B.getByRole("button", { name: "儲存" }).click();
  await B.getByText("已儲存").waitFor();
  await A.locator('[data-col="decided"] .card', { hasText: "負責：阿Bea" }).waitFor({ timeout: 6000 });
  check("重試後改動同步到另一邊（已定欄）", true);

  // 8. 手機分頁
  await B.getByRole("tab", { name: /成果板/ }).click();
  check("手機：成果板分頁顯示卡", await B.locator('[data-col="decided"] .card').isVisible());
  check("手機：聊天喺另一個分頁收埋", !(await B.locator(".chat-pane").isVisible()));
  await B.screenshot({ path: shots + "/6-board-tab-390.png", fullPage: true });
  await B.getByRole("tab", { name: "聊天" }).click();

  // 9. 外人（非成員）
  await C.goto(BASE);
  await C.getByRole("button", { name: /外人/ }).click();
  await C.goto(roomUrl);
  await C.getByText("入唔到呢間房").waitFor();
  check("非成員開房網址被拒", true);

  // 10. 撤銷連結後外人用舊連結
  await A.getByRole("button", { name: /邀請及管理/ }).click();
  await A.locator("#inviteList").getByRole("button", { name: "撤銷" }).first().click();
  await A.locator("#inviteList .status.revoked").first().waitFor();
  await A.locator("#manageClose").click();
  await C.goto(link);
  await C.getByText("邀請連結已被房主撤銷").waitFor();
  check("已撤銷連結被拒", true);

  await A.screenshot({ path: shots + "/7-room-desktop.png" });
  await B.screenshot({ path: shots + "/8-chat-390.png" });

  // 11. 鎖房 → 唔可以再傳
  await A.getByRole("button", { name: /邀請及管理/ }).click();
  A.once("dialog", d => d.accept());
  await A.getByRole("button", { name: "立即鎖房（測試到期用）" }).click();
  await A.getByText("呢間房已鎖").waitFor();
  await B.getByText("呢間房已鎖").waitFor({ timeout: 6000 });
  check("到期房：傳送掣停用", await B.getByRole("button", { name: "傳送" }).isDisabled());
  await B.waitForTimeout(2500);
  const addBtns = B.getByRole("button", { name: "加入成果" });
  check("到期房：加入成果掣停用", (await addBtns.count()) > 0 && await addBtns.first().isDisabled());
  const direct = await B.evaluate(async (rid) => {
    const r = await fetch("/api/rooms/" + rid + "/messages", { method: "POST",
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + sessionStorage.getItem("fr_token") },
      body: JSON.stringify({ client_msg_id: "bypass1", body: "繞過畫面" }) });
    return r.status;
  }, roomUrl.split("/").pop());
  check("到期房：繞過按鈕直接打 API 都被拒（423）", direct === 423, String(direct));
  await A.screenshot({ path: shots + "/9-locked.png" });

  check("頁面冇 JavaScript 錯誤", errors.length === 0, errors.join(" | "));
  await browser.close();
  for (const r of results) console.log((r.ok ? "通過 " : "失敗 ") + r.name + (r.detail && !r.ok ? "  [" + r.detail + "]" : ""));
  process.exit(results.every(r => r.ok) ? 0 : 1);
})().catch(e => { console.error("測試中斷：", e.message); process.exit(2); });
