"""LLM 生成 client：走 OpenAI 相容 chat/completions（阿里雲百煉 DashScope）。

環境變數（未設 API key 則不生成，/api/chat 退回模板回覆）：
- RENT_LLM_API_KEY：API 金鑰（未設則試 DASHSCOPE_API_KEY）
- RENT_LLM_BASE_URL：OpenAI 相容 base URL，預設國際版
  https://dashscope-intl.aliyuncs.com/compatible-mode/v1
  （中國站帳號改 https://dashscope.aliyuncs.com/compatible-mode/v1）
- RENT_LLM_MODEL：模型 id，預設 qwen3.7-plus
- RENT_LLM_ENABLE_THINKING：設 1 開啟深度思考（qwen3.7-plus 官方預設開啟，
  但思考內容不會串流給使用者、只拖慢首字 30 秒以上，故本專案預設關閉）
"""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from collections.abc import Iterator

from app.chat.guard import build_generation_messages
from app.chat.models import Chunk

logger = logging.getLogger("rent.generate")

DEFAULT_BASE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "qwen3.7-plus"


def _thinking_enabled() -> bool:
    return os.environ.get("RENT_LLM_ENABLE_THINKING", "0") == "1"


class OpenAICompatGenerator:
    """呼叫 OpenAI 相容 /chat/completions 產生附引用的白話回答。"""

    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    def _request(self, question: str, chunks: list[Chunk], stream: bool) -> urllib.request.Request:
        contexts = [f"{c.law_name} {c.ref}（{c.revised}）\n{c.text}" for c in chunks]
        payload: dict = {
            "model": self.model,
            "messages": build_generation_messages(question, contexts),
            "temperature": 0.2,  # 法規問答求穩定，不求發散
            "enable_thinking": _thinking_enabled(),
        }
        if stream:
            payload["stream"] = True
        return urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )

    def generate(self, question: str, chunks: list[Chunk]) -> str:
        req = self._request(question, chunks, stream=False)
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
            data = json.load(resp)
        usage = data.get("usage", {})
        logger.info(
            "LLM 生成完成：model=%s tokens(in/out)=%s/%s",
            data.get("model", self.model),
            usage.get("prompt_tokens", "?"),
            usage.get("completion_tokens", "?"),
        )
        return data["choices"][0]["message"]["content"].strip()

    def generate_stream(
        self,
        question: str,
        chunks: list[Chunk],
        groups: list[tuple[str, list[int]]] | None = None,
        rule_facts: list[str] | None = None,
    ) -> Iterator[str]:
        contexts = [f"{c.law_name} {c.ref}（{c.revised}）\n{c.text}" for c in chunks]
        return self.stream_messages(build_generation_messages(question, contexts, groups, rule_facts))

    def stream_messages(
        self,
        messages: list[dict[str, str]],
        timeout: int = 120,
        thinking: bool | None = None,
    ) -> Iterator[str]:
        """SSE 串流任意 messages：逐段 yield 生成文字（data: {...} 行，[DONE] 結束）。
        尾段 usage 會記錄 cached_tokens（百煉隱式 context cache 命中數）。
        thinking：每次請求覆蓋思考模式；None 時用環境變數預設。"""
        body = json.dumps(
            {
                "model": self.model,
                "messages": messages,
                "temperature": 0.2,
                "stream": True,
                "stream_options": {"include_usage": True},
                "enable_thinking": _thinking_enabled() if thinking is None else thinking,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        resp = urllib.request.urlopen(req, timeout=timeout)  # noqa: S310
        try:
            for raw in resp:
                line = raw.decode("utf-8", errors="ignore").strip()
                if not line.startswith("data:"):
                    continue
                data = line[len("data:"):].strip()
                if data == "[DONE]":
                    break
                obj = json.loads(data)
                usage = obj.get("usage")
                if usage:
                    details = usage.get("prompt_tokens_details") or {}
                    logger.info(
                        "LLM 串流 usage：in=%s out=%s cached=%s",
                        usage.get("prompt_tokens"), usage.get("completion_tokens"),
                        details.get("cached_tokens", 0),
                    )
                choices = obj.get("choices") or []
                if not choices:
                    continue  # usage 統計等尾段
                delta = choices[0].get("delta", {}).get("content")
                if delta:
                    yield delta
        finally:
            resp.close()


def get_generator() -> OpenAICompatGenerator | None:
    """有 API key 才回傳 generator；否則 None（呼叫端退回模板）。"""
    api_key = os.environ.get("RENT_LLM_API_KEY") or os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        return None
    return OpenAICompatGenerator(
        base_url=os.environ.get("RENT_LLM_BASE_URL", DEFAULT_BASE_URL),
        api_key=api_key,
        model=os.environ.get("RENT_LLM_MODEL", DEFAULT_MODEL),
    )


def stream_answer(
    question: str,
    chunks: list[Chunk],
    groups: list[tuple[str, list[int]]] | None = None,
    rule_facts: list[str] | None = None,
) -> Iterator[str] | None:
    """串流版：回傳文字片段疊代器；未設定 API key 回 None（呼叫端負責 fallback）。

    注意：疊代過程中的網路錯誤會在疊代時拋出，由呼叫端捕捉。
    """
    generator = get_generator()
    if generator is None:
        return None
    return generator.generate_stream(question, chunks, groups, rule_facts)


def chat_completion(
    messages: list[dict[str, str]],
    model: str | None = None,
    temperature: float = 0.0,
    timeout: int = 30,
) -> str | None:
    """單次非串流呼叫（供理解 pass 等輕量任務）；未設 key 或失敗回 None。"""
    generator = get_generator()
    if generator is None:
        return None
    body = json.dumps(
        {
            "model": model or generator.model,
            "messages": messages,
            "temperature": temperature,
            "enable_thinking": _thinking_enabled(),
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        generator.base_url + "/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {generator.api_key}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            data = json.load(resp)
        return data["choices"][0]["message"]["content"].strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("chat_completion 失敗：%s", exc)
        return None


def chat_completion_tools(
    messages: list[dict],
    tools: list[dict],
    model: str | None = None,
    temperature: float = 0.0,
    timeout: int = 60,
) -> dict | None:
    """帶工具定義的單次呼叫，回傳 assistant 訊息物件（可能含 tool_calls）。

    與 chat_completion 的差別：回的是整個 message dict 而非 content 字串，
    因為 agent 迴圈需要 tool_calls 與 content 兩者。未設 key 或失敗回 None。

    parallel_tool_calls=True 是必要的：百煉預設每次回應只回「一個」tool call，
    多面向問題會被迫拆成多輪往返。本專案三個工具都是唯讀、無副作用、彼此無依賴，
    適合一次要求多個。
    （https://help.aliyun.com/zh/model-studio/qwen-function-calling）

    注意 tool_choice 一律不指定（等同 auto）：qwen3.7-plus 預設開思考模式，
    而思考模式下只支援 tool_choice 為 auto/none，指定特定工具會直接報錯。
    """
    generator = get_generator()
    if generator is None:
        return None
    body = json.dumps(
        {
            "model": model or generator.model,
            "messages": messages,
            "tools": tools,
            "parallel_tool_calls": True,
            "temperature": temperature,
            "enable_thinking": _thinking_enabled(),
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        generator.base_url + "/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {generator.api_key}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            data = json.load(resp)
        return data["choices"][0]["message"]
    except Exception as exc:  # noqa: BLE001
        logger.warning("chat_completion_tools 失敗：%s", exc)
        return None


def strip_fences(text: str) -> str:
    """剝除 LLM 回覆外層的 markdown code fence（```json … ```）；無則原樣返回。
    供所有「LLM 回 JSON」的呼叫點（understand、agentic）共用。"""
    text = text.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    return m.group(1) if m else text


def generate_answer(question: str, chunks: list[Chunk]) -> str | None:
    """產生白話回答；未設定或呼叫失敗回 None（呼叫端負責 fallback，不讓問答整個掛掉）。"""
    generator = get_generator()
    if generator is None:
        return None
    try:
        return generator.generate(question, chunks)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="ignore")[:300]
        except Exception:  # noqa: BLE001
            pass
        logger.warning("LLM 生成失敗 HTTP %s：%s", exc.code, detail)
        return None
    except Exception as exc:  # noqa: BLE001
        logger.warning("LLM 生成失敗：%s", exc)
        return None
