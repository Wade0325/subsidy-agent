// 補助健檢個人資料：宣告式欄位定義（沿用問卷 Question 的模式）＋localStorage 存取。
// 欄位 key 對齊後端 Profile（snake_case）；表單列的 DOM id 慣例為 pf-<field>，
// 掃描結果的 missing_fields 據此對回表單聚焦。

import { type Meta, type ProfileData } from "./api";

const STORAGE_KEY = "profile";
const STORAGE_VERSION = 1;

export function loadProfile(): ProfileData {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as { _v?: number; data?: ProfileData };
    if (parsed._v !== STORAGE_VERSION || typeof parsed.data !== "object") return {};
    return parsed.data ?? {};
  } catch {
    return {}; // 壞資料視同未填，不讓健檢頁掛掉
  }
}

export function saveProfile(profile: ProfileData): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify({ _v: STORAGE_VERSION, data: profile }));
}

export interface ProfileChoice {
  label: string;
  // 一個選項可寫多個欄位（如婚姻選項同時定 married/newlywed/marriage_after_115）
  set: Partial<ProfileData>;
}

export interface ProfileField {
  field: keyof ProfileData;
  label: string;
  hint?: string;
  kind: "choice" | "number" | "county" | "district";
  choices?: ProfileChoice[];
  placeholder?: string;
  float?: boolean; // number 欄位允許小數（如就保年資）
  when?: (p: ProfileData, meta: Meta | null) => boolean;
}

export interface ProfileGroup {
  title: string;
  fields: ProfileField[];
}

const yesNo = (field: keyof ProfileData, yes = "是", no = "否"): ProfileChoice[] => [
  { label: yes, set: { [field]: true } },
  { label: no, set: { [field]: false } },
];

// 職涯欄位只在「可能符合」時追問（在職或超齡已確定不符，後端同步此邏輯）
const careerDetail = (p: ProfileData): boolean =>
  p.employment_status !== "employed" &&
  (p.age == null || (p.age >= 15 && p.age <= 29));

