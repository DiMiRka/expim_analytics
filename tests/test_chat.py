import asyncio
import json

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.assistant import chat
from app.assistant.figures import missing_figures
from app.assistant.models import load_model
from app.assistant.models.base import AssistantMessage, ModelError, ToolCall
from app.assistant.models.claude import ClaudeModel
from app.assistant.models.openai_compatible import OpenAICompatibleModel
from app.main import app
from app.web.dependencies import AssistantState, get_assistant
from tests.helpers import dec


@pytest.fixture(autouse=True)
def use_test_schema(monkeypatch, schema, conn):
    monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema}")


class ScriptedModel:
    name = "scripted"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    async def reply(self, system, messages, tools):
        self.requests.append((system, list(messages), tools))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def call(tool, **arguments):
    return AssistantMessage("", (ToolCall("call-1", tool, arguments),))


def say(text):
    return AssistantMessage(text)


def ask(model, question="Сколько заработали?", history=(), start=None, end=None):
    return asyncio.run(chat.ask(model, question, list(history), start, end))


def test_slow_model_is_stopped(monkeypatch):
    class SlowModel:
        name = "slow"

        async def reply(self, system, messages, tools):
            await asyncio.sleep(30)

    monkeypatch.setattr(chat, "ANSWER_SECONDS", 0.05)
    with pytest.raises(ModelError, match="не успела ответить"):
        ask(SlowModel())


def test_model_reads_report_and_answer_names_its_source():
    model = ScriptedModel(call("profit_report"), say("Прибыль 1 610 ₽, маржа 23,33%"))

    answer = ask(model)

    result = model.requests[1][1][-1]
    assert not result.is_error
    assert json.loads(result.text)["totals"]["profit_rub"] == 1610
    assert answer.text == "Прибыль 1 610 ₽, маржа 23,33%"
    assert answer.sources == ["Прибыль за период: 01.12.2026 – 07.12.2026"]
    assert answer.missing_figures == []


def test_invented_figure_is_marked():
    model = ScriptedModel(call("profit_report"), say("Прибыль 1 610 ₽, в январе будет 5 000 ₽"))

    assert ask(model).missing_figures == ["5 000 ₽"]


def test_figure_without_reading_reports_is_marked():
    answer = ask(ScriptedModel(say("Прибыль 1 610 ₽")))

    assert (answer.sources, answer.missing_figures) == ([], ["1 610 ₽"])


@pytest.mark.parametrize(
    ("text", "missing"),
    [
        ("Маржа 23%, точнее 23,3% или 23,33%", []),
        ("Маржа 24%", ["24%"]),
        ("Убыток 150 ₽ за 05.12", []),
        ("05.12 650 ₽", ["650 ₽"]),
        ("1\u00a0610\u00a0₽, 1610 руб. и 1 610,00 ₽", []),
        ("Продано 5 шт в 2026 году", []),
    ],
)
def test_figures_are_compared_with_reports(text, missing):
    report = {"totals": {"profit_rub": 1610.0, "margin_percent": 23.33}, "rows": [{"profit_rub": -150.0}]}

    assert missing_figures(text, [report]) == missing


def test_model_can_correct_a_wrong_request():
    model = ScriptedModel(
        call("profit_report", start="2026-12-07", end="2026-12-06"),
        AssistantMessage("", (ToolCall("call-2", "stock_report", None),)),
        call("delete_sales"),
        call("stock_report"),
        say("В остатках 2 800 ₽"),
    )

    answer = ask(model)

    errors = [message for message in model.requests[-1][1] if getattr(message, "is_error", False)]
    assert ["Начало периода позже конца" in errors[0].text, "JSON" in errors[1].text] == [True, True]
    assert "delete_sales" in errors[2].text
    assert answer.sources == ["Остатки на дату: 07.12.2026"]


def test_endless_dialog_is_stopped():
    model = ScriptedModel(*[call("profit_report")] * 20)

    with pytest.raises(ModelError, match="не дошла до ответа"):
        ask(model)
    assert len(model.requests) == chat.MAX_STEPS


