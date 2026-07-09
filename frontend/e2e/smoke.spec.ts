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

test("首頁正常渲染、輸入框一開始就在、無 JS 錯誤", async ({ page }) => {
  const errors = trackErrors(page);
  await page.goto("/", { waitUntil: "networkidle" });
  await expect(page.locator("header")).toContainText("租補查詢助手");
  await expect(page.locator("#chat")).toContainText("你在哪個縣市租屋");
  // 常駐輸入框一開始就存在（不是按了選項才出現）
  await expect(page.locator("#freetext")).toBeVisible();
  await expect(page.locator("#send")).toBeVisible();
  expect(errors).toEqual([]);
});

test("可用常駐輸入框直接打字作答（免點選項）", async ({ page }) => {
  const errors = trackErrors(page);
  await page.goto("/", { waitUntil: "networkidle" });
  // 直接打字回答縣市
  await page.locator("#freetext").fill("台北");
  await page.locator("#send").click();
  await expect(page.locator("#panel")).toContainText("臺北市");
  expect(errors).toEqual([]);
});

test("中途可隨時插話問問題，回答後自動回到原題目並繼續", async ({ page }) => {
  const errors = trackErrors(page);
  await page.goto("/", { waitUntil: "networkidle" });
  await clickPill(page, "臺北市"); // 進到「年齡」題
  // 不回答年齡，改插話問一個問題
  await page.locator("#freetext").fill("押金最多可以收幾個月？");
  await page.locator("#send").click();
  await expect(page.locator("#chat")).toContainText("法規"); // RAG 檢索回傳法規依據
  await expect(page.locator("#chat")).toContainText("回到剛才的試算"); // 自動回題
  // 回到年齡題後可正常繼續作答
  await fillNumber(page, "30");
  await expect(page.locator("#panel")).toContainText("30 歲");
  expect(errors).toEqual([]);
});

test("問答回覆有引用標記、左欄顯示來源原文、滑過標記彈窗預覽", async ({ page }) => {
  await page.goto("/", { waitUntil: "networkidle" });
  await clickPill(page, "臺北市");
  await page.locator("#freetext").fill("押金最多可以收幾個月？");
  await page.locator("#send").click();
  // 句尾引用標記
  const chip = page.locator("#chat .citation-chip").first();
  await expect(chip).toBeVisible();
  // 左欄「來源」顯示法規原文
  await expect(page.locator("#sources")).toContainText("二個月");
  // 滑過標記 → 彈窗預覽
  await chip.hover();
  await expect(page.locator(".citation-popup")).toBeVisible();
  await expect(page.locator(".citation-popup")).toContainText("押金");
});

test("走完整份問卷並得到精算結果（臺北單身青年→3,600 元）", async ({ page }) => {
  const errors = trackErrors(page);
  await page.goto("/", { waitUntil: "networkidle" });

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
  expect(errors).toEqual([]);
});

test("已收集資料可個別「修改」並重算", async ({ page }) => {
  await page.goto("/", { waitUntil: "networkidle" });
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

test("後端未連線時顯示明確提示，而非白畫面", async ({ page }) => {
  await page.route("**/api/meta", (route) => route.abort());
  await page.goto("/", { waitUntil: "domcontentloaded" });
  await expect(page.locator("#app")).toContainText("租補查詢助手");
  await expect(page.locator("#chat")).toContainText("無法連線到試算服務");
  await expect(page.locator("#quick")).toContainText("重試連線");
});
