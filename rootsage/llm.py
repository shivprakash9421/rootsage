"""Small client for any OpenAI-compatible chat API, such as Ollama or vLLM."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path


RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 5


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
        # Pause between calls to stay under a free tier's requests-per-minute limit.
        self.min_interval = float(os.getenv("LLM_MIN_SECONDS", "0"))
        self._last_call = 0.0

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        body = {"model": self.model, "messages": messages, "tools": tools, "temperature": 0}
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
        )
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._pace()
            try:
                with urllib.request.urlopen(request, timeout=600) as response:
                    return json.load(response)["choices"][0]["message"]
            except urllib.error.HTTPError as error:
                detail = error.read().decode(errors="replace")[:300]
                if error.code not in RETRY_STATUS or attempt == MAX_ATTEMPTS:
                    raise LLMError(f"Model API returned {error.code}: {detail}") from error
                time.sleep(self._delay(error.headers.get("Retry-After"), attempt))
            except (urllib.error.URLError, TimeoutError) as error:
                raise LLMError(f"Cannot reach the model at {self.base_url}: {error}") from error
            except (KeyError, IndexError, TypeError, ValueError) as error:
                raise LLMError("Model API sent an unexpected response.") from error
        raise LLMError("No response from the model API.")

    def _pace(self) -> None:
        wait = self._last_call + self.min_interval - time.monotonic()
        if self._last_call and wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    @staticmethod
    def _delay(retry_after: str | None, attempt: int) -> float:
        """Use the server's hint when it gives one, otherwise wait 5, 10, 20, 40 s."""
        if retry_after and retry_after.isdigit():
            return min(int(retry_after), 60)
        return 5 * 2 ** (attempt - 1)