def test_model_knows_period_and_previous_questions():
    model = ScriptedModel(say("Не знаю"))

    ask(model, "А на WB?", [("Прибыль на Ozon?", "1 410 ₽")], dec(1), dec(7))

    system, messages, _ = model.requests[0]
    assert "с 2026-12-01 по 2026-12-07" in system
    assert [message.text for message in messages] == ["Прибыль на Ozon?", "1 410 ₽", "А на WB?"]


GPT_CALL = {
    "role": "assistant", "content": None, "reasoning_details": [{"type": "reasoning.text", "text": "думаю"}],
    "tool_calls": [
        {
            "id": "a", "type": "function", "function": {"name": "profit_report", "arguments": "{}"},
            "extra_content": {"google": {"thought_signature": "подпись"}},
        },
        {"id": "b", "type": "function", "function": {"name": "stock_report", "arguments": '{"as_of": "2026-12-07"}'}},
    ],
}
CLAUDE_CALL = [
    {"type": "thinking", "thinking": "", "signature": "подпись"},
    {"type": "tool_use", "id": "a", "name": "profit_report", "input": {}},
    {"type": "tool_use", "id": "b", "name": "stock_report", "input": {"as_of": "2026-12-07"}},
    {"type": "tool_use", "id": "c", "name": "stock_report", "input": {"as_of": "вчера"}},
]
ANSWER = "Прибыль 1 610 ₽, в остатках 2 800 ₽"


def gpt(message, finish_reason="stop"):
    choice = {"index": 0, "message": message, "finish_reason": finish_reason}
    return {"id": "1", "object": "chat.completion", "created": 1, "model": "m", "choices": [choice]}


def claude(content, stop_reason="end_turn"):
    usage = {"input_tokens": 1, "output_tokens": 1}
    return {
        "id": "1", "type": "message", "role": "assistant", "model": "m",
        "content": content, "stop_reason": stop_reason, "stop_sequence": None, "usage": usage,
    }


def connect(adapter, *responses, status=200, message="нет", effort=None):
    """Настоящий SDK, подменена только сеть"""
    sent, queue = [], list(responses)

    def handle(request):
        sent.append(json.loads(request.content))
        return httpx2.Response(status, json=queue.pop(0) if queue else [{"error": {"message": message}}])

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handle))
    return adapter("m", "secret-key", effort=effort, http_client=client), sent


def test_gpt_protocol():
    model, sent = connect(
        OpenAICompatibleModel, gpt(GPT_CALL, "tool_calls"), gpt({"role": "assistant", "content": ANSWER})
    )

    answer = ask(model)

    assert (answer.text, answer.missing_figures) == (ANSWER, [])
    assert [tool["function"]["name"] for tool in sent[0]["tools"]] == ["profit_report", "stock_report", "sales_details"]
    system, question, called, first, second = sent[1]["messages"]
    assert (system["role"], question) == ("system", {"role": "user", "content": "Сколько заработали?"})
    assert called["tool_calls"] == GPT_CALL["tool_calls"]
    assert called["reasoning_details"] == GPT_CALL["reasoning_details"]
    assert [(m["role"], m["tool_call_id"]) for m in (first, second)] == [("tool", "a"), ("tool", "b")]


def test_claude_protocol():
    model, sent = connect(
        ClaudeModel, claude(CLAUDE_CALL, "tool_use"), claude([{"type": "text", "text": ANSWER}])
    )

    answer = ask(model)

    assert (answer.text, answer.missing_figures) == (ANSWER, [])
    assert [tool["name"] for tool in sent[0]["tools"]] == ["profit_report", "stock_report", "sales_details"]
    question, called, results = sent[1]["messages"]
    assert question == {"role": "user", "content": "Сколько заработали?"}
    assert called["content"][0]["signature"] == "подпись"
    assert [(r["tool_use_id"], r["is_error"]) for r in results["content"]] == [("a", False), ("b", False), ("c", True)]


@pytest.mark.parametrize(
    ("adapter", "response", "setting"),
    [
        (OpenAICompatibleModel, gpt({"role": "assistant", "content": "Да"}), {"reasoning_effort": "medium"}),
        (ClaudeModel, claude([{"type": "text", "text": "Да"}]), {"output_config": {"effort": "medium"}}),
    ],
)
def test_effort_is_sent_only_when_set(adapter, response, setting):
    model, sent = connect(adapter, response, effort="medium")
    ask(model)
    plain, sent_without = connect(adapter, response)
    ask(plain)

    assert sent[0] == sent_without[0] | setting != sent_without[0]


