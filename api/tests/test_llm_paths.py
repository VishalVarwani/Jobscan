"""The OpenAI code paths, driven by a fake client.

These tests cannot prove the live API behaves as documented, but they do pin down our side
of the contract: what we send, how the tool loop threads `previous_response_id` and
`function_call_output` items, how streamed events become UI events, that usage is recorded,
and that every failure degrades to the rule-based fallback instead of an error page.
"""

import json
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import func, select

from jobmate.config import get_settings
from jobmate.copilot.agent import run_turn
from jobmate.db import session_scope
from jobmate.ingest.normalize import job_id
from jobmate.llm.client import LLM, LLMUnavailable
from jobmate.models import LLMCall
from jobmate.schemas import ChatMessage, ParsedQuery

USAGE = NS(input_tokens=120, output_tokens=30)


class FakeResponses:
    """Scripted stand-in for `client.responses`."""

    def __init__(self, script=None, parsed=None, fail=False):
        self.script = list(script or [])
        self.parsed = parsed
        self.fail = fail
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("upstream 500")
        return iter(self.script.pop(0))

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("upstream 500")
        return NS(output_parsed=self.parsed, usage=USAGE)


def fake_llm(**kwargs) -> tuple[LLM, FakeResponses]:
    llm = LLM(get_settings())  # no key in tests, so no real client is built
    responses = FakeResponses(**kwargs)
    llm._client = NS(responses=responses, embeddings=None)
    return llm, responses


def llm_calls(kind: str) -> int:
    with session_scope() as db:
        return db.scalar(select(func.count()).select_from(LLMCall).where(LLMCall.kind == kind)) or 0


# ------------------------------------------------------------ structured output
@pytest.mark.db
def test_parse_sends_schema_and_records_usage(indexed_db):
    wanted = ParsedQuery(
        semantic_query="data engineer", keywords=["data engineer"], skills=[], location=None, country="DE",
        workplace="remote", seniority=None, employment_type=None, english_only=True, max_age_days=None,
    )
    llm, responses = fake_llm(parsed=wanted)
    before = llm_calls("understand_query")

    result = llm.parse(ParsedQuery, kind="understand_query", instructions="sys", user="remote DE jobs in Germany")

    assert result == wanted
    sent = responses.calls[0]
    assert sent["text_format"] is ParsedQuery and sent["model"] == get_settings().fast_model
    assert sent["instructions"] == "sys" and sent["input"] == [{"role": "user", "content": "remote DE jobs in Germany"}]
    assert sent["reasoning"] == {"effort": "low"}
    assert "temperature" not in sent  # reasoning models reject sampling parameters
    assert llm_calls("understand_query") == before + 1


@pytest.mark.db
def test_parse_failures_and_refusals_raise_one_exception_type(indexed_db):
    failing, _ = fake_llm(fail=True)
    with pytest.raises(LLMUnavailable):
        failing.parse(ParsedQuery, kind="understand_query", instructions="s", user="u")
    refusing, _ = fake_llm(parsed=None)  # refusal / truncated output: nothing parsable
    with pytest.raises(LLMUnavailable):
        refusing.parse(ParsedQuery, kind="understand_query", instructions="s", user="u")


def test_embeddings_are_batched_and_returned_in_input_order():
    llm = LLM(get_settings())
    batches = []

    def create(model, input, dimensions):
        batches.append(len(input))
        data = [NS(index=i, embedding=[float(len(text))]) for i, text in enumerate(input)]
        return NS(data=list(reversed(data)), usage=NS(prompt_tokens=1))  # API order is not guaranteed

    llm._client = NS(embeddings=NS(create=create))
    llm._record = lambda *args, **kwargs: None
    texts = ["x" * (i % 7 + 1) for i in range(200)]
    vectors = llm.embed(texts)
    assert batches == [96, 96, 8]
    assert [v[0] for v in vectors] == [float(len(t)) for t in texts]


def test_without_a_key_structured_calls_are_unavailable_but_embeddings_work():
    llm = LLM(get_settings())
    assert llm.enabled is False and llm.embedding_model == "local-hash-v1"
    with pytest.raises(LLMUnavailable):
        llm.parse(ParsedQuery, kind="x", instructions="s", user="u")
    assert len(llm.embed_one("data engineer")) == get_settings().embedding_dim