export const PROFILE_GROUPS: ProfileGroup[] = [
  {
    title: "👤 基本",
    fields: [
      { field: "age", label: "年齡", kind: "number", placeholder: "例如 28" },
      {
        field: "disadvantage",
        label: "經濟弱勢身分",
        kind: "choice",
        choices: [
          { label: "皆無", set: { disadvantage: "none" } },
          { label: "中低收入戶", set: { disadvantage: "mid_low_income" } },
          { label: "低收入戶", set: { disadvantage: "low_income" } },
        ],
      },
      {
        field: "social_disadvantage",
        label: "社會弱勢身分",
        hint: "如身心障礙、原住民、特殊境遇家庭等",
        kind: "choice",
        choices: yesNo("social_disadvantage"),
      },
    ],
  },
  {
    title: "🏠 租屋",
    fields: [
      { field: "county", label: "租屋縣市", kind: "county" },
      {
        field: "district",
        label: "行政區",
        hint: "此縣市補貼金額依區而定",
        kind: "district",
        when: (p, meta) =>
          !!meta &&
          !!p.county &&
          Object.prototype.hasOwnProperty.call(meta.district_counties, p.county),
      },
      {
        field: "married",
        label: "婚姻狀態",
        kind: "choice",
        choices: [
          { label: "未婚", set: { married: false, newlywed: false, marriage_after_115: false } },
          {
            label: "新婚（115 後登記）",
            set: { married: true, newlywed: true, marriage_after_115: true },
          },
          {
            label: "新婚（114 前登記）",
            set: { married: true, newlywed: true, marriage_after_115: false },
          },
          {
            label: "已婚逾 2 年",
            set: { married: true, newlywed: false, marriage_after_115: false },
          },
        ],
      },
      {
        field: "num_children",
        label: "未成年子女數",
        hint: "含胎兒；沒有請填 0",
        kind: "number",
        placeholder: "例如 0",
      },
      {
        field: "has_post_115_newborn",
        label: "有 115 年後出生新生兒",
        kind: "choice",
        choices: yesNo("has_post_115_newborn", "有", "沒有"),
        when: (p) => (p.num_children ?? 0) > 0,
      },
      {
        field: "household_size",
        label: "家庭成員人數",
        hint: "含本人；未填以本人＋配偶＋子女推估",
        kind: "number",
        placeholder: "例如 1",
      },
      {
        field: "monthly_income_total",
        label: "家庭每月總所得",
        hint: "元，全家合計；不便填金額可留白、改答下題自評",
        kind: "number",
        placeholder: "例如 30000",
      },
      {
        field: "income_below_threshold",
        label: "所得自評",
        hint: "全家每月總所得是否低於該縣市門檻",
        kind: "choice",
        choices: yesNo("income_below_threshold", "低於門檻", "已達門檻"),
        when: (p) => p.monthly_income_total == null,
      },
      {
        field: "owns_home",
        label: "家庭成員有自有住宅",
        kind: "choice",
        choices: yesNo("owns_home", "有", "沒有"),
      },
      {
        field: "housing_legal",
        label: "租屋為合法住宅",
        hint: "有房屋稅籍、已保存登記或有合法證明",
        kind: "choice",
        choices: [
          { label: "是", set: { housing_legal: true } },
          { label: "否 / 不確定", set: { housing_legal: false } },
        ],
      },
      {
        field: "other_housing_subsidy",
        label: "正領其他住宅補助",
        hint: "社宅、包租代管等",
        kind: "choice",
        choices: yesNo("other_housing_subsidy", "有", "沒有"),
      },
    ],
  },
  {
    title: "💼 就業",
    fields: [
      {
        field: "employment_status",
        label: "就業狀態",
        kind: "choice",
        choices: [
          { label: "在職", set: { employment_status: "employed" } },
          { label: "自願離職", set: { employment_status: "voluntary_unemployed" } },
          {
            label: "非自願離職 / 待業",
            set: { employment_status: "involuntary_unemployed" },
          },
        ],
      },
      {
        field: "is_daytime_student",
        label: "日間部在學學生",
        kind: "choice",
        choices: yesNo("is_daytime_student"),
        when: careerDetail,
      },
      {
        field: "pioneer_participated",
        label: "曾參加產業新尖兵",
        kind: "choice",
        choices: yesNo("pioneer_participated", "參加過", "沒參加過"),
        when: careerDetail,
      },
      {
        field: "wants_fulltime_training",
        label: "願參加全日訓練課程",
        hint: "每月訓練時數 100 小時以上（學習獎勵金前提）",
        kind: "choice",
        choices: yesNo("wants_fulltime_training", "願意", "不考慮"),
        when: careerDetail,
      },
      {
        field: "ei_years",
        label: "就保年資",
        hint: "離職退保前 3 年內合計（年），可填小數",
        kind: "number",
        placeholder: "例如 2.5",
        float: true,
        when: (p) => p.employment_status === "involuntary_unemployed",
      },
      {
        field: "avg_insured_salary",
        label: "平均月投保薪資",
        hint: "離職前 6 個月平均，約等於月薪（上限 45,800）",
        kind: "number",
        placeholder: "例如 38000",
        when: (p) => p.employment_status === "involuntary_unemployed",
      },
      {
        field: "dependents",
        label: "受扶養眷屬數",
        hint: "無工作收入之父母、配偶、未成年或身障子女",
        kind: "number",
        placeholder: "例如 0",
        when: (p) => p.employment_status === "involuntary_unemployed",
      },
    ],
  },
  {
    title: "🧓 長照",
    fields: [
      {
        field: "care_level",
        label: "失能等級",
        hint: "由照管中心評估核定（1-8）；未評估可撥 1966，家中無失能者可略過",
        kind: "choice",
        choices: [
          { label: "第1級", set: { care_level: 1 } },
          { label: "2", set: { care_level: 2 } },
          { label: "3", set: { care_level: 3 } },
          { label: "4", set: { care_level: 4 } },
          { label: "5", set: { care_level: 5 } },
          { label: "6", set: { care_level: 6 } },
          { label: "7", set: { care_level: 7 } },
          { label: "8", set: { care_level: 8 } },
        ],
      },
      {
        field: "uses_residential_care",
        label: "入住（或考慮）住宿式機構",
        hint: "例如護理之家、老人福利機構（安養床除外）；沒評估過失能等級也可以填",
        kind: "choice",
        choices: yesNo("uses_residential_care", "是", "否"),
      },
      {
        field: "residential_basis",
        label: "住宿式機構補助資格",
        hint: "等級未達 4 級或還沒評估時才要填；前兩項都符合時選身心障礙證明",
        kind: "choice",
        choices: [
          { label: "有中度以上身心障礙證明", set: { residential_basis: "disability_moderate" } },
          { label: "112/1/1 前就入住到現在", set: { residential_basis: "resident_before_112" } },
          { label: "都沒有", set: { residential_basis: "none" } },
        ],
        when: (p) =>
          p.uses_residential_care === true && (p.care_level == null || p.care_level < 4),
      },
    ],
  },
];

// 選項是否為目前值：set 的每個 key 都與 profile 一致才算選中
export function choiceActive(choice: ProfileChoice, profile: ProfileData): boolean {
  return Object.entries(choice.set).every(
    ([key, value]) => profile[key as keyof ProfileData] === value,
  );
}

// 只送有值的欄位給後端（undefined/null 一律剔除）
export function cleanProfile(profile: ProfileData): ProfileData {
  return Object.fromEntries(
    Object.entries(profile).filter(([, v]) => v !== undefined && v !== null),
  ) as ProfileData;
}