@pytest.mark.parametrize("adapter", [OpenAICompatibleModel, ClaudeModel])
@pytest.mark.parametrize(
    ("status", "message", "reason"),
    [
        (401, "", "Ключ не подошёл"),
        (400, "Please pass a valid API key", "Ключ не подошёл"),
        (400, "User location is not supported for the API use.", "не работает в вашей стране"),
        (404, "", "Модель m недоступна"),
        (400, "", "код 400"),
    ],
)
def test_service_errors_are_explained(adapter, status, message, reason, caplog):
    model, _ = connect(adapter, status=status, message=message)

    with pytest.raises(ModelError, match=reason) as error:
        ask(model)
    assert "secret-key" not in str(error.value) + caplog.text


@pytest.mark.parametrize(
    ("adapter", "response"),
    [
        (OpenAICompatibleModel, gpt({"role": "assistant", "content": "Приб"}, "length")),
        (ClaudeModel, claude([{"type": "text", "text": "Приб"}], "max_tokens")),
        (ClaudeModel, claude([], "refusal")),
        (OpenAICompatibleModel, gpt({"role": "assistant", "content": ""})),
    ],
)
def test_cut_or_empty_answer_is_not_shown(adapter, response):
    with pytest.raises(ModelError):
        ask(connect(adapter, response)[0])


def test_model_is_chosen_in_environment(monkeypatch):
    for name in ("LLM_PROVIDER", "LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "LLM_EFFORT"):
        monkeypatch.delenv(name, raising=False)
    assert load_model() is None

    monkeypatch.setenv("LLM_API_KEY", "key")
    with pytest.raises(ModelError, match="LLM_MODEL"):
        load_model()

    monkeypatch.setenv("LLM_MODEL", "any")
    assert isinstance(load_model(), OpenAICompatibleModel)

    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    assert isinstance(load_model(), ClaudeModel)

    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    with pytest.raises(ModelError, match="openai, anthropic"):
        load_model()


@pytest.fixture
def open_site(monkeypatch, schema):
    def open_with(state):
        app.dependency_overrides[get_assistant] = lambda: state
        return TestClient(app)

    yield open_with
    app.dependency_overrides.clear()


def test_page_works_without_key(open_site):
    page = open_site(AssistantState()).get("/").text

    assert "Ассистент не подключён" in page
    assert 'id="assistant-form"' not in page
    assert "23,33%" in page


def test_page_works_with_wrong_settings(open_site):
    client = open_site(AssistantState(problem="Укажите LLM_MODEL в .env"))

    assert "Укажите LLM_MODEL в .env" in client.get("/").text
    assert "Укажите LLM_MODEL в .env" in client.post("/assistant", data={"question": "Прибыль?"}).text


def test_question_from_page(open_site):
    model = ScriptedModel(call("profit_report"), say("Прибыль 1 610 ₽ <script>alert(1)</script>, план 9 999 ₽"))
    client = open_site(AssistantState(model))

    turn = client.post(
        "/assistant",
        data={"question": "Почему?", "asked": ["Раньше"], "answered": ["Ответ"], "start": "2026-12-01", "end": ""},
    ).text

    system, messages, _ = model.requests[0]
    assert [message.text for message in messages] == ["Раньше", "Ответ", "Почему?"]
    assert "с 2026-12-01 по последнюю операцию" in system
    assert "Прочитано: Прибыль за период: 01.12.2026 – 07.12.2026" in turn
    assert "Проверьте: 9 999 ₽" in turn
    assert 'name="asked" value="Почему?"' in turn
    assert "<script>" not in turn


def test_failed_question_stays_out_of_history(open_site):
    client = open_site(AssistantState(ScriptedModel(ModelError("Лимит запросов к модели исчерпан"))))

    turn = client.post("/assistant", data={"question": "Почему?"}).text

    assert "Лимит запросов к модели исчерпан" in turn
    assert 'name="asked"' not in turn
    assert "Напишите вопрос" in client.post("/assistant", data={"question": "  "}).text
