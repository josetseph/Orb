"""A money question goes to Firefly only when Firefly is running; otherwise it is answered from the notes."""

import asyncio
from types import SimpleNamespace

from app.api import chat


class _Workflow:
    async def chat(self, query, history, progress_callback):
        return {"answer": "from notes"}

    async def retrieve_for_query(self, query, history, progress_callback):
        return {"context": []}


def _ask(monkeypatch, firefly_state: dict) -> dict:
    async def status():
        return firefly_state

    async def finance(query, kb, **_kw):
        return {"answer": "from firefly"}

    monkeypatch.setattr(chat.firefly_service, "status", status)
    monkeypatch.setattr(chat.firefly_service, "answer_finance_question", finance)
    kb = SimpleNamespace(finance_enabled=True, get_chat_workflow=_Workflow)
    return asyncio.run(chat._answer_chat_query("How much did I spend on coffee last month?", kb, [], lambda *_: None))


def test_money_question_without_firefly_is_answered_from_notes(monkeypatch):
    assert _ask(monkeypatch, {"ready": False, "detail": "Firefly base URL is not configured"})["answer"] == "from notes"


def test_money_question_with_firefly_running_goes_to_finance(monkeypatch):
    assert _ask(monkeypatch, {"ready": True})["answer"] == "from firefly"
