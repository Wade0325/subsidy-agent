"""LLM 生成 client：走 OpenAI 相容 chat/completions（阿里雲百煉 DashScope）。

環境變數（未設 API key 則不生成，/api/chat 退回模板回覆）：
- RENT_LLM_API_KEY：API 金鑰（未設則試 DASHSCOPE_API_KEY）
- RENT_LLM_BASE_URL：OpenAI 相容 base URL，預設國際版
  https://dashscope-intl.aliyuncs.com/compatible-mode/v1
  （中國站帳號改 https://dashscope.aliyuncs.com/compatible-mode/v1）
- RENT_LLM_MODEL：模型 id，預設 qwen3.7-plus
- RENT_LLM_ENABLE_THINKING：設 1 開啟深度思考（qwen3.7-plus 官方預設開啟，
  但思考內容不會串流給使用者、只拖慢首字 30 秒以上，故本專案預設關閉）

對外入口：generate_answer（回 content）、chat_completion（回 content）、
chat_completion_tools（回整個 message，含 tool_calls）、stream_answer（串流）。
"""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from collections.abc import Iterator

from app import logs
from app.chat.citations import segments_of
from app.chat.guard import build_generation_messages
from app.chat.http import build_request, post_json
from app.chat.models import Chunk
from app.chat.segments import render_numbered

logger = logging.getLogger("rent.generate")

DEFAULT_BASE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "qwen3.7-plus"


def _thinking_enabled() -> bool:
    return os.environ.get("RENT_LLM_ENABLE_THINKING", "0") == "1"


def _contexts(chunks: list[Chunk]) -> list[str]:
    """每個來源逐句段列出「[n.k] 句段」，n 與 guard 的 [來源 n] 同為 1 起算的順序。"""
    return [
        f"《{c.law_name}》{c.ref}（{c.revised}）\n{render_numbered(c.text, segments_of(c), i + 1)}"
        for i, c in enumerate(chunks)
    ]


class OpenAICompatGenerator:
    """呼叫 OpenAI 相容 /chat/completions 產生附引用的白話回答。"""

    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    @property
    def endpoint(self) -> str:
        return self.base_url + "/chat/completions"

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}

    def _payload(self, messages: list[dict], **extra) -> dict:
        """共同欄位；extra 覆寫（model、temperature、tools、stream…）。"""
        return {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,  # 法規問答求穩定，不求發散
            "enable_thinking": _thinking_enabled(),
            **extra,
        }

    def complete(self, messages: list[dict], timeout: int = 60, **extra) -> dict:
        """非串流呼叫，回傳 choices[0].message（含 content 與可能的 tool_calls）。"""
        data = post_json(self.endpoint, self._payload(messages, **extra), self.headers, timeout)
        usage = data.get("usage", {})
        logger.info(
            "LLM 生成完成：model=%s tokens(in/out)=%s/%s",
            data.get("model", self.model),
            usage.get("prompt_tokens", "?"),
            usage.get("completion_tokens", "?"),
        )
        return data["choices"][0]["message"]

    def generate_stream(
        self,
        question: str,
        chunks: list[Chunk],
        groups: list[tuple[str, list[int]]] | None = None,
        rule_facts: list[str] | None = None,
    ) -> Iterator[str]:
        return self.stream_messages(
            build_generation_messages(question, _contexts(chunks), groups, rule_facts)
        )

    def stream_messages(
        self,
        messages: list[dict[str, str]],
        timeout: int = 120,
        thinking: bool | None = None,
    ) -> Iterator[str]:
        """SSE 串流任意 messages：逐段 yield 生成文字（data: {...} 行，[DONE] 結束）。
        thinking 覆蓋該次請求的思考模式；None 時用環境變數預設。"""
        payload = self._payload(
            messages,
            stream=True,
            stream_options={"include_usage": True},
            enable_thinking=_thinking_enabled() if thinking is None else thinking,
        )
        resp = urllib.request.urlopen(  # noqa: S310
            build_request(self.endpoint, payload, self.headers), timeout=timeout
        )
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


def _error_code(detail: str) -> str:
    """供應商回的錯誤代碼，例如 invalid_api_key。不寫它的訊息：有的服務會把整段提示放在裡面送回來。"""
    try:
        body = json.loads(detail)
    except json.JSONDecodeError:
        body = None
    if isinstance(body, dict):
        error = body.get("error")
        fields = error if isinstance(error, dict) else body
        for name in ("code", "type"):
            value = fields.get(name)
            if isinstance(value, str) and re.fullmatch(r"[A-Za-z][\w.-]{0,59}", value, re.ASCII):
                return value
    return "沒有代碼"


def _complete(messages: list[dict], timeout: int, model: str | None = None, **extra) -> dict | None:
    """所有非串流呼叫的共同入口：未設 key 或呼叫失敗一律回 None，不讓問答掛掉。"""
    generator = get_generator()
    if generator is None:
        return None
    if model:
        extra["model"] = model
    try:
        return generator.complete(messages, timeout=timeout, **extra)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="ignore")
        except Exception:  # noqa: BLE001
            pass
        logger.warning("LLM 呼叫失敗 HTTP %s（%s）", exc.code, _error_code(detail))
        logger.debug("LLM 的錯誤內容：%s", detail[:300])
    except Exception as exc:  # noqa: BLE001
        logger.warning("LLM 呼叫失敗：%s", logs.failure(exc))
    return None


def _content(message: dict | None) -> str | None:
    """取出 message 的文字內容；缺漏或非字串回 None（呼叫端負責 fallback）。"""
    text = (message or {}).get("content")
    return text.strip() if isinstance(text, str) else None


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


def generate_answer(question: str, chunks: list[Chunk]) -> str | None:
    """產生白話回答；未設定或呼叫失敗回 None（呼叫端負責 fallback，不讓問答整個掛掉）。"""
    return _content(_complete(build_generation_messages(question, _contexts(chunks)), timeout=60))


def chat_completion(
    messages: list[dict[str, str]],
    model: str | None = None,
    temperature: float = 0.0,
    timeout: int = 30,
) -> str | None:
    """單次非串流呼叫（供前置理解等輕量任務）；未設 key 或失敗回 None。"""
    return _content(_complete(messages, timeout=timeout, model=model, temperature=temperature))


def chat_completion_tools(
    messages: list[dict],
    tools: list[dict],
    model: str | None = None,
    temperature: float = 0.0,
    timeout: int = 60,
) -> dict | None:
    """帶工具定義的單次呼叫，回傳整個 assistant 訊息（agent 迴圈需要 tool_calls
    與 content 兩者）。未設 key 或失敗回 None。

    parallel_tool_calls=True 是必要的：百煉預設每次回應只回一個 tool call，
    多面向問題會被迫拆成多輪往返。
    （https://help.aliyun.com/zh/model-studio/qwen-function-calling）

    tool_choice 一律不指定（等同 auto）：思考模式下只支援 auto/none，
    指定特定工具會直接報錯。
    """
    return _complete(
        messages,
        timeout=timeout,
        model=model,
        temperature=temperature,
        tools=tools,
        parallel_tool_calls=True,
    )


def strip_fences(text: str) -> str:
    """剝除 LLM 回覆外層的 markdown code fence（```json … ```）；無則原樣返回。"""
    text = text.strip()
    m = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    return m.group(1) if m else text
