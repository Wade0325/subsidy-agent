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
  sources: string[];
  disclaimer: string;
  rule_version: string;
}

export interface Meta {
  rule_version: string;
  counties: string[];
  district_counties: Record<string, string[]>;
}

export interface Citation {
  n: number;
  law_name: string;
  ref: string;
  url: string;
  revised: string;
  text: string;
}

export interface ChatReply {
  answer: string;
  citations: Citation[];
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
  monthly_income_total: number;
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

export function apiPostChat(message: string): Promise<ChatReply> {
  return apiPost<ChatReply>("/api/chat", { message });
}
