"""Groq speech-to-text + macOS speech provider."""

from __future__ import annotations

import httpx
import pytest

from marshall.app.voice_provider import GroqMacVoiceProvider


@pytest.fixture
def groq_env(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.groq.com/openai/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/say")


def test_only_available_when_pointed_at_groq(groq_env, monkeypatch):
    assert GroqMacVoiceProvider().available
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    assert not GroqMacVoiceProvider().available
    monkeypatch.delenv("OPENAI_BASE_URL")
    assert not GroqMacVoiceProvider().available


async def test_transcribes_through_groq(groq_env):
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/openai/v1/audio/transcriptions"
        assert b'filename="voice.webm"' in request.content
        return httpx.Response(200, json={"text": " what is my balance "})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = GroqMacVoiceProvider(client=client)
        assert await provider.transcribe(b"clip", "audio/webm") == "what is my balance"


def test_voice_page_is_served(client):
    assert "api/voice/sessions" in client.get("/voice").text
