// 前後端通訊層。命名慣例：對外函式 apiXxx()；線路欄位維持 snake_case（與後端
// Pydantic 一致），TS 內部變數 camelCase。
export interface CalcStep {
  label: string;
  detail: string;
  source_url: string | null;
}

export interface CalcResult {
  eligible: boolean;
  ineligible_reasons: string[];
  warnings: string[];
  level: number | null;
  estimated_amount: number | null;
  steps: CalcStep[];
  // 依輸入個人化的法規引用（年齡定義、該縣市所得列、分級與加碼列），與問答模式同構
  citations: Citation[];
  sources: string[];
  disclaimer: string;
  rule_version: string;
}

export interface Meta {
  rule_version: string;
  counties: string[];
  district_counties: Record<string, string[]>;
  // 各縣市所得門檻（附表一，元/人/月）：前端據此算出全家門檻供所得題快選
  income_thresholds: Record<string, { normal: number; married_or_child: number }>;
}

// 答案引用到的句段：k 對應答案標記 [n.k]，start/end 為它在 Citation.text 中的位置
export interface CitedSegment {
  k: number;
  start: number;
  end: number;
}

export interface Citation {
  n: number;
  law_name: string;
  ref: string;
  url: string;
  revised: string;
  text: string;
  // 問答：答案實際引用到的句段，前端依位置標亮
  segments?: CitedSegment[];
  // 試算／健檢：依判定結果從原文挑出的引句
  quote?: string | null;
}

// /api/chat 為 NDJSON 串流：understanding?（前置理解）→ citations?（RAG 檢索預覽）
// → delta×N → citations（實際引用的來源與句段＋改寫後的完整答案 answer）→ done
export interface ChatUnderstanding {
  intent: "statement" | "question" | "mixed" | "offtopic";
  fills: Record<string, unknown>;
}

export interface ChatStreamHandlers {
  // answer：後端依引用改寫後的完整答案（來源重編號、刪除無效標記），有則取代串流累積的文字
  onCitations: (citations: Citation[], answer?: string) => void;
  onDelta: (text: string) => void;
  onUnderstanding?: (understanding: ChatUnderstanding) => void;
}

// 對齊後端 CalcInput
export interface EstimatePayload {
  county: string;
  district: string | null;
  age: number;
  married: boolean;
  newlywed: boolean;
  marriage_after_115: boolean;
  num_children: number;
  has_post_115_newborn: boolean;
  owns_home: boolean;
  monthly_income_total: number | null;
  // 自評「全家月所得是否低於門檻」；與 monthly_income_total 擇一
  income_below_threshold?: boolean | null;
  household_size: number | null;
  housing_legal: boolean;
  other_housing_subsidy: boolean;
  disadvantage: "none" | "mid_low_income" | "low_income";
  social_disadvantage: boolean;
}

// 補助健檢個人資料（對齊後端 Profile：所有欄位選填，缺欄由掃描結果回報）
export interface ProfileData {
  age?: number | null;
  disadvantage?: "none" | "mid_low_income" | "low_income" | null;
  social_disadvantage?: boolean | null;
  county?: string | null;
  district?: string | null;
  married?: boolean | null;
  newlywed?: boolean | null;
  marriage_after_115?: boolean | null;
  num_children?: number | null;
  has_post_115_newborn?: boolean | null;
  owns_home?: boolean | null;
  monthly_income_total?: number | null;
  income_below_threshold?: boolean | null;
  household_size?: number | null;
  housing_legal?: boolean | null;
  other_housing_subsidy?: boolean | null;
  employment_status?: "employed" | "voluntary_unemployed" | "involuntary_unemployed" | null;
  is_daytime_student?: boolean | null;
  pioneer_participated?: boolean | null;
  wants_fulltime_training?: boolean | null;
  ei_years?: number | null;
  avg_insured_salary?: number | null;
  dependents?: number | null;
  care_level?: number | null;
  uses_residential_care?: boolean | null;
  // 等級未達 4 級或未評估時，住宿式機構補助的其他資格
  residential_basis?: "disability_moderate" | "resident_before_112" | "none" | null;
}

// /api/scan 回傳：每方案一筆三態結果
export interface MissingField {
  field: string; // Profile 欄位名，前端據此對回表單欄位（#pf-<field>）
  label: string;
  hint?: string | null;
}

