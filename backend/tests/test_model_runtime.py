"""Provider latency must not block the application's event loop."""
import asyncio
import threading
from types import SimpleNamespace

from app.services.ai_provider import GeminiGenAIProvider
from app.services.embedding_service import EmbeddingService


def test_embedding_request_yields_while_provider_is_pending(monkeypatch):
    release = threading.Event()

    def slow_embed_content(**kwargs):
        release.wait(timeout=1)
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.5] * 768)])

    provider = GeminiGenAIProvider(
        api_key="synthetic-test-key",
        model="gemini-3.5-flash-lite",
        embedding_model="gemini-embedding-001",
    )
    fake_client = SimpleNamespace(models=SimpleNamespace(embed_content=slow_embed_content))
    monkeypatch.setattr(provider, "_get_client", lambda: fake_client)

    # Inject a lightweight fake google.genai.types module so the test runs offline
    import sys, types
    fake_google = types.ModuleType("google")
    fake_genai = types.ModuleType("google.genai")
    fake_types = types.ModuleType("google.genai.types")
    fake_types.EmbedContentConfig = lambda **kw: kw
    fake_genai.types = fake_types
    fake_google.genai = fake_genai
    monkeypatch.setitem(sys.modules, "google", fake_google)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)
    monkeypatch.setitem(sys.modules, "google.genai.types", fake_types)

    async def scenario():
        task = asyncio.create_task(EmbeddingService(provider=provider).get_embedding("Synthetic pool outage"))
        try:
            await asyncio.sleep(0)
            assert not task.done(), "A synchronous provider request blocked the event loop"
        finally:
            release.set()
        assert len(await task) == 768

    asyncio.run(scenario())
