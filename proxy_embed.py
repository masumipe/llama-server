"""
Ollama-compatible HTTP proxy for llama-server.

Exposes a subset of the Ollama HTTP API (default port 11434) on top of an
existing llama-server (https://github.com/ggerganov/llama.cpp) so any
Ollama client (e.g. utils/ollama_service.py, Open WebUI, etc.) keeps working
when the underlying runtime is llama-server instead of Ollama.

The proxy talks to llama-server through its OpenAI-compatible endpoints
(/v1/chat/completions, /v1/models). That path is preferred over the
native /completion endpoint because it lets llama-server apply the model's
own chat template (Jinja) instead of relying on the client to format the
prompt correctly.

Implemented endpoints (all Ollama-shaped):
    GET  /                proxy + upstream health
    GET  /api/version
    GET  /api/tags
    POST /api/show
    POST /api/chat        (stream + non-stream)
    POST /api/generate    (stream + non-stream)
    POST /api/embed       (embeddings; Option A)

Run:
    pip install fastapi uvicorn httpx
    LLAMA_SERVER_URL=http://localhost:8080 uvicorn proxy:app --port 11434
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, List, Optional

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

LLAMA_SERVER_URL = os.environ.get("LLAMA_SERVER_URL", "http://localhost:8080").rstrip("/")
PROXY_VERSION = "0.2.0"
PROXY_STARTED_AT = time.time()
HTTP_TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=60.0, pool=10.0)

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("ollama-llama-proxy")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http = httpx.AsyncClient(timeout=HTTP_TIMEOUT)
    log.info("Proxy %s started; upstream llama-server = %s", PROXY_VERSION, LLAMA_SERVER_URL)
    try:
        yield
    finally:
        await app.state.http.aclose()


app = FastAPI(
    title="Ollama <-> llama-server proxy",
    version=PROXY_VERSION,
    lifespan=lifespan,
)


def _client() -> httpx.AsyncClient:
    return app.state.http


def _iso_utc_now() -> str:
    # time.strftime() on Windows CRT does not support %f (microseconds),
    # so we use datetime's strftime, which is cross-platform and gives the
    # same Ollama-style "YYYY-MM-DDTHH:MM:SS.ffffffZ" timestamp.
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _nanoseconds(seconds: float) -> int:
    return int(seconds * 1_000_000_000)


_SUPPORTED_OPTIONS = (
    "temperature",
    "top_p",
    "top_k",
    "min_p",
    "seed",
    "frequency_penalty",
    "presence_penalty",
    "repeat_penalty",
    "stop",
)


def _ollama_options_to_openai(options: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        k: options[k] for k in _SUPPORTED_OPTIONS if k in options and options[k] is not None
    }
    if "num_predict" in options and options["num_predict"] is not None:
        out["max_tokens"] = int(options["num_predict"])
    return out


def _parse_sse_line(line: str) -> Optional[Dict[str, Any]]:
    """
    llama-server's OpenAI-compatible endpoint streams Server-Sent Events
    shaped as ``data: {json}\\n\\n`` and ends with the literal ``[DONE]``.
    ``aiter_lines()`` guarantees complete lines, so a single line is
    always enough to parse.
    """
    line = line.strip()
    if not line or not line.startswith("data:"):
        return None
    payload = line[5:].strip()
    if not payload or payload == "[DONE]":
        return None
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        log.debug("Skipping non-JSON SSE line: %r", line)
        return None


# --------------------------------------------------------------------------- #
# Model catalogue
# --------------------------------------------------------------------------- #
#
# llama-server's /v1/models only lists models that are *currently loaded*.
# Ollama's /api/tags, in contrast, lists every model on disk, and clients
# (notably the VS Code Ollama Agent extension) populate their model
# pickers from it.  To make the proxy behave like a real Ollama server we
# maintain a static catalogue of "advertised" model names configured via
# the LLAMA_ADVERTISE_MODELS env var, and optionally enrich each entry
# with metadata through LLAMA_MODEL_DETAILS (inline JSON) or
# LLAMA_MODEL_DETAILS_FILE (path to a JSON file).  When no catalogue is
# configured we fall back to whatever llama-server happens to have loaded.
#
# Example configuration:
#
#   export LLAMA_ADVERTISE_MODELS="vaultbox/qwen3.5-uncensored:4b,llama3:8b"
#   export LLAMA_MODEL_DETAILS='{
#     "vaultbox/qwen3.5-uncensored:4b": {
#       "family": "qwen2", "parameter_size": "4B", "quantization_level": "Q4_K_M"
#     },
#     "llama3:8b": {
#       "family": "llama", "parameter_size": "8B", "quantization_level": "Q4_0"
#     }
#   }'


def _load_model_details() -> Dict[str, Dict[str, Any]]:
    """Load optional per-model metadata overrides from env/file."""
    inline = os.environ.get("LLAMA_MODEL_DETAILS", "").strip()
    path = os.environ.get("LLAMA_MODEL_DETAILS_FILE", "").strip()
    if path and os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("LLAMA_MODEL_DETAILS_FILE load failed (%s): %s", path, exc)
    if inline:
        try:
            return json.loads(inline)
        except json.JSONDecodeError as exc:
            log.warning("LLAMA_MODEL_DETAILS parse failed: %s", exc)
    return {}


def _advertise_list() -> List[str]:
    raw = os.environ.get("LLAMA_ADVERTISE_MODELS", "").strip()
    if not raw:
        return []
    return [m.strip() for m in raw.split(",") if m.strip()]


def _model_details_for(name: str, overrides: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Build an Ollama-shaped `details` block for a model name."""
    # Derive a reasonable family from the name "ns/arch:tag" -> "arch".
    base_family = name.split("/")[-1].split(":")[0] if name else ""
    o = overrides.get(name, {}) if overrides else {}
    family = o.get("family") or base_family
    return {
        "format": "gguf",
        "family": family,
        "families": o.get("families") or ([family] if family else []),
        "parameter_size": o.get("parameter_size", "unknown"),
        "quantization_level": o.get("quantization_level", "unknown"),
        "parent_model": o.get("parent_model", ""),
    }