export interface SchemeResult {
  scheme_id: string;
  name: string;
  topic: "rent" | "ltc" | "career";
  status: "eligible" | "missing_info" | "ineligible";
  missing_fields: MissingField[];
  estimated_amount: number | null;
  amount_unit: string | null;
  reasons: string[];
  warnings: string[];
  steps: CalcStep[];
  citations: Citation[];
  rule_version: string;
  sources: string[];
  disclaimer: string;
}

export interface ScanResponse {
  results: SchemeResult[];
}

// 同源；開發時由 Vite proxy 轉發 /api 到後端 8000
const API_BASE = "";

// 主控台只印往來的路徑、狀態、時間與錯誤的種類：送出與收到的內容有個人資料（ADR 0005），要看時用開發者工具的 Network
function logRequest(method: string, path: string): void {
  console.info(`%c[api →] ${method} ${path}`, "color:#2f6b4f;font-weight:bold");
}

function logResponse(method: string, path: string, status: number, ms: number): void {
  const ok = status >= 200 && status < 300;
  console.info(
    `%c[api ←] ${method} ${path} ${status} (${ms.toFixed(0)}ms)`,
    `color:${ok ? "#2f6b4f" : "#c0392b"};font-weight:bold`,
  );
}

// 錯誤的訊息可能帶著內容，例如 JSON.parse 會引用壞掉的那一段
export function errorKind(error: unknown): string {
  return error instanceof Error ? error.name : typeof error;
}

function logError(method: string, path: string, error: unknown): void {
  console.error(`[api ✗] ${method} ${path} 失敗：${errorKind(error)}`);
}

async function apiJson<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
  const started = performance.now();
  logRequest(method, path);
  try {
    const response = await fetch(
      API_BASE + path,
      body === undefined
        ? undefined
        : {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          },
    );
    const data = (await response.json()) as T;
    logResponse(method, path, response.status, performance.now() - started);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return data;
  } catch (error) {
    logError(method, path, error);
    throw error;
  }
}

export function apiGetMeta(): Promise<Meta> {
  return apiJson<Meta>("GET", "/api/meta");
}

export function apiPostEstimate(payload: EstimatePayload): Promise<CalcResult> {
  return apiJson<CalcResult>("POST", "/api/estimate", payload);
}

// 補助健檢：一次掃描所有方案（純確定性查表，不經 LLM）
export function apiPostScan(profile: ProfileData): Promise<ScanResponse> {
  return apiJson<ScanResponse>("POST", "/api/scan", profile);
}

// 後端語料分包代號的單一型別來源（backend ChatIn.topic 同步維護）
export type CorpusTopic = "rent" | "ltc" | "career";

// 串流問答；回傳 done 事件的 generated：true=LLM 生成，false=罐頭/模板訊息
export async function apiPostChatStream(
  message: string,
  topic: CorpusTopic,
  thinking: boolean,
  handlers: ChatStreamHandlers,
): Promise<{ generated: boolean }> {
  const path = "/api/chat";
  const started = performance.now();
  logRequest("POST", path);
  try {
    const response = await fetch(API_BASE + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, topic, thinking }),
    });
    if (!response.ok || !response.body) {
      logResponse("POST", path, response.status, performance.now() - started);
      throw new Error(`HTTP ${response.status}`);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let generated = false;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let newline: number;
      while ((newline = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, newline).trim();
        buffer = buffer.slice(newline + 1);
        if (!line) continue;
        const event = JSON.parse(line) as
          | ({ type: "understanding" } & ChatUnderstanding)
          | { type: "citations"; citations: Citation[]; answer?: string }
          | { type: "delta"; text: string }
          | { type: "done"; generated?: boolean };
        if (event.type === "understanding") {
          handlers.onUnderstanding?.({ intent: event.intent, fills: event.fills ?? {} });
        } else if (event.type === "citations") handlers.onCitations(event.citations, event.answer);
        else if (event.type === "delta") handlers.onDelta(event.text);
        else if (event.type === "done") generated = event.generated ?? false;
      }
    }
    logResponse("POST", path, response.status, performance.now() - started);
    return { generated };
  } catch (error) {
    logError("POST", path, error);
    throw error;
  }
}
