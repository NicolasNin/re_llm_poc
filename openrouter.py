import time
import requests
import json
from prompts import SYSTEM_PROMPT
from config import ConfigLoader
from typing import Any, Dict, Optional
config = ConfigLoader()

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_API_KEY = config.get("OPENROUTER_API_KEY")
OPENROUTER_MODEL = config.get( "OPENROUTER_MODEL")

def openrouter_credits():
    response = requests.get(

    url="https://openrouter.ai/api/v1/key",

    headers={

    "Authorization": f"Bearer {OPENROUTER_API_KEY}"

    }

    )
    print(json.dumps(response.json(), indent=2))


class LLMClient:
    def __init__(
        self,
        cache= None,
        min_delay_s: float = 6.0,       # free-tier friendly
        max_retries: int = 3,
        backoff_base_s: float = 2.0,    # 2,4,8...
    ):
        self.api_key = OPENROUTER_API_KEY
        self.model = OPENROUTER_MODEL
        self.system_prompt = SYSTEM_PROMPT
        self.base_url = "https://openrouter.ai/api/v1/chat/completions"

        self.min_delay_s = min_delay_s
        self.max_retries = max_retries
        self.backoff_base_s = backoff_base_s

        self._last_call_ts: float = 0.0
        self.cache = cache
        # crude usage accounting
        self.total_usage: Dict[str, int] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "calls": 0,
        }
        self.usage_log: list[Dict[str, Any]] = []  # optional: per-call logs

    # -------- internals -------- #

    def _respect_rate_limit(self) -> None:
        """Enforce min_delay_s between requests."""
        now = time.monotonic()
        delta = now - self._last_call_ts
        if delta < self.min_delay_s:
            time.sleep(self.min_delay_s - delta)

    def _update_usage(self, usage: Optional[Dict[str, Any]]) -> None:
        if not usage:
            return
        pt = usage.get("prompt_tokens", 0)
        ct = usage.get("completion_tokens", 0)
        tt = usage.get("total_tokens", pt + ct)

        self.total_usage["prompt_tokens"] += pt
        self.total_usage["completion_tokens"] += ct
        self.total_usage["total_tokens"] += tt
        self.total_usage["calls"] += 1

        self.usage_log.append(usage)

    def _request_once(self, user_prompt: str, temperature: float = 0.0) -> Dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            # nice to have, but optional:
            "X-Title": "llm-assisted-re-poc",
        }

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
        }

        resp = requests.post(self.base_url, headers=headers, data=json.dumps(payload))
        if resp.status_code >= 400:
            # Try to read error payload for debugging
            try:
                err_json = resp.json()
            except Exception:
                err_json = {"raw": resp.text}

            raise requests.HTTPError(
                f"OpenRouter HTTP {resp.status_code}: {err_json}",
                response=resp,
            )

        data = resp.json()
        self._last_call_ts = time.monotonic()
        self._update_usage(data.get("usage"))
        return data

    # -------- public API -------- #

    def query_openrouter(
        self,
        user_prompt: str,
        temperature: float = 0.0,
        ensure_json: bool = True,
    ) -> Any:
        """
        Query the LLM, with retries & simple rate limiting.
        Returns parsed JSON (from message content) if ensure_json=True.
        Otherwise returns the raw string content.
        """
        cached = self.cache.get(self.model,user_prompt)
        if cached is not None:
            return cached
        attempt = 0
        last_error: Optional[Exception] = None

        while attempt <= self.max_retries:
            if attempt > 0:
                # exponential backoff: 2, 4, 8...
                delay = self.backoff_base_s * (2 ** (attempt - 1))
                time.sleep(delay)

            self._respect_rate_limit()

            try:
                data = self._request_once(user_prompt, temperature=temperature)
                content = data["choices"][0]["message"]["content"]

                if not ensure_json:
                    return content

                try:

                    data= json.loads(content)
                    self.cache.set(self.model,user_prompt,data)
                    return data
                except json.JSONDecodeError as e:
                    # JSON issues are usually prompt problems, not HTTP flakiness,
                    # so we don't auto-retry them by default.
                    print("LLM did not return valid JSON. Raw content:")
                    print(content)
                    raise e

            except requests.HTTPError as e:
                last_error = e
                status = e.response.status_code if e.response is not None else None

                # retry on 429 and 5xx, up to max_retries
                if status in (429,) or (status is not None and 500 <= status < 600):
                    print(f"[llm_client] HTTP {status}, retrying attempt {attempt+1}/{self.max_retries}...")
                    attempt += 1
                    continue
                # non-retriable HTTP error
                raise

            except requests.RequestException as e:
                # network-level error (connection, timeout, etc.)
                last_error = e
                print(f"[llm_client] Network error, retrying attempt {attempt+1}/{self.max_retries}...")
                attempt += 1
                continue

        # if we exit loop without returning, all retries failed
        if last_error:
            raise last_error
        raise RuntimeError("LLMClient failed without specific error (should not happen).")