def _tag_entry(name: str, overrides: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "name": name,
        "model": name,
        "modified_at": _iso_utc_now(),
        "size": int(overrides.get(name, {}).get("size", 0)),
        "digest": overrides.get(name, {}).get("digest", f"sha256:{name}"),
        "details": _model_details_for(name, overrides),
    }


async def _upstream_loaded_models() -> List[str]:
    """Best-effort list of model IDs currently loaded in llama-server."""
    try:
        resp = await _client().get(f"{LLAMA_SERVER_URL}/v1/models")
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        log.warning("upstream /v1/models failed: %s", exc)
        return []
    return [m.get("id", "") for m in resp.json().get("data", []) if m.get("id")]


# --------------------------------------------------------------------------- #
# Meta endpoints
# --------------------------------------------------------------------------- #


@app.get("/")
async def root() -> Dict[str, Any]:
    return {
        "proxy": "ollama-to-llama-server",
        "version": PROXY_VERSION,
        "upstream": LLAMA_SERVER_URL,
        "uptime_seconds": round(time.time() - PROXY_STARTED_AT, 3),
    }


@app.get("/api/version")
async def version() -> Dict[str, str]:
    return {"version": "0.30.6"}


@app.get("/api/tags")
async def list_tags():
    log.info("GET /api/tags")
    overrides = _load_model_details()
    advertised = _advertise_list()
    if advertised:
        return {"models": [_tag_entry(n, overrides) for n in advertised]}

    # Fall back to whatever llama-server currently has loaded.
    loaded = await _upstream_loaded_models()
    return {"models": [_tag_entry(n, overrides) for n in loaded]}


@app.get("/api/ps")
async def running_models():
    """Ollama's 'running models' endpoint.  llama-server has no direct
    equivalent, so we surface whatever it currently has loaded."""
    loaded = await _upstream_loaded_models()
    return {
        "models": [
            {
                "name": n,
                "model": n,
                "size": 0,
                "digest": f"sha256:{n}",
                "expires_at": _iso_utc_now(),
                "size_vram": 0,
            }
            for n in loaded
        ]
    }


@app.post("/api/show")
async def show_model(request: Request):
    body = await request.json()
    name = body.get("name") or body.get("model") or ""
    log.info("POST /api/show name=%s", name)
    overrides = _load_model_details()
    advertised = set(_advertise_list())
    if not advertised:
        advertised = set(await _upstream_loaded_models())

    if name and advertised and name not in advertised:
        return JSONResponse(
            status_code=404, content={"error": f"model '{name}' not found"}
        )

    family = _model_details_for(name, overrides)["family"]
    return {
        "modelfile": f"# Modelfile synthesised by ollama-llama-proxy\nFROM {name}\n",
        "parameters": 'stop "<|im_start|>"\nstop "<|im_end|>"\n',
        "template": "{{ .Prompt }}",
        "details": _model_details_for(name, overrides),
        "model_info": {"general.architecture": family},
    }


