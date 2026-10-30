"""Claude replies: text blocks after a thinking block, no temperature, effort passed through."""

from types import SimpleNamespace as NS

from app.core.config import settings
from app.services import llm


class _Stream:
    def __init__(self, response):
        self.response = response

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.response


class _Client:
    def __init__(self, content, stop="end_turn"):
        self.kwargs = None
        self.response = NS(content=content, stop_reason=stop, usage=NS(input_tokens=1, output_tokens=2))
        self.messages = self

    def stream(self, **kwargs):
        self.kwargs = kwargs
        return _Stream(self.response)


def test_reply_is_the_text_after_thinking(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_EFFORT", "high")
    client = _Client([NS(type="thinking", thinking=""), NS(type="text", text=' {"a": 1} ')])
    text, stop = llm._anthropic_message(client, model="claude-opus-5-5", messages=[])
    assert (text, stop) == ('{"a": 1}', "end_turn")
    assert "temperature" not in client.kwargs
    assert client.kwargs["extra_body"] == {"output_config": {"effort": "high"}}


def test_refusal_is_an_empty_reply(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_EFFORT", None)
    text, stop = llm._anthropic_message(_Client([], stop="refusal"), model="claude-opus-5-5", messages=[])
    assert (text, stop) == ("", "refusal")
