// 補助健檢頁 e2e：分頁切換、表單即填即存、掃描三級卡片、缺項聚焦補填、問細節跳轉。
// 掃描為純確定性查表（不經 LLM），斷言可以釘死金額。

import { test, expect, type Page } from "@playwright/test";

function trackErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`[pageerror] ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(`[console.error] ${m.text()}`);
  });
  return errors;
}

// 直接灌 localStorage 個人資料（省去逐欄點擊；表單互動另有專測）
const FULL_PROFILE = {
  age: 28,
  disadvantage: "none",
  social_disadvantage: false,
  county: "臺北市",
  married: false,
  newlywed: false,
  marriage_after_115: false,
  num_children: 0,
  household_size: 1,
  monthly_income_total: 30000,
  owns_home: false,
  housing_legal: true,
  other_housing_subsidy: false,
  employment_status: "involuntary_unemployed",
  is_daytime_student: false,
  pioneer_participated: false,
  wants_fulltime_training: true,
  ei_years: 2.5,
  avg_insured_salary: 38000,
  dependents: 0,
};

async function seedProfile(page: Page, data: Record<string, unknown>) {
  await page.addInitScript((payload) => {
    localStorage.setItem("profile", JSON.stringify({ _v: 1, data: payload }));
  }, data);
}

test("進站預設健檢頁，#nav 可切換兩頁往返、聊天狀態保留、無 JS 錯誤", async ({ page }) => {
  const errors = trackErrors(page);
  await page.goto("/", { waitUntil: "networkidle" });
  // 預設顯示健檢頁、問答頁隱藏
  await expect(page.locator("#page-scan")).toBeVisible();
  await expect(page.locator("#page-chat")).toBeHidden();
  await expect(page.locator("#scan-run")).toBeVisible();
  // 切到問答頁：開場主題選單在
  await page.locator("#nav-chat").click();
  await expect(page.locator("#page-chat")).toBeVisible();
  await expect(page.locator("#page-scan")).toBeHidden();
  await expect(page.locator("#chat")).toContainText("請選擇你想了解的補助項目");
  // 切回健檢頁再回來：聊天內容不重繪、不重複開場
  await page.locator("#nav-scan").click();
  await expect(page.locator("#page-scan")).toBeVisible();
  await page.locator("#nav-chat").click();
  await expect(page.locator("#chat").getByText("請選擇你想了解的補助項目")).toHaveCount(1);
  expect(errors).toEqual([]);
});

test("表單填寫→掃描→三級卡片（金額釘死：3,600／100,000／8,000／22,800）", async ({ page }) => {
  const errors = trackErrors(page);
  await page.goto("/", { waitUntil: "networkidle" });

  // 基本
  await page.locator("#pf-age input").fill("28");
  await page.locator("#pf-disadvantage").getByRole("button", { name: "皆無" }).click();
  await page.locator("#pf-social_disadvantage").getByRole("button", { name: "否" }).click();
  // 租屋
  await page.locator("#pf-county select").selectOption("臺北市");
  await page.locator("#pf-married").getByRole("button", { name: "未婚" }).click();
  await page.locator("#pf-num_children input").fill("0");
  await page.locator("#pf-household_size input").fill("1");
  await page.locator("#pf-monthly_income_total input").fill("30000");
  await page.locator("#pf-owns_home").getByRole("button", { name: "沒有" }).click();
  await page.locator("#pf-housing_legal").getByRole("button", { name: "是", exact: true }).click();
  await page.locator("#pf-other_housing_subsidy").getByRole("button", { name: "沒有" }).click();
  // 就業（非自願離職後長出年資/薪資欄）
  await page.locator("#pf-employment_status").getByRole("button", { name: "非自願離職 / 待業" }).click();
  await page.locator("#pf-is_daytime_student").getByRole("button", { name: "否" }).click();
  await page.locator("#pf-pioneer_participated").getByRole("button", { name: "沒參加過" }).click();
  await page.locator("#pf-wants_fulltime_training").getByRole("button", { name: "願意" }).click();
  await page.locator("#pf-ei_years input").fill("2.5");
  await page.locator("#pf-avg_insured_salary input").fill("38000");
  await page.locator("#pf-dependents input").fill("0");

  await page.locator("#scan-run").click();
  const results = page.locator("#scan-results");
  // ✅ 符合四張卡，金額確定性可釘死
  await expect(results).toContainText("✅ 符合（4）");
  await expect(page.locator("#card-rent")).toContainText("3,600 元");
  await expect(page.locator("#card-pioneer")).toContainText("100,000 元");
  await expect(page.locator("#card-training_reward")).toContainText("8,000 元");
  await expect(page.locator("#card-unemployment")).toContainText("22,800 元"); // 38,000×60%
  // ⚠️ 長照缺失能等級
  await expect(page.locator("#card-ltc")).toContainText("失能等級");
  // 展開租補卡依據：計算步驟與法規原文（引句整句標亮）
  await page.locator("#card-rent details summary").click();
  await expect(page.locator("#card-rent")).toContainText("級距判定");
  await expect(page.locator("#card-rent mark").first()).toBeVisible();
  expect(errors).toEqual([]);
});

test("缺項按鈕聚焦表單欄位→補填→重掃轉為符合（長照第5級→24,100）", async ({ page }) => {
  await seedProfile(page, FULL_PROFILE);
  await page.goto("/", { waitUntil: "networkidle" });
  await page.locator("#scan-run").click();
  // 長照落在缺資料級，點缺項聚焦失能等級欄位
  await page.locator("#fill-ltc-care_level").click();
  await expect(page.locator("#pf-care_level")).toHaveClass(/ring-2/);
  // 補填第 5 級後重掃 → 長照轉符合、月額度 24,100
  await page.locator("#pf-care_level").getByRole("button", { name: "5", exact: true }).click();
  await page.locator("#scan-run").click();
  await expect(page.locator("#scan-results")).toContainText("✅ 符合（5）");
  await expect(page.locator("#card-ltc")).toContainText("24,100 元");
});

test("住宿式機構補助：沒評估過等級，有中度以上身心障礙證明也判得出來（每月 15,000）", async ({ page }) => {
  await page.goto("/", { waitUntil: "networkidle" });
  await expect(page.locator("#pf-residential_basis")).toBeHidden();
  await page.locator("#pf-uses_residential_care").getByRole("button", { name: "是", exact: true }).click();
  await page.locator("#pf-residential_basis").getByRole("button", { name: "有中度以上身心障礙證明" }).click();
  await page.locator("#scan-run").click();
  const card = page.locator("#card-ltc");
  await expect(card).toContainText("每月最高");
  await expect(card).toContainText("15,000 元");
  await expect(card).toContainText("不能再用居家、社區、喘息等長照服務");
  // 改成 112 年以前就入住：每月 5,000 元
  await page.locator("#pf-residential_basis").getByRole("button", { name: "112/1/1 前就入住到現在" }).click();
  await page.locator("#scan-run").click();
  await expect(card).toContainText("5,000 元");
  await card.locator("details summary").click();
  await expect(card.locator("mark").first()).toContainText("補助金額 5,000 元/每月");
});

test("只填 1 歲：可判定的方案直接進不符合（4❌＋1⚠️），不全掛缺資料", async ({ page }) => {
  await seedProfile(page, { age: 1 });
  await page.goto("/", { waitUntil: "networkidle" });
  await page.locator("#scan-run").click();
  const results = page.locator("#scan-results");
  // 年齡已足以判定：租補（未成年）、新尖兵/獎勵金（15-29）、失業給付（納保 15-65）
  await expect(results).toContainText("❌ 不符合（4）");
  await expect(results).toContainText("⚠️ 再補幾題就能確認（1）");
  await expect(page.locator("#card-ltc")).toContainText("失能等級");
  // 點開不符合可看到原因與依據
  await page.locator("#scan-ineligible > summary").click();
  await expect(page.locator("#card-rent")).toContainText("已成年");
  await expect(page.locator("#card-unemployment")).toContainText("15 歲至 65 歲");
});

test("表單資料存 localStorage：reload 後仍在", async ({ page }) => {
  await page.goto("/", { waitUntil: "networkidle" });
  await page.locator("#pf-age input").fill("42");
  await page.locator("#pf-disadvantage").getByRole("button", { name: "低收入戶", exact: true }).click();
  await page.reload({ waitUntil: "networkidle" });
  await expect(page.locator("#pf-age input")).toHaveValue("42");
  await expect(
    page.locator("#pf-disadvantage").getByRole("button", { name: "低收入戶", exact: true }),
  ).toHaveClass(/font-medium/);
});

test("卡片「問細節」跳到問答頁並鎖定該主題", async ({ page }) => {
  await seedProfile(page, FULL_PROFILE);
  await page.goto("/", { waitUntil: "networkidle" });
  await page.locator("#scan-run").click();
  await page.locator("#ask-pioneer").click();
  // 切到問答頁、以職涯主題開場、可直接輸入提問
  await expect(page.locator("#page-chat")).toBeVisible();
  await expect(page.locator("#page-scan")).toBeHidden();
  await expect(page.locator("#chat")).toContainText("職涯補助");
  await expect(page.locator("#chat")).toContainText("直接輸入");
  await expect(page.locator("#freetext")).toBeVisible();
});

test("隱私文案：不再宣稱「不會儲存」，改為僅存於瀏覽器", async ({ page }) => {
  await page.goto("/", { waitUntil: "networkidle" });
  await expect(page.locator("#app")).not.toContainText("不會儲存");
  await expect(page.locator("#page-scan")).toContainText("僅儲存於你的瀏覽器");
  await page.locator("#nav-chat").click();
  await expect(page.locator("#page-chat")).toContainText("僅儲存於你的裝置");
});
