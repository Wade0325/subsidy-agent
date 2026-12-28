import { choose, chooseNamed, openChat, send } from './steps.js'

export const title = '走完租金補貼的問卷，看試算結果，再改年齡重算'

/** @param {import('./steps.js').Context} context */
export default async function questionnaire(context) {
    const { page, step, expect } = context
    const panel = page.locator('#panel')
    const chat = page.locator('#chat')

    await step('打開問答頁，選租金補貼', async () => {
        await openChat(context)
        await chooseNamed(context, 'rent')
        await expect(chat).toContainText('你在哪個縣市租屋')
    })
    await step('答到所得題', async () => {
        await choose(context, '臺北市')
        await send(context, '30')
        await choose(context, '未婚 / 單身')
        await send(context, '0')
        await choose(context, '皆無')
        await choose(context, '否')
        await send(context, '1')
        await expect(chat).toContainText('總所得是否低於')
    })
    await step('答完，看試算結果', async () => {
        await send(context, '30000')
        await choose(context, '沒有')
        await choose(context, '是，合法住宅')
        await choose(context, '沒有')
        await expect(chat).toContainText('初步估算')
    })
    await step('把年齡改成 45 歲重算', async () => {
        await panel.locator('> div', { hasText: '年齡' }).getByRole('button', { name: '修改' }).click()
        await send(context, '45')
        await expect(panel).toContainText('45 歲')
        await expect(chat).toContainText('第 2 級')
    })
}