# --------------------------------------------------------------------------- #
# /api/embed  (Embedding endpoint - Option A)
# --------------------------------------------------------------------------- #


@app.post("/api/embed")
async def embed(request: Request):
    body = await request.json()
    model = body.get("model", "")
    # Ollama accepts either "input" (string or list) or "prompt"
    input_value = body.get("input")
    if input_value is None:
        input_value = body.get("prompt")

    if input_value is None or (isinstance(input_value, str) and not input_value.strip()):
        return JSONResponse(status_code=400, content={"error": "missing input text"})

    log.info("POST /api/embed model=%s", model)

    upstream_body: Dict[str, Any] = {
        "model": model,
        "input": input_value,
    }

    try:
        resp = await _client().post(
            f"{LLAMA_SERVER_URL}/v1/embeddings",
            json=upstream_body,
        )
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        log.error("upstream embedding failed: %s", exc)
        return JSONResponse(status_code=502, content={"error": str(exc)})

    data = resp.json()
    # llama-server /v1/embeddings returns {"data": [{"embedding": [...]}], ...}
    embeddings_data = data.get("data") or []
    if not embeddings_data:
        embedding = []
    else:
        embedding = embeddings_data[0].get("embedding", [])

    return {
        "model": model,
        "created_at": _iso_utc_now(),
        "embedding": embedding,
        "done": True,
    }


# --------------------------------------------------------------------------- #
# /api/chat
# --------------------------------------------------------------------------- #


