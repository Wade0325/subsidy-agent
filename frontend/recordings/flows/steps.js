/** @typedef {import('../lib/recorder.js').FlowContext & { expect: import('@playwright/test').Expect }} Context */

/** 畫面上的字改過時，新舊都列在這裡：改名的 PR 兩邊才都跑得完。 */
const NAMES = {
    rent: ['300億租金補貼'],
    ltc: ['長照十年計畫3.0'],
    career: ['職涯補助'],
    switchTopic: ['⇄ 切換主題'],
}

/** @param {keyof typeof NAMES} key */
const named = (key) => new RegExp(`^(${NAMES[key].join('|')})$`)

/** @param {Context} context */
export async function openScan({ page, expect }) {
    await page.goto('/')
    await expect(page.locator('#scan-run')).toBeVisible()
}

/** @param {Context} context */
export async function openChat({ page, expect }) {
    await page.goto('/')
    await page.locator('#nav-chat').click()
    await expect(page.locator('#quick').getByRole('button', { name: named('rent') })).toBeVisible()
}

/** @param {Context} context @param {keyof typeof NAMES} key */
export const chooseNamed = ({ page }, key) => page.locator('#quick').getByRole('button', { name: named(key) }).click()

/** 問卷題目的選項。 @param {Context} context @param {string} label */
export const choose = ({ page }, label) => page.locator('#quick').getByRole('button', { name: label, exact: true }).click()

/** @param {Context} context @param {string} text */
export async function send({ page }, text) {
    await page.locator('#freetext').fill(text)
    await page.locator('#send').click()
}

/**
 * 提問並等回答寫完：等回答時輸入框鎖住，寫完才解開。
 *
 * @param {Context} context
 * @param {string} question
 */
export async function ask(context, question) {
    const { page, expect } = context
    const answers = page.locator('#chat .citation-chip')
    const before = await answers.count()
    await send(context, question)
    await expect.poll(() => answers.count()).toBeGreaterThan(before)
    await expect(page.locator('#freetext')).toBeEnabled()
}

/** 健檢表單的一欄。 @param {Context} context @param {string} name 後端 Profile 的欄位名 */
export const field = ({ page }, name) => page.locator(`#pf-${name}`)

/** @param {Context} context @param {string} name @param {string} label */
export const pick = (context, name, label) => field(context, name).getByRole('button', { name: label, exact: true }).click()
