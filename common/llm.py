"""Client for the local Ollama server (no internet involved): embeddings, chat and streaming chat."""
import json
import re
import time

import requests

from . import config

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class OllamaError(RuntimeError):
    pass


def embed(texts: list[str], batch_size: int = 16) -> list[list[float]]:
    """Embed texts with the local embedding model (bge-m3 -> 1024 dims)."""
    vectors: list[list[float]] = []
    for i in range(0, len(texts), batch_size):
        batch = texts[i:i + batch_size]
        r = requests.post(f"{config.OLLAMA_URL}/api/embed",
                          json={"model": config.EMBED_MODEL, "input": batch, "keep_alive": config.LLM_KEEP_ALIVE},
                          timeout=600)
        if r.status_code != 200:
            raise OllamaError(f"embed failed ({r.status_code}): {r.text[:300]}")
        vectors.extend(r.json()["embeddings"])
    for v in vectors:
        if len(v) != config.EMBED_DIM:
            raise OllamaError(f"embedding has {len(v)} dims, expected {config.EMBED_DIM}")
    return vectors


def embed_one(text: str) -> list[float]:
    return embed([text])[0]


def _payload(messages: list[dict], stream: bool, temperature: float | None, max_tokens: int | None) -> dict:
    return {
        "model": config.LLM_MODEL,
        "messages": messages,
        "stream": stream,
        "think": False,
        "keep_alive": config.LLM_KEEP_ALIVE,
        "options": {
            "temperature": config.LLM_TEMPERATURE if temperature is None else temperature,
            "num_ctx": config.LLM_NUM_CTX,
            "num_predict": config.LLM_MAX_TOKENS if max_tokens is None else max_tokens,
        },
    }


def _post(payload: dict, stream: bool) -> requests.Response:
    try:
        r = requests.post(f"{config.OLLAMA_URL}/api/chat", json=payload, stream=stream,
                          timeout=(10, config.LLM_TIMEOUT))
        if r.status_code == 400 and "think" in r.text.lower():
            payload.pop("think", None)  # model without a thinking switch
            r = requests.post(f"{config.OLLAMA_URL}/api/chat", json=payload, stream=stream,
                              timeout=(10, config.LLM_TIMEOUT))
    except requests.Timeout:
        raise OllamaError(f"the model did not respond within {config.LLM_TIMEOUT} s. Run 'ollama ps' to check "
                          f"whether {config.LLM_MODEL} is on the GPU, or lower LLM_NUM_CTX / LLM_MAX_TOKENS in .env")
    except requests.ConnectionError:
        raise OllamaError(f"Ollama is not reachable at {config.OLLAMA_URL}. Start the Ollama app.")
    if r.status_code != 200:
        raise OllamaError(f"chat failed ({r.status_code}): {r.text[:300]}")
    return r


def _stats(data: dict, wall: float) -> dict:
    eval_count = data.get("eval_count") or 0
    eval_ns = data.get("eval_duration") or 0
    return {
        "model": config.LLM_MODEL,
        "wall_seconds": round(wall, 2),
        "load_seconds": round((data.get("load_duration") or 0) / 1e9, 2),
        "prompt_tokens": data.get("prompt_eval_count"),
        "prompt_seconds": round((data.get("prompt_eval_duration") or 0) / 1e9, 2),
        "output_tokens": eval_count,
        "tokens_per_second": round(eval_count / (eval_ns / 1e9), 1) if eval_ns else None,
    }


def _log(stats: dict) -> None:
    print(f"[llm] {stats['model']}: {stats['prompt_tokens']} prompt tokens, {stats['output_tokens']} output "
          f"tokens, {stats['tokens_per_second']} tok/s, {stats['wall_seconds']} s total "
          f"(load {stats['load_seconds']} s)", flush=True)


def chat_messages(messages: list[dict], temperature: float | None = None, max_tokens: int | None = None) -> dict:
    """Non-streaming chat. Returns {'text': ..., 'stats': {...}}."""
    t0 = time.perf_counter()
    r = _post(_payload(messages, False, temperature, max_tokens), stream=False)
    data = r.json()
    text = _THINK_RE.sub("", data.get("message", {}).get("content", "")).strip()
    stats = _stats(data, time.perf_counter() - t0)
    _log(stats)
    return {"text": text, "stats": stats}


def chat(system: str, user: str, temperature: float | None = None, max_tokens: int | None = None) -> dict:
    return chat_messages([{"role": "system", "content": system}, {"role": "user", "content": user}],
                         temperature, max_tokens)


def chat_stream(messages: list[dict], temperature: float | None = None, max_tokens: int | None = None):
    """Streaming chat. Yields ('token', text) pieces, then ('stats', {...}) once at the end.
    Any <think>...</think> section is hidden from the output."""
    t0 = time.perf_counter()
    r = _post(_payload(messages, True, temperature, max_tokens), stream=True)
    acc, sent = "", 0
    try:
        for line in r.iter_lines():
            if not line:
                continue
            data = json.loads(line)
            if data.get("error"):
                raise OllamaError(str(data["error"])[:300])
            acc += data.get("message", {}).get("content", "") or ""
            visible = _THINK_RE.sub("", acc)
            if "<think>" in visible.lower():  # an unfinished thinking block: hold it back
                visible = visible[:visible.lower().index("<think>")]
            visible = visible.lstrip()
            if len(visible) > sent:
                yield "token", visible[sent:]
                sent = len(visible)
            if data.get("done"):
                stats = _stats(data, time.perf_counter() - t0)
                _log(stats)
                yield "stats", stats
                return
    except requests.exceptions.ReadTimeout:
        raise OllamaError(f"the model stopped responding for {config.LLM_TIMEOUT} s")
    finally:
        r.close()


def health() -> dict:
    try:
        r = requests.get(f"{config.OLLAMA_URL}/api/tags", timeout=5)
        names = [m["name"] for m in r.json().get("models", [])]
        return {
            "ok": True,
            "models": names,
            "llm_present": any(n == config.LLM_MODEL or n.startswith(config.LLM_MODEL + ":") for n in names),
            "embed_present": any(n.split(":")[0] == config.EMBED_MODEL.split(":")[0] for n in names),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def warm_up() -> None:
    """Load the LLM into memory so the first real question is not slowed down by model loading."""
    try:
        t = time.perf_counter()
        chat("Reply with OK.", "OK?", max_tokens=5)
        print(f"[startup] LLM {config.LLM_MODEL} loaded and ready ({time.perf_counter() - t:.1f} s)", flush=True)
    except Exception as exc:
        print(f"[startup] LLM warm-up failed: {exc}", flush=True)
