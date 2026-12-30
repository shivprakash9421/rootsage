"""Small client for any OpenAI-compatible chat API, such as Ollama or vLLM."""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 9
MAX_DELAY = 60
TIMEOUT = 240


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
        self.requests = 0  # sent so far, to compare with a free daily limit
        self.embed_model = os.getenv("EMBED_MODEL", "")
        self.on_wait: Callable[[str], None] = lambda message: None

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        body = {"model": self.model, "messages": messages, "tools": tools, "temperature": 0}
        reply = self._post("chat/completions", body, self.min_interval)
        try:
            return reply["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as error:
            raise LLMError("Model API sent an unexpected response.") from error

    def embed(self, text: str) -> list[float]:
        """Turn one text into a vector. Embedding limits are higher, so a short pause is enough."""
        reply = self._post("embeddings", {"model": self.embed_model, "input": text}, min(self.min_interval, 0.7))
        try:
            return [float(x) for x in reply["data"][0]["embedding"]]
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise LLMError("Embedding API sent an unexpected response.") from error

    def _post(self, path: str, body: dict, interval: float) -> dict:
        request = urllib.request.Request(
            f"{self.base_url}/{path}",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
        )
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._pace(interval)
            self.requests += 1
            try:
                with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                    return json.load(response)
            except urllib.error.HTTPError as error:
                detail = error.read().decode(errors="replace")
                if error.code == 429 and "PerDay" in detail:
                    raise LLMError(_daily_limit(body["model"], detail)) from error
                if error.code not in RETRY_STATUS or attempt == MAX_ATTEMPTS:
                    raise LLMError(f"Model API returned {error.code}: {_message(detail)}") from error
                delay = self._delay(error.headers.get("Retry-After") or _retry_hint(detail), attempt)
                self.on_wait(f"API is busy ({error.code}), trying again in {delay:.0f} s")
                time.sleep(delay)
            except TimeoutError as error:
                if attempt == MAX_ATTEMPTS:
                    raise LLMError(f"The model did not answer within {TIMEOUT} s.") from error
                self.on_wait(f"no answer after {TIMEOUT} s, trying again")
            except urllib.error.URLError as error:
                raise LLMError(f"Cannot reach the model at {self.base_url}: {error}") from error
            except ValueError as error:
                raise LLMError("Model API sent an unexpected response.") from error
        raise LLMError("No response from the model API.")

    def _pace(self, interval: float) -> None:
        wait = self._last_call + interval - time.monotonic()
        if self._last_call and wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    @staticmethod
    def _delay(retry_after: str | None, attempt: int) -> float:
        """Use the server's hint when it gives one, otherwise wait 5, 10, 20, 40, then 60 s."""
        if retry_after and retry_after.isdigit():
            return min(int(retry_after), MAX_DELAY)
        return min(5 * 2 ** (attempt - 1), MAX_DELAY)


def _message(detail: str) -> str:
    """The readable part of an error reply. Gemini wraps it in a list."""
    try:
        reply = json.loads(detail)
        reply = reply[0] if isinstance(reply, list) else reply
        return reply["error"]["message"][:700]
    except (ValueError, KeyError, IndexError, TypeError):
        return detail[:700]


def _retry_hint(detail: str) -> str | None:
    """Gemini puts the waiting time in the body: "retryDelay": "31s"."""
    found = re.search(r'"retryDelay":\s*"(\d+)', detail)
    return str(int(found[1]) + 1) if found else None


def _daily_limit(model: str, detail: str) -> str:
    found = re.search(r'"quotaValue":\s*"?(\d+)', detail) or re.search(r"limit: (\d+)", detail)
    size = f" ({found[1]} requests)" if found else ""
    return (f"Today's free limit for {model}{size} is used up. Waiting a few minutes will not help. "
            "It resets at midnight US Pacific time. Each model has its own limit, so --model can pick another one.")
