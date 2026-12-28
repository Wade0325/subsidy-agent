import { field, openScan, pick } from './steps.js'

export const title = '填健檢表單、掃描，看判定依據，再補填失能等級'

/** @param {import('./steps.js').Context} context */
export default async function scan(context) {
    const { page, step, expect } = context
    const number = (name, value) => field(context, name).locator('input').fill(value)
    const results = page.locator('#scan-results')

    await step('打開健檢頁', () => openScan(context))
    await step('填基本與租屋資料', async () => {
        await number('age', '28')
        await pick(context, 'disadvantage', '皆無')
        await pick(context, 'social_disadvantage', '否')
        await field(context, 'county').locator('select').selectOption('臺北市')
        await pick(context, 'married', '未婚')
        await number('num_children', '0')
        await number('household_size', '1')
        await number('monthly_income_total', '30000')
        await pick(context, 'owns_home', '沒有')
        await pick(context, 'housing_legal', '是')
        await pick(context, 'other_housing_subsidy', '沒有')
    })
    await step('填就業資料', async () => {
        await pick(context, 'employment_status', '非自願離職 / 待業')
        await pick(context, 'is_daytime_student', '否')
        await pick(context, 'pioneer_participated', '沒參加過')
        await pick(context, 'wants_fulltime_training', '願意')
        await number('ei_years', '2.5')
        await number('avg_insured_salary', '38000')
        await number('dependents', '0')
    })
    await step('掃描', async () => {
        await page.locator('#scan-run').click()
        await expect(results.locator('#card-ltc')).toBeVisible()
        await results.scrollIntoViewIfNeeded()
    })
    await step('打開租金補貼的判定依據', async () => {
        await results.locator('#card-rent summary').click()
        await expect(results.locator('#card-rent mark').first()).toBeVisible()
    })
    await step('補填失能等級，再掃描一次', async () => {
        await pick(context, 'care_level', '5')
        await page.locator('#scan-run').click()
        await expect(results.locator('#ask-ltc')).toBeVisible()
    })
}
