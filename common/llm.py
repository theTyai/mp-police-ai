"""Client for the local Ollama server (no internet involved): embeddings, chat and streaming chat.

Three things here keep answers fast and complete on a single laptop GPU:
  * "think": False asks reasoning models (Qwen 3.x) to answer directly. If a model still sends hidden
    reasoning, it is detected, a "/no_think" hint is added from then on, and the officer is told why.
  * A small queue (LLM_MAX_CONCURRENT, default 1): one GPU answers one question fastest, so other officers'
    questions wait their turn instead of all slowing down together.
  * Query embeddings are cached, so repeated or regenerated questions skip the embedding step.
"""
import functools
import json
import re
import threading
import time

import requests

from . import config, errors

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class OllamaError(RuntimeError):
    pass


_SLOTS = threading.BoundedSemaphore(config.LLM_MAX_CONCURRENT)
_STATE = {"thinking_seen": False}     # set once the model returns hidden reasoning despite think=false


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


@functools.lru_cache(maxsize=512)
def _embed_cached(text: str) -> tuple:
    return tuple(embed([text])[0])


def embed_one(text: str) -> list[float]:
    """Embedding of one search query (cached: the same question costs nothing the second time)."""
    return list(_embed_cached(text.strip()[:4000]))


def estimate_tokens(text: str) -> int:
    """Careful (slightly high) token estimate without the tokenizer: Qwen spends one token per digit and roughly
    one token per 1.5 Hindi characters, against one per ~3.8 English letters."""
    digits = sum(c.isdigit() for c in text)
    other = sum(not c.isascii() and not c.isdigit() for c in text)
    punct = sum(c.isascii() and not c.isalnum() and not c.isspace() for c in text)
    plain = len(text) - digits - other - punct
    return int(digits + other / 1.5 + punct / 1.5 + plain / 3.8) + 4


def prompt_budget(max_tokens: int | None = None) -> int:
    """Tokens available for the prompt once the answer has its share. Ollama silently cuts a longer prompt."""
    limit = config.LLM_MAX_TOKENS if max_tokens is None else max_tokens
    if _STATE["thinking_seen"]:
        limit += 512
    return max(800, config.LLM_NUM_CTX - limit - 128)


def _payload(messages: list[dict], stream: bool, temperature: float | None, max_tokens: int | None) -> dict:
    limit = config.LLM_MAX_TOKENS if max_tokens is None else max_tokens
    if _STATE["thinking_seen"] and messages:
        # the model ignores think=false: add Qwen's soft switch and leave room for any reasoning it still does
        messages = [{**messages[0], "content": messages[0]["content"] + "\n/no_think"}, *messages[1:]]
        limit += 512
    return {
        "model": config.LLM_MODEL,
        "messages": messages,
        "stream": stream,
        "think": False,
        "keep_alive": config.LLM_KEEP_ALIVE,
        "options": {
            "temperature": config.LLM_TEMPERATURE if temperature is None else temperature,
            "num_ctx": config.LLM_NUM_CTX,
            "num_predict": limit,
        },
    }


def _post(payload: dict, stream: bool) -> requests.Response:
    try:
        r = requests.post(f"{config.OLLAMA_URL}/api/chat", json=payload, stream=stream,
                          timeout=(10, config.LLM_TIMEOUT))
        if r.status_code == 400 and "think" in r.text.lower():
            payload.pop("think", None)  # model or Ollama version without a thinking switch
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


def _stats(data: dict, wall: float, thinking_chars: int = 0, content_chars: int = 0, waited: float = 0.0) -> dict:
    eval_count = data.get("eval_count") or 0
    eval_ns = data.get("eval_duration") or 0
    if thinking_chars:
        _STATE["thinking_seen"] = True
    return {
        "model": config.LLM_MODEL,
        "wall_seconds": round(wall, 2),
        "queue_seconds": round(waited, 2),
        "load_seconds": round((data.get("load_duration") or 0) / 1e9, 2),
        "prompt_tokens": data.get("prompt_eval_count"),
        "prompt_seconds": round((data.get("prompt_eval_duration") or 0) / 1e9, 2),
        "output_tokens": eval_count,
        "tokens_per_second": round(eval_count / (eval_ns / 1e9), 1) if eval_ns else None,
        "done_reason": data.get("done_reason"),
        "thinking_chars": thinking_chars,
        "answer_chars": content_chars,
    }


def output_warnings(stats: dict | None) -> list[str]:
    """Plain-language warnings about how the model finished (shown under the answer)."""
    if not stats:
        return []
    out = []
    if stats.get("done_reason") == "length":
        out.append(f"The answer reached the length limit ({config.LLM_MAX_TOKENS} tokens) and may be cut short. "
                   "Ask a narrower question, or raise LLM_MAX_TOKENS in .env.")
    if (stats.get("prompt_tokens") or 0) >= config.LLM_NUM_CTX - 16:
        out.append("The question and its sources filled the model's memory, so some sources may have been cut. "
                   "Ask a narrower question, or raise LLM_NUM_CTX in .env.")
    if stats.get("thinking_chars"):
        out.append("The model spent time on hidden reasoning, which slows answers. Update Ollama to the latest "
                   "version so the 'think: false' switch is respected; until then a /no_think hint is used.")
    return out


