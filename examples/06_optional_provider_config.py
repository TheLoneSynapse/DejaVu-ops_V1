"""Example 6: Inspecting the selected AI provider without making network calls."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from app.services.ai_provider import build_default_provider

# Without GEMINI_API_KEY / OLLAMA_BASE_URL / LOBSTER_TRAP_BASE_URL,
# this selects OfflineDeterministicProvider automatically.
provider = build_default_provider()
print("Selected provider:", provider.name)
