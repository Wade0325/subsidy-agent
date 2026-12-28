import { ask, chooseNamed, openChat } from './steps.js'

export const title = '問法規問題，看引用的原文，再換主題提問'

/** @param {import('./steps.js').Context} context */
export default async function chat(context) {
    const { page, step, expect } = context
    const popup = page.locator('.citation-popup')

    await step('打開問答頁，選租金補貼', async () => {
        await openChat(context)
        await chooseNamed(context, 'rent')
    })
    await step('問押金的規定', async () => {
        await ask(context, '押金最多可以收幾個月？')
        await expect(page.locator('#sources mark').first()).toBeVisible()
    })
    await step('滑過引用標記，看原文預覽', async () => {
        await page.locator('#chat .citation-chip').first().hover()
        await expect(popup).toBeVisible()
    })
    await step('換成長照的主題', async () => {
        await page.mouse.move(0, 0)   // 預覽會蓋住選項，滑鼠移開才收起來
        await expect(popup).toBeHidden()
        await chooseNamed(context, 'switchTopic')
        await chooseNamed(context, 'ltc')
    })
    await step('問長照 3.0 什麼時候實施', () => ask(context, '長照3.0什麼時候開始實施？'))
}
