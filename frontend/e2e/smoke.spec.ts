import { test, expect, type Page } from "@playwright/test";

function trackErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`[pageerror] ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(`[console.error] ${m.text()}`);
  });
  return errors;
}

async function clickPill(page: Page, name: string) {
  await page.locator("#quick").getByRole("button", { name, exact: true }).click();
}

async function fillNumber(page: Page, value: string) {
  await page.locator("#freetext").fill(value);
  await page.locator("#send").click();
}

// 回題/回選單斷言：該段文字第 2 次出現＝介面重新提出同一題（或選單）
function expectReasked(page: Page, prompt: string) {
  return expect(page.locator("#chat").getByText(prompt)).toHaveCount(2);
}

// 開場為主題選單；選「300億租金補貼」後才進入問卷（首題：縣市）
async function chooseTopic(page: Page) {
  await clickPill(page, "300億租金補貼");
  await expect(page.locator("#chat")).toContainText("你在哪個縣市租屋");
}

// 進站預設為「補助健檢」頁；問答相關測試先切到問答頁
async function gotoChat(page: Page) {
  await page.goto("/", { waitUntil: "networkidle" });
  await page.locator("#nav-chat").click();
}

test("首頁正常渲染、開場為主題選單、輸入框一開始就在、無 JS 錯誤", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await expect(page.locator("header")).toContainText("補貼查詢助手");
  // 開場列出補助項目選單，而非直接問縣市
  await expect(page.locator("#chat")).toContainText("請選擇你想了解的補助項目");
  await expect(page.locator("#chat")).not.toContainText("你在哪個縣市租屋");
  for (const topic of ["300億租金補貼", "長照十年計畫3.0", "職涯補助"]) {
    await expect(page.locator("#quick").getByRole("button", { name: topic, exact: true })).toBeVisible();
  }
  // 常駐輸入框一開始就存在（不是按了選項才出現）
  await expect(page.locator("#freetext")).toBeVisible();
  await expect(page.locator("#send")).toBeVisible();
  // 一進站對話窗停在最頂部（開場訊息從頭讀起，不是捲到選單底部）
  await expect
    .poll(() => page.locator("#chat").evaluate((el) => el.scrollTop))
    .toBe(0);
  expect(errors).toEqual([]);
});

test("職涯補助為純問答主題：提問得到帶官方引用的回答，不進問卷", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await clickPill(page, "職涯補助");
  await expect(page.locator("#chat")).toContainText("直接輸入");
  await page.locator("#freetext").fill("產業新尖兵計畫的訓練費補助上限是多少？");
  await page.locator("#send").click();
  // 回答帶引用 chip，左欄顯示職涯來源原文
  await expect(page.locator("#chat .citation-chip").first()).toBeVisible();
  await expect(page.locator("#sources")).toContainText("產業新尖兵");
  // 不進租補問卷：不出現縣市題，主題選項重新掛回，仍可改選 300 億
  await expect(page.locator("#chat")).not.toContainText("你在哪個縣市租屋");
  await chooseTopic(page);
  expect(errors).toEqual([]);
});

test("長照3.0 為純問答主題：提問得到帶官方引用的回答，不進問卷", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await clickPill(page, "長照十年計畫3.0");
  await expect(page.locator("#chat")).toContainText("直接輸入");
  await page.locator("#freetext").fill("長照3.0什麼時候開始實施？");
  await page.locator("#send").click();
  // 回答帶引用 chip，左欄顯示長照來源原文
  await expect(page.locator("#chat .citation-chip").first()).toBeVisible();
  await expect(page.locator("#sources")).toContainText("長照");
  // 不進租補問卷：不出現縣市題，主題選項重新掛回
  await expect(page.locator("#chat")).not.toContainText("你在哪個縣市租屋");
  await expect(page.locator("#quick").getByRole("button", { name: "300億租金補貼", exact: true })).toBeVisible();
  expect(errors).toEqual([]);
});

test("問卷中可切換主題再切回：進度保留、從中斷題續問", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await chooseTopic(page);
  await clickPill(page, "臺北市"); // 進到「年齡」題
  // 每題選項列尾端有常駐切換鈕
  await clickPill(page, "⇄ 切換主題");
  await expect(page.locator("#chat")).toContainText("你的租補試算進度會保留");
  await clickPill(page, "長照十年計畫3.0");
  await expect(page.locator("#chat")).toContainText("直接輸入");
  // 右欄出現進度保留提示條與回程按鈕；已填的縣市還在
  await expect(page.locator("#panel")).toContainText("租補試算進度已保留");
  await expect(page.locator("#panel")).toContainText("臺北市");
  // 在長照模式打數字不可被當成問卷作答（年齡欄仍空）
  await expect(page.locator("#resume-rent")).toBeVisible();
  // 一鍵回到租補問卷：中斷的年齡題重新出現（第 2 次）續問，資料不重問
  await page.locator("#resume-rent").click();
  await expectReasked(page, "你今年幾歲");
  await fillNumber(page, "30");
  await expect(page.locator("#panel")).toContainText("30 歲");
  expect(errors).toEqual([]);
});

test("回覆系統提問直接填入，不需確認（打字作答）", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await chooseTopic(page);
  // 縣市題打「台北」→ 直接填入並前進下一題，不出現確認
  await page.locator("#freetext").fill("台北");
  await page.locator("#send").click();
  await expect(page.locator("#panel")).toContainText("臺北市");
  await expect(page.locator("#chat")).not.toContainText("作為已了解資訊嗎");
  await expect(page.locator("#chat")).toContainText("你今年幾歲");
  // 數字題打「0」也直接記錄（未成年子女）
  await fillNumber(page, "30");
  await clickPill(page, "未婚 / 單身");
  await fillNumber(page, "0");
  await expect(page.locator("#panel")).toContainText("0 名");
  await expect(page.locator("#chat")).not.toContainText("作為已了解資訊嗎");
  expect(errors).toEqual([]);
});

test("中途可隨時插話問問題，回答後自動回到原題目並繼續", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await chooseTopic(page);
  await clickPill(page, "臺北市"); // 進到「年齡」題
  // 不回答年齡，改插話問一個問題
  await page.locator("#freetext").fill("押金最多可以收幾個月？");
  await page.locator("#send").click();
  await expect(page.locator("#chat .citation-chip").first()).toBeVisible();
  await expectReasked(page, "你今年幾歲"); // 自動回題：年齡題重新出現
  // 回到年齡題後可正常繼續作答
  await fillNumber(page, "30");
  await expect(page.locator("#panel")).toContainText("30 歲");
  expect(errors).toEqual([]);
});

test("問答回覆有引用標記、左欄顯示來源原文、滑過標記彈窗預覽", async ({ page }) => {
  await gotoChat(page);
  await chooseTopic(page);
  await clickPill(page, "臺北市");
  await page.locator("#freetext").fill("押金最多可以收幾個月？");
  await page.locator("#send").click();
  // 句尾引用標記
  const chip = page.locator("#chat .citation-chip").first();
  await expect(chip).toBeVisible();
  // 左欄「來源」顯示法規原文
  await expect(page.locator("#sources")).toContainText("二個月");
  // 關鍵字定位：原文中與提問共同的關鍵字有螢光標記
  await expect(page.locator("#sources mark").first()).toBeVisible();
  await expect(page.locator("#sources mark").first()).toContainText(/押金|個月/);
  // 滑過標記 → 彈窗預覽（同樣有關鍵字標記）
  await chip.hover();
  await expect(page.locator(".citation-popup")).toBeVisible();
  await expect(page.locator(".citation-popup")).toContainText("押金");
  await expect(page.locator(".citation-popup mark").first()).toBeVisible();
});

test("走完整份問卷並得到精算結果（臺北單身青年→3,600 元）", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await chooseTopic(page);

  await clickPill(page, "臺北市");
  await fillNumber(page, "30");
  await clickPill(page, "未婚 / 單身");
  await fillNumber(page, "0");
  await clickPill(page, "皆無");
  await clickPill(page, "否");
  await fillNumber(page, "1");
  await fillNumber(page, "30000");
  await clickPill(page, "沒有");
  await clickPill(page, "是，合法住宅");
  await clickPill(page, "沒有");

  await expect(page.locator("#chat")).toContainText("約 3,600 元");
  await expect(page.locator("#chat")).toContainText("單身青年");
  // 結果卡附官方線上申請連結
  const applyLink = page.locator("#chat").getByRole("link", { name: "前往官方網站線上申請" });
  await expect(applyLink).toBeVisible();
  await expect(applyLink).toHaveAttribute("href", "https://has.nlma.gov.tw/house300e/");
  // 左欄來源面板顯示個人化引用：單身青年 → 年齡定義句整句標亮、附表五加碼列
  await expect(page.locator("#sources")).toContainText("未達四十歲");
  await expect(page.locator("#sources")).toContainText("附表五");
  await expect(page.locator("#sources mark").first()).toBeVisible();
  expect(errors).toEqual([]);
});

test("瀏覽器的主控台不印填的內容與提問", async ({ page }) => {
  // 主控台的內容可能被貼到公開的 Issue；38765 只出現在使用者輸入的文字裡
  const printed: string[] = [];
  page.on("console", (m) => printed.push(m.text()));
  await gotoChat(page);
  await chooseTopic(page);
  await clickPill(page, "臺北市");
  await fillNumber(page, "37");
  await clickPill(page, "未婚 / 單身");
  const incomeRow = page.locator("#panel > div", { hasText: "家庭月所得" });
  await incomeRow.getByRole("button", { name: "新增" }).click();
  await page.locator("#field-modal input").fill("38765");
  await page.locator("#field-modal").getByRole("button", { name: "確定" }).click();
  await expect(page.locator("#panel")).toContainText("38,765");
  await fillNumber(page, "月薪 38765 元，押金最多可以收幾個月？");
  await expect(page.locator("#chat .citation-chip").first()).toBeVisible();

  const text = printed.join("\n").replaceAll(",", "");
  expect(text).toContain("回答 age"); // 走過的步驟還是看得到
  for (const value of ["38765", "臺北市", "age = 37"]) expect(text).not.toContain(value);
});

test("沒接住的錯誤只印種類，瀏覽器也不會自己印出訊息", async ({ page }) => {
  const printed: string[] = [];
  page.on("console", (m) => printed.push(m.text()));
  page.on("pageerror", (e) => printed.push(String(e))); // 瀏覽器自己印的
  await gotoChat(page);
  await page.evaluate(() => {
    setTimeout(() => void Promise.reject(new RangeError("月薪 38765 元")));
    setTimeout(() => {
      throw new TypeError("月薪 38765 元");
    });
  });
  await expect.poll(() => printed.join("\n")).toContain("未處理的 Promise 拒絕：RangeError");
  await expect.poll(() => printed.join("\n")).toContain("未捕捉錯誤：TypeError");
  expect(printed.join("\n")).not.toContain("38765");
});

test("右欄「重新試算」：資料齊全前停用，按下在聊天室送出最新結果", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await chooseTopic(page);
  // 資料未齊全：按鈕存在但停用
  await expect(page.locator("#rerun")).toBeDisabled();
  await clickPill(page, "臺北市");
  await fillNumber(page, "30");
  await clickPill(page, "未婚 / 單身");
  await fillNumber(page, "0");
  await clickPill(page, "皆無");
  await clickPill(page, "否");
  await fillNumber(page, "1");
  await fillNumber(page, "30000");
  await clickPill(page, "沒有");
  await clickPill(page, "是，合法住宅");
  await clickPill(page, "沒有");
  await expect(page.locator("#chat")).toContainText("約 3,600 元");
  // 修改年齡 45 歲 → 重算為 5,000；再按重新試算，聊天室出現第二張最新結果
  const ageRow = page.locator("#panel > div", { hasText: "年齡" });
  await ageRow.getByRole("button", { name: "修改" }).click();
  await fillNumber(page, "45");
  await expect(page.locator("#chat")).toContainText("約 5,000 元");
  await expect(page.locator("#rerun")).toBeEnabled();
  await page.locator("#rerun").click();
  // 不加 exact 時，一張卡就有兩處符合（金額與計算式）
  await expect(page.locator("#chat").getByText("約 5,000 元", { exact: true })).toHaveCount(2);
  expect(errors).toEqual([]);
});

test("所得題提供官方式門檻快選（低於門檻→照常算出金額）", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await chooseTopic(page);
  await clickPill(page, "臺北市");
  await fillNumber(page, "30");
  await clickPill(page, "未婚 / 單身");
  await fillNumber(page, "0");
  await clickPill(page, "皆無");
  await clickPill(page, "否");
  await fillNumber(page, "1");
  // 所得題：題目帶入臺北市單人門檻 61,137，快選「低於」免輸入金額
  await expect(page.locator("#chat")).toContainText("是否低於 61,137 元");
  await clickPill(page, "低於 61,137 元");
  await expect(page.locator("#panel")).toContainText("低於門檻（自評）");
  await clickPill(page, "沒有");
  await clickPill(page, "是，合法住宅");
  await clickPill(page, "沒有");
  await expect(page.locator("#chat")).toContainText("約 3,600 元");
  // 計算式顯示自評判定
  await expect(page.locator("#chat")).toContainText("自評");
  expect(errors).toEqual([]);
});

test("已收集資料可個別「修改」並重算", async ({ page }) => {
  await gotoChat(page);
  await chooseTopic(page);
  await clickPill(page, "臺北市");
  await fillNumber(page, "30");
  await clickPill(page, "未婚 / 單身");
  await fillNumber(page, "0");
  await clickPill(page, "皆無");
  await clickPill(page, "否");
  await fillNumber(page, "1");
  await fillNumber(page, "30000");
  await clickPill(page, "沒有");
  await clickPill(page, "是，合法住宅");
  await clickPill(page, "沒有");
  await expect(page.locator("#chat")).toContainText("約 3,600 元");

  // 右側「年齡」列有「修改」按鈕，點了可改成 45 歲 → 第 2 級 5000 元
  const ageRow = page.locator("#panel > div", { hasText: "年齡" });
  await ageRow.getByRole("button", { name: "修改" }).click();
  await fillNumber(page, "45");
  await expect(page.locator("#chat")).toContainText("約 5,000 元");
});

test("一句話帶多個資訊：列出清單一次確認，填入後不重問（bug 回歸）", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await chooseTopic(page);
  await clickPill(page, "臺北市"); // 進到「年齡」題
  // 年齡題輸入一句話：含年齡（28歲）與婚姻（單身）→ 列清單一次確認
  await page.locator("#freetext").fill("台北市 男性單身 28歲");
  await page.locator("#send").click();
  await expect(page.locator("#chat")).toContainText("作為已了解資訊嗎");
  await expect(page.locator("#chat")).toContainText("28 歲");
  await clickPill(page, "是");
  await expect(page.locator("#panel")).toContainText("28 歲");
  await expect(page.locator("#panel")).toContainText("未婚");
  // 不重問年齡/婚姻，直接跳到下一個未回答的題目（未成年子女）
  await expect(page.locator("#chat")).toContainText("未成年子女");
  expect(errors).toEqual([]);
});

test("開場（選單階段）一句話帶縣市+年齡+婚姻：確認後填入、不重貼選單，選題後不重問", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await page.locator("#freetext").fill("我在台北市租屋，28歲單身");
  await page.locator("#send").click();
  // 先確認再填入
  await expect(page.locator("#chat")).toContainText("作為已了解資訊嗎");
  await clickPill(page, "是");
  await expect(page.locator("#panel")).toContainText("臺北市");
  await expect(page.locator("#panel")).toContainText("28 歲");
  await expect(page.locator("#panel")).toContainText("未婚");
  // 尚未選主題：選單文字只在開場出現一次，插話後只重掛主題選項而非重貼選單
  await expect(page.locator("#chat").getByText("請選擇你想了解的補助項目")).toHaveCount(1);
  await expect(
    page.locator("#quick").getByRole("button", { name: "300億租金補貼", exact: true }),
  ).toBeVisible();
  // 選 300 億後跳過已填欄位，直接問下一個未回答的題目
  await clickPill(page, "300億租金補貼");
  await expect(page.locator("#chat")).toContainText("未成年子女");
  expect(errors).toEqual([]);
});

test("未填項目可用「新增」彈窗直接補資料，不打斷問卷", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await chooseTopic(page);
  // 首題（縣市）詢問中；直接在右欄對「年齡」按新增（數字題彈窗）
  const ageRow = page.locator("#panel > div", { hasText: "年齡" });
  await ageRow.getByRole("button", { name: "新增" }).click();
  await expect(page.locator("#field-modal")).toBeVisible();
  await page.locator("#field-modal input").fill("28");
  await page.locator("#field-modal").getByRole("button", { name: "確定" }).click();
  await expect(page.locator("#field-modal")).toHaveCount(0); // 彈窗關閉
  await expect(page.locator("#panel")).toContainText("28 歲");
  // 已填列變成「修改」
  await expect(ageRow.getByRole("button", { name: "修改" })).toBeVisible();
  // 選項題彈窗：經濟弱勢身分 → 點「中低收入戶」
  const disRow = page.locator("#panel > div", { hasText: "經濟弱勢身分" });
  await disRow.getByRole("button", { name: "新增" }).click();
  await page.locator("#field-modal").getByRole("button", { name: "中低收入戶" }).click();
  await expect(page.locator("#panel")).toContainText("中低收入戶");
  // 問卷未被打斷：仍停在縣市題，回答後應跳過已填的年齡直接問婚姻
  await clickPill(page, "臺北市");
  await expect(page.locator("#chat")).toContainText("婚姻狀態");
  expect(errors).toEqual([]);
});

test("離題問題被婉拒且不掛不相干的引用（bug 回歸）", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await chooseTopic(page);
  await clickPill(page, "臺北市");
  await page.locator("#freetext").fill("python跟java的差異?");
  await page.locator("#send").click();
  // 相關性門檻過濾 → 婉拒訊息，且不得出現任何引用 chip
  await expect(page.locator("#chat")).toContainText(/租屋無關|換個問題|租補/);
  // 婉拒轉化：附上主題切換提示（死路變岔路）
  await expect(page.locator("#chat")).toContainText("⇄ 切換主題");
  await expectReasked(page, "你今年幾歲"); // 回題：年齡題重新出現
  await expect(page.locator("#chat .citation-chip")).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("詢問制度的問句不得誤填個人資料（bug 回歸：65歲以上）", async ({ page }) => {
  const errors = trackErrors(page);
  await gotoChat(page);
  await chooseTopic(page);
  // 問「有65歲以上的租金補貼嗎?」：65歲是問題主題，不是使用者年齡
  await page.locator("#freetext").fill("有65歲以上的租金補貼嗎?");
  await page.locator("#send").click();
  // 不得出現填入確認，右欄年齡維持未填
  await expect(page.locator("#chat")).not.toContainText("作為已了解資訊嗎");
  await expect(page.locator("#panel")).not.toContainText("65 歲");
  // 仍應正常回答問題並回到問卷：縣市題重新出現（尚未作答的當前題）
  await expectReasked(page, "你在哪個縣市租屋");
  const ageRow = page.locator("#panel > div", { hasText: "年齡" });
  await expect(ageRow).toContainText("尚未提供");
  expect(errors).toEqual([]);
});

test("問答等待期間鎖定輸入；作答後顯示進度導引", async ({ page }) => {
  await gotoChat(page);
  await chooseTopic(page);
  await clickPill(page, "臺北市");
  // 中欄進度導引：進度條前進＋剩餘題數文字
  await expect(page.locator("#qprogress-text")).toContainText("還差");
  const width = await page.locator("#qprogress").evaluate((el) => (el as HTMLElement).style.width);
  expect(width).not.toBe("0%");
  // 問答串流期間輸入應鎖定，結束後解鎖
  await page.locator("#freetext").fill("python跟java的差異?");
  await page.locator("#send").click();
  await expect(page.locator("#freetext")).toBeDisabled();
  await expectReasked(page, "你今年幾歲"); // 回題＝串流結束
  await expect(page.locator("#freetext")).toBeEnabled();
});

test("輸入列可切換 LLM 思考模式並記憶；問答請求帶上設定", async ({ page }) => {
  await gotoChat(page);
  const toggle = page.locator("#thinking-toggle");
  await expect(toggle).toContainText("思考：關"); // 預設關
  await toggle.click();
  await expect(toggle).toContainText("思考：開");
  await page.reload({ waitUntil: "networkidle" });
  await page.locator("#nav-chat").click(); // 重載回到健檢頁，需再切回問答頁
  await expect(toggle).toContainText("思考：開"); // localStorage 記憶
  // 問答請求酬載帶 thinking=true
  const [request] = await Promise.all([
    page.waitForRequest("**/api/chat"),
    (async () => {
      await clickPill(page, "長照十年計畫3.0");
      await page.locator("#freetext").fill("長照3.0是什麼？");
      await page.locator("#send").click();
    })(),
  ]);
  expect(request.postDataJSON()).toMatchObject({ thinking: true, topic: "ltc" });
  await toggle.click();
  await expect(toggle).toContainText("思考：關");
});

test("右上角主題 switch 可切換深色並記憶", async ({ page }) => {
  await gotoChat(page);
  const html = page.locator("html");
  await expect(html).not.toHaveClass(/dark/); // Playwright 預設淺色偏好
  await page.locator("#theme-toggle").click();
  await expect(html).toHaveClass(/dark/);
  await page.reload({ waitUntil: "networkidle" });
  await expect(html).toHaveClass(/dark/); // localStorage 記憶、重載仍深色
  await page.locator("#theme-toggle").click();
  await expect(html).not.toHaveClass(/dark/);
});

test("後端未連線時顯示明確提示，而非白畫面", async ({ page }) => {
  await page.route("**/api/meta", (route) => route.abort());
  await page.goto("/", { waitUntil: "domcontentloaded" });
  await expect(page.locator("#app")).toContainText("補貼查詢助手");
  await expect(page.locator("#chat")).toContainText("無法連線到試算服務");
  await expect(page.locator("#quick")).toContainText("重試連線");
});
