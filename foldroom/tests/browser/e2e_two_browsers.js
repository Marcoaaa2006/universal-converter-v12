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
  const ctxB = await browser.newContext({ viewport: { width: 390, height: 844 } }); // 窄屏
  const ctxC = await browser.newContext();
  const errors = [];
  const A = await ctxA.newPage(), B = await ctxB.newPage(), C = await ctxC.newPage();
  for (const p of [A, B, C]) p.on("pageerror", e => errors.push(e.message));
  await ctxA.grantPermissions(["clipboard-read", "clipboard-write"]);

  // 1. 房主開房
  await A.goto(BASE);
  await A.getByRole("button", { name: "阿明（測試）" }).click();
  await A.getByPlaceholder("假資料：市場學小組報告").fill("假資料：市場學小組報告");
  await A.getByRole("button", { name: "開房" }).click();
  await A.waitForURL(/#\/room\//);
  const roomUrl = A.url();
  check("房主開到房", /#\/room\/r_/.test(roomUrl));

  // 2. 產生邀請連結
  await A.getByRole("button", { name: "產生並複製新連結" }).click();
  const link = (await A.locator(".invite-link").first().textContent()).trim();
  check("產生邀請連結", link.includes("#/join/"));

  // 3. 組員用連結申請，未批前睇唔到房
  await B.goto(BASE);
  await B.getByRole("button", { name: "阿Bea（測試）" }).click();
  await B.goto(link);
  await B.getByRole("button", { name: "申請加入" }).click();
  await B.getByText("已送出申請").waitFor();
  await B.goto(roomUrl);
  await B.getByText("入唔到呢間房").waitFor();
  check("未批准前直接開房網址被拒", true);

  // 4. 房主批准
  await A.getByRole("button", { name: "批准" }).waitFor({ timeout: 5000 });
  await A.getByRole("button", { name: "批准" }).click();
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
  await A.locator(".msg", { hasText: "引言由阿Bea寫" }).getByRole("button", { name: "加入成果" }).click();
  await A.locator("#cardDialog[open]").waitFor();
  const idA = await A.locator("#cardIdLabel").textContent();
  await A.getByRole("button", { name: "關閉" }).click();
  await B.locator(".msg", { hasText: "引言由阿Bea寫" }).getByRole("button", { name: "打開成果卡" }).waitFor({ timeout: 6000 });
  await B.locator(".msg", { hasText: "引言由阿Bea寫" }).getByRole("button", { name: "打開成果卡" }).click();
  await B.locator("#cardDialog[open]").waitFor();
  const idB = await B.locator("#cardIdLabel").textContent();
  check("聊天入口同成果板係同一張卡 ID", idA === idB && idA.startsWith("ID c_"), idA + " / " + idB);
  check("卡片辨識 Google Docs 連結", (await A.locator(".card .badge").first().textContent()) === "Google Docs");

  // 7. 改卡版本衝突：B 開住舊版本，A 先改
  await A.locator(".card .title").first().click();
  await A.locator("#cardDialog[open]").waitFor();
  await A.locator('#cardForm [name="assignee"]').fill("阿明");
  await A.getByRole("button", { name: "儲存" }).click();
  await A.getByText("已儲存").waitFor();
  await B.locator('#cardForm [name="assignee"]').fill("阿Bea");
  await B.getByRole("button", { name: "儲存" }).click();
  await B.locator("#cardConflict:not([hidden])").waitFor();
  const conflictVal = await B.locator('#cardForm [name="assignee"]').inputValue();
  check("舊版本儲存被擋、顯示最新內容（唔靜靜覆蓋）", conflictVal === "阿明", conflictVal);
  await B.screenshot({ path: shots + "/b-conflict-390.png" });
  await B.locator('#cardForm [name="assignee"]').fill("阿Bea");
  await B.locator('#cardForm [name="column"]').selectOption("decided");
  await B.getByRole("button", { name: "儲存" }).click();
  await B.getByText("已儲存").waitFor();
  await A.locator('[data-col="decided"] .card', { hasText: "負責：阿Bea" }).waitFor({ timeout: 6000 });
  check("重試後改動同步到另一邊（已定欄）", true);

  // 8. 外人（非成員）
  await C.goto(BASE);
  await C.getByRole("button", { name: "外人（測試）" }).click();
  await C.goto(roomUrl);
  await C.getByText("入唔到呢間房").waitFor();
  check("非成員開房網址被拒", true);

  // 9. 撤銷連結後外人用舊連結
  await A.getByRole("button", { name: "撤銷" }).first().click();
  await A.locator(".badge.revoked").first().waitFor();
  await C.goto(link);
  await C.getByText("邀請連結已被房主撤銷").waitFor();
  check("已撤銷連結被拒", true);

  await A.screenshot({ path: shots + "/a-room-desktop.png", fullPage: true });
  await B.screenshot({ path: shots + "/b-room-390.png", fullPage: true });

  // 10. 鎖房 → 唔可以再傳
  A.once("dialog", d => d.accept());
  await A.getByRole("button", { name: "立即鎖房（測試到期用）" }).click();
  await A.getByText("呢間房已到期鎖上").waitFor();
  await B.getByText("呢間房已到期鎖上").waitFor({ timeout: 6000 });
  check("到期房：傳送掣停用", await B.getByRole("button", { name: "傳送" }).isDisabled());
  await B.waitForTimeout(2500);
  const addBtns = B.getByRole("button", { name: "加入成果" });
  check("到期房：加入成果掣停用", (await addBtns.count()) > 0 && await addBtns.first().isDisabled());
  // 就算繞過畫面直接打 API，伺服器都拒絕（423）
  const direct = await B.evaluate(async (rid) => {
    const r = await fetch("/api/rooms/" + rid + "/messages", { method: "POST",
      headers: { "Content-Type": "application/json", Authorization: "Bearer " + sessionStorage.getItem("fr_token") },
      body: JSON.stringify({ client_msg_id: "bypass1", body: "繞過畫面" }) });
    return r.status;
  }, roomUrl.split("/").pop());
  check("到期房：繞過按鈕直接打 API 都被拒（423）", direct === 423, String(direct));
  await A.screenshot({ path: shots + "/a-locked.png" });

  check("頁面冇 JavaScript 錯誤", errors.length === 0, errors.join(" | "));
  await browser.close();
  for (const r of results) console.log((r.ok ? "通過 " : "失敗 ") + r.name + (r.detail && !r.ok ? "  [" + r.detail + "]" : ""));
  process.exit(results.every(r => r.ok) ? 0 : 1);
})().catch(e => { console.error("測試中斷：", e.message); process.exit(2); });
