"""OpenAI-compatible LLM repair client with 429 backoff retries & multi-provider support (100% Python stdlib)."""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Tuple


DEFAULT_IN_PER_1M = 0.15
DEFAULT_OUT_PER_1M = 0.60


def _strip_fences(text: str) -> str:
    m = re.search(r"```(?:java)?\s*\n(.*?)```", text, re.DOTALL)
    return m.group(1).strip() if m else text.strip()


def _resolve_api_config() -> Tuple[str, str]:
    if os.environ.get("EGFS_API_KEY") and os.environ.get("EGFS_API_BASE"):
        return os.environ["EGFS_API_KEY"], os.environ["EGFS_API_BASE"]
    if os.environ.get("DEEPSEEK_API_KEY"):
        return os.environ["DEEPSEEK_API_KEY"], os.environ.get("EGFS_API_BASE", "https://api.deepseek.com/v1")
    if os.environ.get("GROQ_API_KEY"):
        return os.environ["GROQ_API_KEY"], os.environ.get("EGFS_API_BASE", "https://api.groq.com/openai/v1")
    if os.environ.get("GEMINI_API_KEY"):
        return os.environ["GEMINI_API_KEY"], os.environ.get("EGFS_API_BASE", "https://generativelanguage.googleapis.com/v1beta/openai")
    if os.environ.get("OPENAI_API_KEY"):
        return os.environ["OPENAI_API_KEY"], os.environ.get("EGFS_API_BASE", "https://api.openai.com/v1")
    raise RuntimeError(
        "Missing API key. Set OPENAI_API_KEY, DEEPSEEK_API_KEY, GEMINI_API_KEY, or GROQ_API_KEY."
    )


def call_llm_repair(code: str, evidence: str, model: str, temperature: float = 0.0) -> Tuple[str, int, int, float, float]:
    api_key, base_url = _resolve_api_config()
    in_price = float(os.environ.get("EGFS_IN_PRICE", DEFAULT_IN_PER_1M))
    out_price = float(os.environ.get("EGFS_OUT_PRICE", DEFAULT_OUT_PER_1M))

    system_msg = (
        "You are a precise Java UI integration test repair engine (JUnit 5 + Selenide/Selenium). "
        "Return ONLY the complete repaired Java file inside a single ```java code block. "
        "Strict rules: preserve all @Test methods, preserve all business assertions and interactive workflow steps "
        "(.click(), .setValue(), etc.); NEVER delete assertions or replace actions with passive visibility checks."
    )
    user_msg = (
        f"Repair the failing Java test using ONLY the failure evidence below.\n\n"
        f"=== FAILURE EVIDENCE ===\n{evidence}\n\n"
        f"=== CURRENT JAVA TEST ===\n```java\n{code}\n```"
    )

    payload = json.dumps({
        "model": model,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": user_msg},
        ],
    }).encode("utf-8")

    backoff_waits = [5, 15, 30, 60, 90]
    last_err = None

    for attempt_idx in range(len(backoff_waits) + 1):
        req = urllib.request.Request(
            f"{base_url.rstrip('/')}/chat/completions",
            data=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "ESA-Repair/1.0",
            },
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=90.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            elapsed = round(time.perf_counter() - t0, 3)
            content = data["choices"][0]["message"]["content"]
            usage = data.get("usage", {})
            p_tok = int(usage.get("prompt_tokens", 0))
            c_tok = int(usage.get("completion_tokens", 0))
            cost = round((p_tok * in_price + c_tok * out_price) / 1_000_000.0, 6)
            return _strip_fences(content), p_tok, c_tok, cost, elapsed
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            last_err = f"HTTP {exc.code} {exc.reason}: {err_body[:400]}"
            if "insufficient_quota" in err_body.lower() or "billing" in err_body.lower():
                raise RuntimeError(
                    f"API quota/billing error (cannot retry): {last_err}\n"
                    "Fix: Add billing credits to your OpenAI account OR switch to DeepSeek/Gemini/Groq key."
                ) from exc
            if exc.code in (429, 500, 502, 503, 504) and attempt_idx < len(backoff_waits):
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                wait_s = int(float(retry_after)) if retry_after and retry_after.replace(".", "", 1).isdigit() else backoff_waits[attempt_idx]
                print(f"  [API {exc.code}] Rate-limited/busy ({err_body[:120]}). Waiting {wait_s}s before retry...", flush=True)
                time.sleep(wait_s)
                continue
            raise RuntimeError(f"LLM API failed: {last_err}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = f"Network/Timeout error: {exc}"
            if attempt_idx < len(backoff_waits):
                wait_s = backoff_waits[attempt_idx]
                print(f"  [Network Error] {exc}. Waiting {wait_s}s before retry...", flush=True)
                time.sleep(wait_s)
                continue
            raise RuntimeError(f"LLM API failed after network retries: {last_err}") from exc

    raise RuntimeError(f"LLM API failed after retries: {last_err}")
