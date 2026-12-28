"""CODING_STANDARDS.md 裡能機械檢查的部分。"""

import ast
import functools
import re
from pathlib import Path

import pytest
from app.schemas import calc_io, chat_io, profile, scan_io

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
API_TS = ROOT / "frontend" / "src" / "api.ts"

# 連得到 LLM、嵌入、重排與向量庫的套件
SERVICE_CLIENTS = ("urllib.request", "http.client", "httpx", "requests", "aiohttp", "openai", "qdrant_client")


def _module(path):
    parts = path.relative_to(BACKEND).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


@functools.cache
def _imports():
    """每個後端模組 import 的名稱；`from a import b` 算 a 與 a.b。"""
    found = {}
    for path in sorted((BACKEND / "app").rglob("*.py")):
        names = found.setdefault(_module(path), set())
        for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert not node.level, f"{path}:{node.lineno}：用絕對路徑 import，這個檢查才看得懂"
                names.update((node.module, *(f"{node.module}.{alias.name}" for alias in node.names)))
    return found


def _connects_to_services(module):
    return any(name == client or name.startswith(f"{client}.")
               for name in _imports()[module] for client in SERVICE_CLIENTS)


def test_amounts_and_eligibility_never_reach_the_llm():
    chains = {name: name for name in _imports() if name.startswith("app.calc")}
    queue = list(chains)
    while queue:
        module = queue.pop()
        for name in _imports()[module] & _imports().keys() - chains.keys():
            chains[name] = f"{chains[module]} → {name}"
            queue.append(name)
    violations = [chain for name, chain in chains.items() if _connects_to_services(name)]
    assert violations == [], (
        "試算引擎載入了會連 LLM、嵌入、重排或向量庫的模組：\n  " + "\n  ".join(violations) + "\n"
        "金額與資格只由規則引擎依規則表算（docs/adr/0001）：同樣的資料每次都要算出同樣的結果，"
        "沒有網路與金鑰也算得出來。")


def test_only_the_chat_package_connects_to_services():
    violations = [name for name in _imports()
                  if _connects_to_services(name) and not name.startswith("app.chat.")]
    assert violations == [], (
        f"app/chat 以外的模組直接連外部服務：{violations}。搬進 backend/app/chat/："
        "CI 用資料夾判斷 PR 要不要跑評測（tools/pr_checks.py 的 EVAL_DIRS），放在外面就不會提醒。")


def _writes_an_exception(call, caught):
    source = ast.unparse(call)
    if not source.startswith("logger.") or source.startswith("logger.debug("):
        return False
    # 型別、logs.failure 的結果與 HTTP 狀態碼可以寫
    names = re.sub(r"(?:logs\.failure|type)\(\w+\)|\b\w+\.code\b", "", source)
    return source.startswith("logger.exception(") or "exc_info=" in source or any(
        re.search(rf"\b{name}\b", names) for name in caught)


def test_logs_never_include_the_message_of_an_exception():
    violations = []
    for path in sorted((BACKEND / "app").rglob("*.py")):
        nodes = list(ast.walk(ast.parse(path.read_bytes(), filename=str(path))))
        caught = {node.name for node in nodes if isinstance(node, ast.ExceptHandler) and node.name}
        violations += [f"{path.relative_to(ROOT).as_posix()}:{node.lineno}" for node in nodes
                       if isinstance(node, ast.Call) and _writes_an_exception(node, caught)]
    assert violations == [], (
        f"日誌直接寫了例外：{violations}。例外的訊息常帶著使用者填的內容，而視窗的訊息會被貼到公開的 Issue"
        "（docs/adr/0005）：改寫 app.logs.failure(exc)，它只寫型別與位置，系統與網路的錯誤才加上原因。")


# 前端手寫的型別 → 後端對應的模型；問答與試算的引用共用一個前端型別
API_TYPES = {
    "EstimatePayload": (calc_io.CalcInput,),
    "CalcResult": (calc_io.CalcResult,),
    "CalcStep": (calc_io.CalcStep,),
    "Citation": (chat_io.Citation, calc_io.EstimateCitation),
    "CitedSegment": (chat_io.CitedSegment,),
    "ProfileData": (profile.Profile,),
    "MissingField": (scan_io.MissingField,),
    "SchemeResult": (scan_io.SchemeResult,),
    "ScanResponse": (scan_io.ScanResponse,),
}


def _typescript_fields(interface):
    body = re.search(rf"^export interface {interface} \{{\n(.*?)^\}}", API_TS.read_text(encoding="utf-8"), re.M | re.S)
    assert body, f"frontend/src/api.ts 沒有 {interface}：改名或搬家的話，跟著改這個測試的 API_TYPES"
    return set(re.findall(r"^  (\w+)\??:", body[1], re.M))


@pytest.mark.parametrize("interface", API_TYPES)
def test_frontend_api_types_only_use_fields_the_backend_has(interface):
    # 前端多寫的欄位，讀到的是 undefined；送出去的會被 Pydantic 默默丟掉
    backend = {name for model in API_TYPES[interface] for name in model.model_fields}
    assert _typescript_fields(interface) - backend == set()


def test_frontend_sends_every_required_field():
    required = {name for name, field in calc_io.CalcInput.model_fields.items() if field.is_required()}
    assert required - _typescript_fields("EstimatePayload") == set()


def test_the_health_check_form_asks_for_every_profile_field():
    # 掃描結果的「補「…」」按鈕用欄位名找表單的那一列，表單沒有的欄位按了沒有反應
    fields = set(profile.Profile.model_fields)
    assert _typescript_fields("ProfileData") == fields

    form = (ROOT / "frontend/src/profile.ts").read_text(encoding="utf-8")
    rows = set(re.findall(r'\bfield: "(\w+)"', form))
    # 一個選項可以一次定好幾個欄位（婚姻狀態的選項同時定 newlywed 與 marriage_after_115）
    choices = {name for choice in re.findall(r"\bset: \{([^}]*)\}", form) for name in re.findall(r"(\w+):", choice)}
    assert rows | choices == fields
