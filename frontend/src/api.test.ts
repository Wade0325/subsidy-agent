import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { apiPostChatStream, apiPostScan, type ChatStreamHandlers } from "./api";

// 把位元組切成固定大小的片段送出：網路不會剛好在換行或字的邊界斷開
function respondWith(body: string, chunkSize: number, status = 200): void {
  const bytes = new TextEncoder().encode(body);
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (let i = 0; i < bytes.length; i += chunkSize) controller.enqueue(bytes.slice(i, i + chunkSize));
      controller.close();
    },
  });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(stream, { status })));
}

function recorder() {
  const calls: unknown[][] = [];
  const handlers: ChatStreamHandlers = {
    onUnderstanding: (understanding) => calls.push(["understanding", understanding]),
    onCitations: (citations, answer) => calls.push(["citations", citations, answer]),
    onDelta: (text) => calls.push(["delta", text]),
  };
  return { calls, handlers };
}

const lines = (...events: object[]) => events.map((event) => `${JSON.stringify(event)}\n`).join("");

beforeEach(() => {
  for (const method of ["info", "debug", "error"] as const) vi.spyOn(console, method).mockImplementation(() => {});
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("apiPostChatStream：問答的 NDJSON 串流", () => {
  const body = lines(
    { type: "understanding", intent: "question", fills: { age: 28 } },
    { type: "citations", citations: [] },
    { type: "delta", text: "押金不得逾" },
    { type: "delta", text: "二個月" },
    { type: "citations", citations: [], answer: "押金不得逾二個月[1.1]" },
    { type: "done", generated: true },
  );

  it.each([1, 7, 4096])("每次收到 %i 個位元組，事件都照順序、文字不會壞掉", async (chunkSize) => {
    respondWith(body, chunkSize);
    const { calls, handlers } = recorder();

    const result = await apiPostChatStream("押金？", "rent", false, handlers);

    expect(result).toEqual({ generated: true });
    expect(calls).toEqual([
      ["understanding", { intent: "question", fills: { age: 28 } }],
      ["citations", [], undefined],
      ["delta", "押金不得逾"],
      ["delta", "二個月"],
      ["citations", [], "押金不得逾二個月[1.1]"],
    ]);
  });

  it("罐頭回覆不算 LLM 生成的", async () => {
    respondWith(lines({ type: "delta", text: "換個問題" }, { type: "done", generated: false }), 4096);
    expect(await apiPostChatStream("天氣？", "rent", false, recorder().handlers)).toEqual({ generated: false });
  });

  it("把主題與思考模式一起送出去", async () => {
    respondWith(lines({ type: "done" }), 4096);
    await apiPostChatStream("長照3.0？", "ltc", true, recorder().handlers);

    const [path, request] = vi.mocked(fetch).mock.calls[0];
    expect(path).toBe("/api/chat");
    expect(JSON.parse(request?.body as string)).toEqual({ message: "長照3.0？", topic: "ltc", thinking: true });
  });
});

describe("瀏覽器的主控台", () => {
  // 錯誤物件印出來會連訊息一起，JSON.stringify 卻只給 {}
  const printed = () =>
    [console.info, console.debug, console.error]
      .flatMap((method) => vi.mocked(method).mock.calls.flat())
      .map((arg) => (arg instanceof Error ? String(arg) : JSON.stringify(arg)))
      .join("\n");

  it("不印提問、填的內容與後端回的結果", async () => {
    respondWith(lines({ type: "understanding", intent: "mixed", fills: { age: 37 } }, { type: "done" }), 4096);
    await apiPostChatStream("我 37 歲，月薪 38765 元", "rent", false, recorder().handlers);
    respondWith(JSON.stringify({ results: [{ reasons: ["月所得 38765 元超過門檻"] }] }), 4096);
    await apiPostScan({ age: 37, monthly_income_total: 38765 });

    expect(printed()).toContain("/api/chat 200");
    expect(printed()).toContain("/api/scan 200");
    expect(printed()).not.toContain("38765");
  });

  it.each([
    ["問答", () => apiPostChatStream("押金？", "rent", false, recorder().handlers)],
    ["健檢", () => apiPostScan({ age: 37 })],
  ])("%s 收到壞掉的回應時，只印錯誤的種類", async (_name, call) => {
    respondWith("月所得 38765 元\n", 4096); // JSON.parse 的錯誤訊息會帶著原文
    await expect(call()).rejects.toThrow("38765");
    expect(printed()).toContain("SyntaxError");
    expect(printed()).not.toContain("38765");
  });

  it("問答失敗時看得到 HTTP 狀態", async () => {
    respondWith("{}", 4096, 503);
    await expect(apiPostChatStream("押金？", "rent", false, recorder().handlers)).rejects.toThrow();
    expect(printed()).toContain("/api/chat 503");
  });
});

describe("後端回錯誤時", () => {
  it.each([
    ["問答", () => apiPostChatStream("押金？", "rent", false, recorder().handlers)],
    ["健檢", () => apiPostScan({ age: 28 })],
  ])("%s 會丟出錯誤，由畫面決定怎麼說", async (_name, call) => {
    respondWith("{}", 4096, 500);
    await expect(call()).rejects.toThrow("HTTP 500");
  });
});