def _chat_messages(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    return payload.get("messages", [])


async def _stream_chat(payload: Dict[str, Any]) -> AsyncIterator[str]:
    upstream_body = {
        "model": payload.get("model", ""),
        "messages": _chat_messages(payload),
        "stream": True,
        **_ollama_options_to_openai(payload.get("options") or {}),
    }
    started = time.time()

    async with _client().stream(
        "POST", f"{LLAMA_SERVER_URL}/v1/chat/completions", json=upstream_body
    ) as resp:
        resp.raise_for_status()
        async for line in resp.aiter_lines():
            evt = _parse_sse_line(line)
            if not evt:
                continue
            delta = (evt.get("choices") or [{}])[0].get("delta") or {}
            token = delta.get("content")
            if not token:
                continue
            yield (
                json.dumps(
                    {
                        "model": upstream_body["model"],
                        "created_at": _iso_utc_now(),
                        "message": {"role": "assistant", "content": token},
                        "done": False,
                    }
                )
                + "\n"
            )

    elapsed = time.time() - started
    yield (
        json.dumps(
            {
                "model": upstream_body["model"],
                "created_at": _iso_utc_now(),
                "message": {"role": "assistant", "content": ""},
                "done": True,
                "done_reason": "stop",
                "total_duration": _nanoseconds(elapsed),
                "load_duration": 0,
                "prompt_eval_count": 0,
                "eval_count": 0,
            }
        )
        + "\n"
    )


async def _non_stream_chat(payload: Dict[str, Any]) -> Dict[str, Any]:
    upstream_body = {
        "model": payload.get("model", ""),
        "messages": _chat_messages(payload),
        "stream": False,
        **_ollama_options_to_openai(payload.get("options") or {}),
    }
    started = time.time()
    resp = await _client().post(
        f"{LLAMA_SERVER_URL}/v1/chat/completions", json=upstream_body
    )
    resp.raise_for_status()
    data = resp.json()
    elapsed = time.time() - started

    choice = (data.get("choices") or [{}])[0]
    usage = data.get("usage") or {}
    return {
        "model": data.get("model", upstream_body["model"]),
        "created_at": _iso_utc_now(),
        "message": choice.get("message", {"role": "assistant", "content": ""}),
        "done": True,
        "done_reason": choice.get("finish_reason") or "stop",
        "total_duration": _nanoseconds(elapsed),
        "load_duration": 0,
        "prompt_eval_count": usage.get("prompt_tokens", 0),
        "eval_count": usage.get("completion_tokens", 0),
    }


@app.post("/api/chat")
async def chat(request: Request):
    body = await request.json()
    log.info(
        "POST /api/chat model=%s stream=%s",
        body.get("model"),
        body.get("stream", True),
    )
    if body.get("stream", True):
        return StreamingResponse(
            _stream_chat(body),
            media_type="application/x-ndjson",
        )
    try:
        return JSONResponse(await _non_stream_chat(body))
    except httpx.HTTPError as exc:
        log.error("upstream chat failed: %s", exc)
        return JSONResponse(status_code=502, content={"error": str(exc)})


# --------------------------------------------------------------------------- #
# /api/generate
# --------------------------------------------------------------------------- #


def _generate_messages(payload: Dict[str, Any]) -> List[Dict[str, str]]:
    """
    Ollama's /api/generate takes a single ``prompt`` string; llama-server's
    /v1/chat/completions expects a messages array.  We wrap the prompt as
    a single user turn so the model's chat template still applies, but
    honour ``messages`` if the client already provided them.
    """
    if body_messages := payload.get("messages"):
        return body_messages  # type: ignore[return-value]
    return [{"role": "user", "content": payload.get("prompt", "")}]


async def _stream_generate(payload: Dict[str, Any]) -> AsyncIterator[str]:
    upstream_body = {
        "model": payload.get("model", ""),
        "messages": _generate_messages(payload),
        "stream": True,
        **_ollama_options_to_openai(payload.get("options") or {}),
    }
    started = time.time()

    async with _client().stream(
        "POST", f"{LLAMA_SERVER_URL}/v1/chat/completions", json=upstream_body
    ) as resp:
        resp.raise_for_status()
        async for line in resp.aiter_lines():
            evt = _parse_sse_line(line)
            if not evt:
                continue
            delta = (evt.get("choices") or [{}])[0].get("delta") or {}
            token = delta.get("content")
            if not token:
                continue
            yield (
                json.dumps(
                    {
                        "model": upstream_body["model"],
                        "created_at": _iso_utc_now(),
                        "response": token,
                        "done": False,
                    }
                )
                + "\n"
            )

    elapsed = time.time() - started
    yield (
        json.dumps(
            {
                "model": upstream_body["model"],
                "created_at": _iso_utc_now(),
                "response": "",
                "done": True,
                "done_reason": "stop",
                "total_duration": _nanoseconds(elapsed),
                "load_duration": 0,
                "prompt_eval_count": 0,
                "eval_count": 0,
            }
        )
        + "\n"
    )


async def _non_stream_generate(payload: Dict[str, Any]) -> Dict[str, Any]:
    upstream_body = {
        "model": payload.get("model", ""),
        "messages": _generate_messages(payload),
        "stream": False,
        **_ollama_options_to_openai(payload.get("options") or {}),
    }
    started = time.time()
    resp = await _client().post(
        f"{LLAMA_SERVER_URL}/v1/chat/completions", json=upstream_body
    )
    resp.raise_for_status()
    data = resp.json()
    elapsed = time.time() - started

    choice = (data.get("choices") or [{}])[0]
    usage = data.get("usage") or {}
    return {
        "model": data.get("model", upstream_body["model"]),
        "created_at": _iso_utc_now(),
        "response": (choice.get("message") or {}).get("content", ""),
        "done": True,
        "done_reason": choice.get("finish_reason") or "stop",
        "total_duration": _nanoseconds(elapsed),
        "load_duration": 0,
        "prompt_eval_count": usage.get("prompt_tokens", 0),
        "eval_count": usage.get("completion_tokens", 0),
    }


@app.post("/api/generate")
async def generate(request: Request):
    body = await request.json()
    log.info(
        "POST /api/generate model=%s stream=%s",
        body.get("model"),
        body.get("stream", True),
    )
    if body.get("stream", True):
        return StreamingResponse(
            _stream_generate(body),
            media_type="application/x-ndjson",
        )
    try:
        return JSONResponse(await _non_stream_generate(body))
    except httpx.HTTPError as exc:
        log.error("upstream generate failed: %s", exc)
        return JSONResponse(status_code=502, content={"error": str(exc)})


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "proxy:app",
        host=os.environ.get("PROXY_HOST", "0.0.0.0"),
        port=int(os.environ.get("PROXY_PORT", "11434")),
        reload=os.environ.get("PROXY_RELOAD", "0") == "1",
    )
