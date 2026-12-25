"""Small client for any OpenAI-compatible chat API, such as Ollama or vLLM."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path


class LLMError(RuntimeError):
    pass


def load_env(path: Path = Path(".env")) -> None:
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip())


class ChatClient:
    def __init__(self, base_url: str | None = None, model: str | None = None, api_key: str | None = None):
        load_env()
        self.base_url = (base_url or os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")).rstrip("/")
        self.model = model or os.getenv("LLM_MODEL", "qwen3:8b")
        self.api_key = api_key or os.getenv("LLM_API_KEY", "ollama")

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        body = {"model": self.model, "messages": messages, "tools": tools, "temperature": 0}
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=600) as response:
                return json.load(response)["choices"][0]["message"]
        except urllib.error.HTTPError as error:
            raise LLMError(f"Model API returned {error.code}: {error.read().decode()[:300]}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise LLMError(f"Cannot reach the model at {self.base_url}: {error}") from error
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise LLMError("Model API sent an unexpected response.") from error