# ------------------------------------------------------------------ agent loop
def _function_call(name: str, args: dict, call_id: str = "call_1"):
    item = NS(type="function_call", name=name, arguments=json.dumps(args), call_id=call_id)
    return NS(type="response.output_item.done", item=item)


def _completed(response_id: str):
    return NS(type="response.completed", response=NS(id=response_id, usage=USAGE))


def _delta(text: str):
    return NS(type="response.output_text.delta", delta=text)


@pytest.mark.db
def test_agent_runs_tools_then_streams_a_cited_answer(indexed_db):
    target = job_id("sample", "s01")
    search_args = {
        "query": "senior data engineer spark", "location": None, "country": None, "workplace": None,
        "seniority": None, "english_only": None, "max_age_days": None, "limit": 3,
    }
    llm, responses = fake_llm(
        script=[
            [_function_call("search_jobs", search_args), _completed("resp_1")],
            [_delta("Start with the Nordlicht role "), _delta(f"[job:{target}]."), _completed("resp_2")],
        ]
    )
    # The tool searches the default index; make the fixture corpus visible for this test.
    settings = get_settings()
    settings.show_sample_jobs = True
    try:
        with session_scope() as db:
            events = list(run_turn(db, llm, [ChatMessage(role="user", content="best data engineer job?")], None, None))
    finally:
        settings.show_sample_jobs = False

    kinds = [event["type"] for event in events]
    assert kinds[0] == "tool" and events[0]["status"] == "running" and events[0]["args"] == search_args
    done_tool = next(e for e in events if e["type"] == "tool" and e["status"] == "done")
    assert "candidates" in done_tool["summary"]
    delivered = [event["job"]["id"] for event in events if event["type"] == "job"]
    assert target in delivered  # the cited job was sent to the UI, so the citation resolves
    assert "".join(e["text"] for e in events if e["type"] == "delta").endswith(f"[job:{target}].")
    assert events[-1] == {"type": "done", "mode": settings.chat_model}

    first, second = responses.calls
    assert first["stream"] is True and first["tools"] and "previous_response_id" not in first
    assert first["input"] == [{"role": "user", "content": "best data engineer job?"}]
    assert "untrusted" in first["instructions"]  # the injection guard is part of every turn
    # Second request continues the same response chain and returns the tool output by call id.
    assert second["previous_response_id"] == "resp_1"
    (output,) = second["input"]
    assert output["type"] == "function_call_output" and output["call_id"] == "call_1"
    assert output["output"].startswith("<tool_result>") and target in output["output"]


@pytest.mark.db
def test_agent_survives_bad_tool_calls_and_stops_at_the_step_budget(indexed_db):
    # The model keeps calling tools (one unknown, one with malformed arguments) forever.
    bad = NS(type="response.output_item.done", item=NS(type="function_call", name="search_jobs", arguments="{not json", call_id="c2"))
    script = [[_function_call("delete_everything", {}, "c1"), bad, _completed(f"resp_{i}")] for i in range(4)]
    script.append([_delta("Here is what I found."), _completed("resp_final")])
    llm, responses = fake_llm(script=script)

    with session_scope() as db:
        events = list(run_turn(db, llm, [ChatMessage(role="user", content="hi")], None, None))

    assert events[-1]["type"] == "done" and len(responses.calls) == 5
    assert responses.calls[-1]["tool_choice"] == "none"  # final step must answer, not call tools
    unknown = next(e for e in events if e["type"] == "tool" and e["name"] == "delete_everything" and e["status"] == "done")
    assert unknown["summary"] == "unknown tool"


@pytest.mark.db
def test_agent_reports_provider_failure_as_an_event_not_an_exception(indexed_db):
    llm, _ = fake_llm(fail=True)
    with session_scope() as db:
        events = list(run_turn(db, llm, [ChatMessage(role="user", content="hi")], None, None))
    assert [event["type"] for event in events] == ["error"]
