"""假的 LLM（tests/support/fake_llm.py）要能騙過真的問答程式：從 HTTP 走一遍。"""

import pytest
from app.chat.generate import chat_completion, stream_answer
from app.chat.models import Chunk
from app.chat.understand import understand
from tests.support.fake_llm import FakeLLM


@pytest.fixture
def llm(monkeypatch):
    with FakeLLM() as fake:
        for name, value in fake.environ().items():
            monkeypatch.setenv(name, value)
        yield fake


def _chunk(number, text):
    return Chunk(id=str(number), law_name="住宅法", ref=f"第{number}條", text=text,
                 source_url="https://example.gov.tw/", revised="民國115年01月01日", status="current")


def test_question_is_understood_and_needs_retrieval(llm):
    found = understand("有65歲以上的租金補貼嗎?")
    assert (found.intent, found.fills, found.need_retrieval) == ("question", {}, True)


def test_statement_fills_the_facts(llm):
    found = understand("我在台北市租屋，28歲單身")
    assert (found.intent, found.need_retrieval) == ("statement", False)
    assert found.fills == {"county": "臺北市", "age": 28, "married": False}


def test_unrelated_question_is_offtopic(llm):
    assert understand("python跟java的差異?").intent == "offtopic"


def test_answer_quotes_the_closest_sentences_and_marks_them(llm):
    chunks = [_chunk(1, "主管機關得辦理獎勵。"), _chunk(2, "押金之金額，不得逾二個月之租金總額。")]
    answer = "".join(stream_answer("押金最多可以收幾個月？", chunks))
    assert "押金之金額，不得逾二個月之租金總額。[2.1]" in answer
    assert "[1.1]" not in answer


def test_same_question_gets_the_same_answer(llm):
    chunks = [_chunk(1, "押金不得逾二個月。"), _chunk(2, "押金應返還。")]
    answers = {"".join(stream_answer("押金要還嗎？", chunks)) for _ in range(3)}
    assert len(answers) == 1


def test_requests_are_recorded(llm):
    chat_completion([{"role": "user", "content": "你好"}])
    assert [request["messages"] for request in llm.requests] == [[{"role": "user", "content": "你好"}]]