def _log(stats: dict) -> None:
    print(f"[llm] {stats['model']}: {stats['prompt_tokens']} prompt tokens, {stats['output_tokens']} output "
          f"tokens, {stats['tokens_per_second']} tok/s, {stats['wall_seconds']} s total "
          f"(load {stats['load_seconds']} s, queue {stats['queue_seconds']} s, end: {stats['done_reason']}, "
          f"hidden reasoning chars: {stats['thinking_chars']})", flush=True)


def _acquire() -> float:
    """Wait for a free model slot; returns the seconds spent waiting."""
    t = time.perf_counter()
    if not _SLOTS.acquire(timeout=config.LLM_TIMEOUT):
        raise OllamaError("the model is busy answering other questions; please try again in a minute")
    return time.perf_counter() - t


def chat_messages(messages: list[dict], temperature: float | None = None, max_tokens: int | None = None) -> dict:
    """Non-streaming chat. Returns {'text': ..., 'stats': {...}}."""
    waited = _acquire()
    try:
        t0 = time.perf_counter()
        r = _post(_payload(messages, False, temperature, max_tokens), stream=False)
        data = r.json()
    finally:
        _SLOTS.release()
    raw = data.get("message", {}).get("content", "") or ""
    text = _THINK_RE.sub("", raw).strip()
    thinking = len(data.get("message", {}).get("thinking") or "") + (len(raw) - len(_THINK_RE.sub("", raw)))
    stats = _stats(data, time.perf_counter() - t0, thinking, len(text), waited)
    _log(stats)
    return {"text": text, "stats": stats}


def chat(system: str, user: str, temperature: float | None = None, max_tokens: int | None = None) -> dict:
    return chat_messages([{"role": "system", "content": system}, {"role": "user", "content": user}],
                         temperature, max_tokens)


def chat_stream(messages: list[dict], temperature: float | None = None, max_tokens: int | None = None):
    """Streaming chat. Yields ('queued', None) if another question is being answered, then ('token', text)
    pieces, then ('stats', {...}) once at the end. Hidden reasoning (a 'thinking' field or <think> tags) is
    never shown, only measured."""
    waited = 0.0
    if not _SLOTS.acquire(blocking=False):
        yield "queued", None
        waited = _acquire()
    try:
        t0 = time.perf_counter()
        r = _post(_payload(messages, True, temperature, max_tokens), stream=True)
        acc, sent, thinking = "", 0, 0
        try:
            for line in r.iter_lines():
                if not line:
                    continue
                data = json.loads(line)
                if data.get("error"):
                    raise OllamaError(str(data["error"])[:300])
                msg = data.get("message", {})
                thinking += len(msg.get("thinking") or "")
                acc += msg.get("content", "") or ""
                visible = _THINK_RE.sub("", acc)
                if "<think>" in visible.lower():  # an unfinished thinking block: hold it back
                    visible = visible[:visible.lower().index("<think>")]
                visible = visible.lstrip()
                if len(visible) > sent:
                    yield "token", visible[sent:]
                    sent = len(visible)
                if data.get("done"):
                    hidden = thinking + (len(acc) - len(_THINK_RE.sub("", acc)))
                    stats = _stats(data, time.perf_counter() - t0, hidden, sent, waited)
                    _log(stats)
                    yield "stats", stats
                    return
        except requests.exceptions.ReadTimeout:
            raise OllamaError(f"the model stopped responding for {config.LLM_TIMEOUT} s")
        finally:
            r.close()
    finally:
        _SLOTS.release()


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
    """Load the LLM into memory so the first real question is not slowed down by model loading, and check that
    the model really answers without hidden reasoning."""
    try:
        t = time.perf_counter()
        embed_one("warm-up")                       # the search model first, then the chat model
        out = chat("Reply with OK.", "OK?", max_tokens=40)
        print(f"[startup] LLM {config.LLM_MODEL} loaded and ready ({time.perf_counter() - t:.1f} s)", flush=True)
        if out["stats"].get("thinking_chars"):
            print("[startup] WARNING: the model still produces hidden reasoning although think=false was sent. "
                  "Answers will be slower. Update Ollama (https://ollama.com/download); a /no_think hint is used "
                  "meanwhile.", flush=True)
        _warn_if_models_swap()
    except Exception as exc:
        errors.report("startup", exc, f"loading {config.LLM_MODEL}")


def _warn_if_models_swap() -> None:
    """Both models must stay in GPU memory together. If Ollama keeps only one (OLLAMA_MAX_LOADED_MODELS=1),
    every question reloads both and costs ~20 s more."""
    loaded = [m.get("name", "") for m in requests.get(f"{config.OLLAMA_URL}/api/ps", timeout=5).json().get("models", [])]
    if not any(n.split(":")[0] == config.EMBED_MODEL.split(":")[0] for n in loaded):
        print(f"[startup] WARNING: Ollama unloaded {config.EMBED_MODEL} when it loaded {config.LLM_MODEL}, so every "
              "question will reload both (~20 s slower). FIX: set the Windows variable OLLAMA_MAX_LOADED_MODELS=2 "
              "and restart Ollama.", flush=True)


def status() -> dict:
    return {"thinking_seen": _STATE["thinking_seen"], "max_concurrent": config.LLM_MAX_CONCURRENT}
