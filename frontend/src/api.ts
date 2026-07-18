// 前後端通訊層：集中所有 API 呼叫與詳細 log。
// 命名慣例：
//   - 對外函式一律 apiXxx()
//   - 線路（wire）欄位維持 snake_case，與後端 Pydantic 一致
//   - TS 內部變數一律 camelCase

// ---- 與後端一致的資料型別 ----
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
  // 依輸入個人化的法規引用（年齡定義、所得基準該縣市列、分級與加碼列等），
  // 與問答模式同構，直接餵左欄來源面板
  citations: Citation[];
  sources: string[];
  disclaimer: string;
  rule_version: string;
}

export interface Meta {
  rule_version: string;
  counties: string[];
  district_counties: Record<string, string[]>;
  // 各縣市所得門檻（附表一，元/人/月）：所得題據此當場算出全家門檻供快選
  income_thresholds: Record<string, { normal: number; married_or_child: number }>;
}

export interface Citation {
  n: number;
  law_name: string;
  ref: string;
  url: string;
  revised: string;
  text: string;
  // 模型抄錄且經後端逐字驗證的支撐句；null/缺漏時前端退回關鍵字定位
  quote?: string | null;
}

// /api/chat 為 NDJSON 串流：understanding?（理解 pass）→ citations → delta×N → done
export interface ChatUnderstanding {
  intent: "statement" | "question" | "mixed" | "offtopic";
  fills: Record<string, unknown>;
}

export interface ChatStreamHandlers {
  onCitations: (citations: Citation[]) => void;
  onDelta: (text: string) => void;
  onUnderstanding?: (understanding: ChatUnderstanding) => void;
}

// 送往 /api/estimate 的酬載（snake_case，對齊後端 CalcInput）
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
  // 官方試算同款自評：全家月所得是否低於門檻；與 monthly_income_total 擇一
  income_below_threshold?: boolean | null;
  household_size: number | null;
  housing_legal: boolean;
  other_housing_subsidy: boolean;
  disadvantage: "none" | "mid_low_income" | "low_income";
  social_disadvantage: boolean;
}

// 同源；開發時由 Vite proxy 轉發 /api 到後端 8000
const API_BASE = "";

function logRequest(method: string, path: string, body?: unknown): void {
  console.info(`%c[api →] ${method} ${path}`, "color:#2f6b4f;font-weight:bold");
  if (body !== undefined) console.debug("[api →] payload", body);
}

function logResponse(
  method: string,
  path: string,
  status: number,
  ms: number,
  data: unknown,
): void {
  const ok = status >= 200 && status < 300;
  console.info(
    `%c[api ←] ${method} ${path} ${status} (${ms.toFixed(0)}ms)`,
    `color:${ok ? "#2f6b4f" : "#c0392b"};font-weight:bold`,
  );
  console.debug("[api ←] data", data);
}

function logError(method: string, path: string, error: unknown): void {
  console.error(`[api ✗] ${method} ${path} 連線失敗`, error);
}

async function apiGet<T>(path: string): Promise<T> {
  const started = performance.now();
  logRequest("GET", path);
  try {
    const response = await fetch(API_BASE + path);
    const data = (await response.json()) as T;
    logResponse("GET", path, response.status, performance.now() - started, data);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return data;
  } catch (error) {
    logError("GET", path, error);
    throw error;
  }
}

async function apiPost<T>(path: string, body: unknown): Promise<T> {
  const started = performance.now();
  logRequest("POST", path, body);
  try {
    const response = await fetch(API_BASE + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = (await response.json()) as T;
    logResponse("POST", path, response.status, performance.now() - started, data);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return data;
  } catch (error) {
    logError("POST", path, error);
    throw error;
  }
}

export function apiGetMeta(): Promise<Meta> {
  return apiGet<Meta>("/api/meta");
}

export function apiPostEstimate(payload: EstimatePayload): Promise<CalcResult> {
  return apiPost<CalcResult>("/api/estimate", payload);
}

// 後端語料分包代號的單一型別來源（backend ChatIn.topic 同步維護）
export type CorpusTopic = "rent" | "ltc" | "career";

// 串流問答：邊收邊回呼；resolve 回傳 done 事件的 generated（是否為 LLM 生成，
// false = 罐頭/模板訊息）
export async function apiPostChatStream(
  message: string,
  topic: CorpusTopic,
  thinking: boolean,
  handlers: ChatStreamHandlers,
): Promise<{ generated: boolean }> {
  const path = "/api/chat";
  const started = performance.now();
  logRequest("POST", path, { message, topic, thinking });
  try {
    const response = await fetch(API_BASE + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, topic, thinking }),
    });
    if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`);
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let deltaCount = 0;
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
          | { type: "citations"; citations: Citation[] }
          | { type: "delta"; text: string }
          | { type: "done"; generated?: boolean };
        if (event.type === "understanding") {
          handlers.onUnderstanding?.({ intent: event.intent, fills: event.fills ?? {} });
        } else if (event.type === "citations") handlers.onCitations(event.citations);
        else if (event.type === "delta") {
          deltaCount++;
          handlers.onDelta(event.text);
        } else if (event.type === "done") {
          generated = event.generated ?? false;
        }
      }
    }
    logResponse("POST", path, response.status, performance.now() - started, {
      streamed_deltas: deltaCount,
      generated,
    });
    return { generated };
  } catch (error) {
    logError("POST", path, error);
    throw error;
  }
}
