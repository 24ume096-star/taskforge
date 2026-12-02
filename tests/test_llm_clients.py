"""Model clients against local fakes: the Messages API streaming protocol and
the novelty guard on the toy repository."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from taskforge.llm.anthropic_api import AnthropicClient
from taskforge.novelty import novelty_check
from taskforge.runners import LocalBackend

EVENTS = [
    ("message_start", {"type": "message_start", "message": {"model": "claude-opus-5-5", "usage": {"input_tokens": 12}}}),
    ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking"}}),
    ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "hmm"}}),
    ("content_block_delta", {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "Hello, "}}),
    ("content_block_delta", {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "world"}}),
    ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 7}}),
    ("message_stop", {"type": "message_stop"}),
]


class FakeAPI(BaseHTTPRequestHandler):
    requests: list[dict] = []
    fail_first = 0

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        FakeAPI.requests.append({"headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
        if FakeAPI.fail_first > 0:
            FakeAPI.fail_first -= 1
            self.send_response(529)
            self.send_header("retry-after", "0")
            self.end_headers()
            self.wfile.write(b'{"type":"error","error":{"type":"overloaded_error"}}')
            return
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for event, data in EVENTS:
            self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def fake_api():
    server = HTTPServer(("127.0.0.1", 0), FakeAPI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    FakeAPI.requests = []
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_anthropic_streaming_and_retry(fake_api):
    FakeAPI.fail_first = 1
    client = AnthropicClient(model="claude-opus-5-5", api_key="test-key", base_url=fake_api, max_retries=3)
    response = client.complete(system="sys", prompt="hi", stage="test", max_tokens=100)
    assert response.text == "Hello, world"
    assert response.stop_reason == "end_turn"
    assert response.usage == {"input_tokens": 12, "output_tokens": 7}
    assert len(FakeAPI.requests) == 2  # one overloaded response, then success
    sent = FakeAPI.requests[-1]
    assert sent["headers"]["x-api-key"] == "test-key"
    assert sent["headers"]["anthropic-version"]
    assert sent["body"]["stream"] is True
    assert sent["body"]["messages"] == [{"role": "user", "content": "hi"}]
    assert "temperature" not in sent["body"]


def test_novelty_guard(toy_profile, tmp_path, local_python):
    local = LocalBackend(toy_profile, tmp_path / "ws")
    local.prepare()
    novel = novelty_check(toy_profile, local.repo_dir, ["excited"], fetch=False)
    assert novel["verdict"] == "novel"
    existing = novelty_check(toy_profile, local.repo_dir, ["greet"], fetch=False)
    assert existing["verdict"] == "exists-at-base"


# ---------------------------------------------------------------- OpenAI-compatible

CHUNKS = [
    {"model": "deepseek-ai/DeepSeek-V4.1-Flash-1017-fast",
     "choices": [{"index": 0, "delta": {"role": "assistant", "reasoning_content": "let me think"}}]},
    {"choices": [{"index": 0, "delta": {"content": "<think>scratch ```python\nx\n```</think>\n"}}]},
    {"choices": [{"index": 0, "delta": {"content": "Hello, "}}]},
    {"choices": [{"index": 0, "delta": {"content": "world"}, "finish_reason": "stop"}]},
    {"choices": [], "usage": {"prompt_tokens": 21, "completion_tokens": 9, "total_tokens": 30}},
]


class FakeOpenAI(BaseHTTPRequestHandler):
    requests: list[dict] = []
    script: list[tuple[int, str]] = []  # queued error responses before success

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        FakeOpenAI.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                    "body": body})
        if FakeOpenAI.script and FakeOpenAI.script[0][0] == "length":
            FakeOpenAI.script.pop(0)  # a reasoning trace that eats the whole budget
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            for chunk in (
                {"choices": [{"delta": {"reasoning_content": "thinking " * 50}}]},
                {"choices": [{"delta": {}, "finish_reason": "length"}]},
            ):
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            return
        if FakeOpenAI.script:
            code, message = FakeOpenAI.script.pop(0)
            self.send_response(code)
            self.send_header("retry-after", "0")
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"message": message}}).encode())
            return
        self.send_response(200)
        if body.get("stream"):
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            for chunk in CHUNKS:
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
        else:
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "model": body["model"],
                "choices": [{"message": {"content": "<think>x</think>plain reply"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2},
            }).encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def fake_openai(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), FakeOpenAI)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    FakeOpenAI.requests = []
    FakeOpenAI.script = []
    monkeypatch.setenv("TF_TEST_KEY", "nebius-test-key")
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()


def test_openai_compatible_streaming_reasoning_and_retries(fake_openai, monkeypatch):
    from taskforge.llm.openai_compat import OpenAICompatibleClient

    monkeypatch.setattr("time.sleep", lambda s: None)
    # a rate limit, then a rejected max_tokens, then success
    FakeOpenAI.script = [(429, "slow down"), (400, "max_tokens must be <= 8192")]
    client = OpenAICompatibleClient("nebius", base_url=fake_openai, api_key_env="TF_TEST_KEY", max_retries=4)
    assert client.model == "deepseek-ai/DeepSeek-V4.1-Flash-1017-fast"
    response = client.complete(system="sys", prompt="hi", stage="test", max_tokens=32000)
    assert response.text == "Hello, world"  # reasoning and <think> blocks removed
    assert response.stop_reason == "stop"
    assert response.usage["input_tokens"] == 21 and response.usage["output_tokens"] == 9
    assert response.usage["reasoning_chars"] == len("let me think")
    assert len(FakeOpenAI.requests) == 3
    sent = FakeOpenAI.requests[-1]
    assert sent["path"] == "/v1/chat/completions"
    assert sent["headers"]["authorization"] == "Bearer nebius-test-key"
    assert sent["body"]["messages"] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]
    assert sent["body"]["stream"] is True
    assert FakeOpenAI.requests[0]["body"]["max_tokens"] == 65536  # room for the reasoning trace
    assert sent["body"]["max_tokens"] == 32768  # halved after the rejection


def test_openai_compatible_falls_back_to_plain_requests(fake_openai):
    from taskforge.llm.openai_compat import OpenAICompatibleClient

    FakeOpenAI.script = [(400, "stream_options is not supported")]
    client = OpenAICompatibleClient("openai", model="any-model", base_url=fake_openai, api_key_env="TF_TEST_KEY")
    response = client.complete(system="s", prompt="p", stage="test", max_tokens=100)
    assert response.text == "plain reply"
    assert "stream" not in FakeOpenAI.requests[-1]["body"]
    assert response.usage == {"input_tokens": 5, "output_tokens": 2}


def test_openai_compatible_requires_key(monkeypatch):
    from taskforge.llm.openai_compat import OpenAICompatibleClient
    from taskforge.util import TaskForgeError

    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    with pytest.raises(TaskForgeError, match="NEBIUS_API_KEY is not set"):
        OpenAICompatibleClient("nebius")


def test_reasoning_budget_escalates_when_the_answer_is_empty(fake_openai, monkeypatch):
    from taskforge.llm.openai_compat import OpenAICompatibleClient

    monkeypatch.setenv("TASKFORGE_MAX_OUTPUT_TOKENS", "16384")
    monkeypatch.setenv("TASKFORGE_REASONING_EFFORT", "low")
    FakeOpenAI.script = [("length", None), (400, "unknown field: reasoning_effort")]
    client = OpenAICompatibleClient("nebius", base_url=fake_openai, api_key_env="TF_TEST_KEY")
    response = client.complete(system="s", prompt="p", stage="ideate", max_tokens=24000)
    assert response.text == "Hello, world"
    budgets = [r["body"]["max_tokens"] for r in FakeOpenAI.requests]
    assert budgets == [16384, 32768, 32768]  # empty answer -> doubled; then effort dropped
    assert FakeOpenAI.requests[0]["body"]["reasoning_effort"] == "low"
    assert "reasoning_effort" not in FakeOpenAI.requests[-1]["body"]


def test_extract_json_array_items_salvages_cut_off_arrays():
    from taskforge.llm.base import extract_json_array_items

    text = 'Here:\n```json\n[{"id": "a", "n": [1, 2]}, {"id": "b"}, {"id": "c", "summ'
    assert extract_json_array_items(text) == [{"id": "a", "n": [1, 2]}, {"id": "b"}]
    assert extract_json_array_items("no array here") == []
