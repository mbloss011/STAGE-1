"""LLM providers.

Messages use the OpenAI chat format internally (role/content/tool_calls/tool_call_id). Two adapters:

* ``OpenAICompat``: OpenAI, LM Studio, Ollama, vLLM, llama.cpp, OpenRouter, DeepSeek, NVIDIA NIM, Gemini...
* ``Anthropic``: the native Messages API, converted to and from the internal format.

``stream()`` yields ``Delta`` objects: text, reasoning, finished tool calls and usage.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from .config import Provider, Settings
from .observability import LLM_LATENCY, LLM_REQUESTS, LLM_TOKENS

log = logging.getLogger("stage1.llm")


class LLMError(RuntimeError):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # raw JSON text

    def args(self) -> dict:
        try:
            v = json.loads(self.arguments or "{}")
            return v if isinstance(v, dict) else {}
        except json.JSONDecodeError:
            return {}


@dataclass
class Delta:
    text: str = ""
    reasoning: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: tuple[int, int] | None = None
    finish: str | None = None


@dataclass
class Completion:
    text: str
    reasoning: str
    tool_calls: list[ToolCall]
    usage: tuple[int, int]


class ThinkSplitter:
    """Moves ``<think>...</think>`` spans that some models emit inline into the reasoning channel."""

    def __init__(self) -> None:
        self.inside = False
        self.buf = ""

    def feed(self, chunk: str) -> tuple[str, str]:
        self.buf += chunk
        text, reasoning = "", ""
        while self.buf:
            tag = "</think>" if self.inside else "<think>"
            i = self.buf.find(tag)
            if i == -1:
                # keep a possible partial tag at the end
                keep = 0
                for k in range(min(len(tag) - 1, len(self.buf)), 0, -1):
                    if tag.startswith(self.buf[-k:]):
                        keep = k
                        break
                out, self.buf = self.buf[: len(self.buf) - keep], self.buf[len(self.buf) - keep:]
                if self.inside:
                    reasoning += out
                else:
                    text += out
                break
            out = self.buf[:i]
            if self.inside:
                reasoning += out
            else:
                text += out
            self.buf = self.buf[i + len(tag):]
            self.inside = not self.inside
        return text, reasoning

    def flush(self) -> tuple[str, str]:
        out, self.buf = self.buf, ""
        return ("", out) if self.inside else (out, "")


def estimate_tokens(messages: list[dict]) -> int:
    n = 0
    for m in messages:
        c = m.get("content")
        if isinstance(c, str):
            n += len(c)
        elif isinstance(c, list):
            n += sum((len(p.get("text", "")) if p.get("type") == "text" else 2400) if isinstance(p, dict) else 0
                     for p in c)  # an image costs roughly 800 tokens
        for tc in m.get("tool_calls") or []:
            n += len(tc.get("function", {}).get("arguments", "")) + 20
    return n // 3 + 4 * len(messages)


class OpenAICompat:
    def __init__(self, provider: Provider, client: httpx.AsyncClient):
        self.p = provider
        self.client = client

    def _headers(self) -> dict:
        h = {"content-type": "application/json"}
        if key := self.p.resolved_key():
            h["authorization"] = f"Bearer {key}"
        if self.p.id == "openrouter":
            h["x-title"] = "STAGE-1"
        return h

    async def models(self) -> list[str]:
        r = await self.client.get(f"{self.p.base_url.rstrip('/')}/models", headers=self._headers(), timeout=8)
        r.raise_for_status()
        return sorted(m["id"] for m in r.json().get("data", []))

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        r = await self.client.post(f"{self.p.base_url.rstrip('/')}/embeddings", headers=self._headers(),
                                   json={"model": model, "input": texts}, timeout=60)
        r.raise_for_status()
        data = sorted(r.json()["data"], key=lambda d: d["index"])
        return [d["embedding"] for d in data]

    async def stream(self, model: str, messages: list[dict], tools: list[dict] | None, temperature: float,
                     max_tokens: int | None) -> AsyncIterator[Delta]:
        body: dict[str, Any] = {"model": model, "messages": messages, "stream": True, "temperature": temperature,
                                "stream_options": {"include_usage": True}}
        if max_tokens:
            body["max_tokens"] = max_tokens
        if tools:
            body["tools"] = tools
        pending: dict[int, dict] = {}
        think = ThinkSplitter()
        usage: tuple[int, int] | None = None
        finish = None
        async with self.client.stream("POST", f"{self.p.base_url.rstrip('/')}/chat/completions",
                                      headers=self._headers(), json=body, timeout=httpx.Timeout(600, connect=10)) as r:
            if r.status_code >= 400:
                raise LLMError(f"{self.p.name} {r.status_code}: {(await r.aread()).decode(errors='replace')[:500]}")
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    chunk = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                if chunk.get("error"):
                    raise LLMError(str(chunk["error"])[:500])
                if u := chunk.get("usage"):
                    usage = (int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0))
                for ch in chunk.get("choices") or []:
                    d = ch.get("delta") or {}
                    rc = d.get("reasoning_content") or d.get("reasoning")
                    if rc:
                        yield Delta(reasoning=rc)
                    if c := d.get("content"):
                        t, rz = think.feed(c)
                        if t or rz:
                            yield Delta(text=t, reasoning=rz)
                    for tc in d.get("tool_calls") or []:
                        slot = pending.setdefault(tc.get("index", 0), {"id": "", "name": "", "arguments": ""})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["name"] += fn["name"]
                        if fn.get("arguments"):
                            slot["arguments"] += fn["arguments"]
                    if ch.get("finish_reason"):
                        finish = ch["finish_reason"]
        t, rz = think.flush()
        if t or rz:
            yield Delta(text=t, reasoning=rz)
        calls = [ToolCall(id=v["id"] or f"call_{i}_{int(time.time() * 1000)}", name=v["name"], arguments=v["arguments"])
                 for i, v in sorted(pending.items()) if v["name"]]
        yield Delta(tool_calls=calls, usage=usage, finish=finish or ("tool_calls" if calls else "stop"))


class Anthropic:
    VERSION = "2023-06-01"

    def __init__(self, provider: Provider, client: httpx.AsyncClient):
        self.p = provider
        self.client = client

    def _headers(self) -> dict:
        return {"content-type": "application/json", "x-api-key": self.p.resolved_key() or "",
                "anthropic-version": self.VERSION}

    async def models(self) -> list[str]:
        r = await self.client.get(f"{self.p.base_url.rstrip('/')}/v1/models", headers=self._headers(), timeout=8)
        r.raise_for_status()
        return sorted(m["id"] for m in r.json().get("data", []))

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        raise LLMError("Anthropic has no embeddings endpoint; pick an embedding model from another provider")

    @staticmethod
    def convert(messages: list[dict]) -> tuple[str, list[dict]]:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system" and isinstance(m.get("content"), str))
        out: list[dict] = []

        def push(role: str, block: dict) -> None:
            if out and out[-1]["role"] == role:
                out[-1]["content"].append(block)
            else:
                out.append({"role": role, "content": [block]})

        for m in messages:
            role = m["role"]
            if role == "system":
                continue
            if role == "tool":
                push("user", {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": str(m.get("content") or "")})
                continue
            content = m.get("content")
            if isinstance(content, str) and content:
                push(role, {"type": "text", "text": content})
            elif isinstance(content, list):
                for part in content:
                    if part.get("type") == "text":
                        push(role, {"type": "text", "text": part["text"]})
                    elif part.get("type") == "image_url":
                        url = part["image_url"]["url"]
                        if url.startswith("data:"):
                            mt, b64 = url[5:].split(";base64,", 1)
                            push(role, {"type": "image", "source": {"type": "base64", "media_type": mt, "data": b64}})
            for tc in m.get("tool_calls") or []:
                try:
                    inp = json.loads(tc["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    inp = {}
                push("assistant", {"type": "tool_use", "id": tc["id"], "name": tc["function"]["name"], "input": inp})
        return system, out

    async def stream(self, model: str, messages: list[dict], tools: list[dict] | None, temperature: float,
                     max_tokens: int | None) -> AsyncIterator[Delta]:
        system, msgs = self.convert(messages)
        body: dict[str, Any] = {"model": model, "messages": msgs, "stream": True, "max_tokens": max_tokens or 8192,
                                "temperature": temperature}
        if system:
            body["system"] = system
        if tools:
            body["tools"] = [{"name": t["function"]["name"], "description": t["function"].get("description", ""),
                              "input_schema": t["function"].get("parameters") or {"type": "object"}} for t in tools]
        blocks: dict[int, dict] = {}
        pin = pout = 0
        finish = None
        async with self.client.stream("POST", f"{self.p.base_url.rstrip('/')}/v1/messages", headers=self._headers(),
                                      json=body, timeout=httpx.Timeout(600, connect=10)) as r:
            if r.status_code >= 400:
                raise LLMError(f"Anthropic {r.status_code}: {(await r.aread()).decode(errors='replace')[:500]}")
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                try:
                    ev = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                t = ev.get("type")
                if t == "message_start":
                    u = ev["message"].get("usage", {})
                    pin = int(u.get("input_tokens", 0)) + int(u.get("cache_read_input_tokens", 0) or 0)
                elif t == "content_block_start":
                    cb = ev["content_block"]
                    blocks[ev["index"]] = {"type": cb["type"], "id": cb.get("id", ""), "name": cb.get("name", ""), "json": ""}
                elif t == "content_block_delta":
                    d = ev["delta"]
                    if d["type"] == "text_delta":
                        yield Delta(text=d["text"])
                    elif d["type"] == "thinking_delta":
                        yield Delta(reasoning=d["thinking"])
                    elif d["type"] == "input_json_delta":
                        blocks[ev["index"]]["json"] += d["partial_json"]
                elif t == "message_delta":
                    pout = int(ev.get("usage", {}).get("output_tokens", pout))
                    finish = ev.get("delta", {}).get("stop_reason") or finish
                elif t == "error":
                    raise LLMError(str(ev.get("error"))[:500])
        calls = [ToolCall(id=b["id"], name=b["name"], arguments=b["json"] or "{}")
                 for _, b in sorted(blocks.items()) if b["type"] == "tool_use"]
        yield Delta(tool_calls=calls, usage=(pin, pout), finish="tool_calls" if calls else (finish or "stop"))


class LLMHub:
    """Resolves model references and runs completions with retries, metrics and usage accounting."""

    def __init__(self) -> None:
        self.client = httpx.AsyncClient(limits=httpx.Limits(max_connections=50))
        self._model_cache: dict[str, tuple[float, list[str]]] = {}

    async def close(self) -> None:
        await self.client.aclose()

    def adapter(self, provider: Provider) -> OpenAICompat | Anthropic:
        return Anthropic(provider, self.client) if provider.kind == "anthropic" else OpenAICompat(provider, self.client)

    def resolve(self, settings: Settings, ref: str) -> tuple[Provider, str]:
        """``@big``/``@small``/``@embed`` -> role; ``provider:model`` -> explicit."""
        if ref.startswith("@"):
            ref = getattr(settings.models, ref[1:], settings.models.big)
        pid, _, model = ref.partition(":")
        p = settings.provider(pid)
        if not p or not model:
            raise LLMError(f"unknown model reference {ref!r}: use provider:model with a configured provider")
        if not p.enabled:
            raise LLMError(f"provider {p.name} is disabled (Settings → Providers)")
        return p, model

    async def list_models(self, settings: Settings, refresh: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {}

        async def one(p: Provider) -> None:
            cached = self._model_cache.get(p.id)
            if cached and not refresh and time.time() - cached[0] < 60:
                out[p.id] = {"ok": True, "models": cached[1]}
                return
            try:
                ms = await self.adapter(p).models()
                self._model_cache[p.id] = (time.time(), ms)
                out[p.id] = {"ok": True, "models": ms}
            except Exception as e:  # noqa: BLE001
                out[p.id] = {"ok": False, "models": [], "error": str(e)[:200]}

        await asyncio.gather(*(one(p) for p in settings.providers if p.enabled))
        return out

    async def stream(self, settings: Settings, ref: str, messages: list[dict], tools: list[dict] | None = None,
                     temperature: float = 0.3, max_tokens: int | None = None,
                     on_usage: Any = None) -> AsyncIterator[Delta]:
        provider, model = self.resolve(settings, ref)
        ad = self.adapter(provider)
        t0 = time.monotonic()
        attempt = 0
        while True:
            emitted = False
            try:
                async for d in ad.stream(model, messages, tools, temperature, max_tokens):
                    emitted = True
                    if d.usage:
                        pin, pout = d.usage
                        if not pin:
                            pin = estimate_tokens(messages)
                        d.usage = (pin, pout)
                        LLM_TOKENS.labels(provider.id, model, "prompt").inc(pin)
                        LLM_TOKENS.labels(provider.id, model, "completion").inc(pout)
                        if on_usage:
                            await on_usage(provider.id, model, pin, pout)
                    yield d
                LLM_REQUESTS.labels(provider.id, model, "ok").inc()
                LLM_LATENCY.labels(provider.id, model).observe(time.monotonic() - t0)
                return
            except (httpx.TransportError, LLMError) as e:
                retriable = isinstance(e, httpx.TransportError) or any(c in str(e) for c in (" 429", " 500", " 502", " 503", " 529"))
                if emitted or not retriable or attempt >= 2:
                    LLM_REQUESTS.labels(provider.id, model, "error").inc()
                    if isinstance(e, httpx.TransportError):
                        raise LLMError(f"{provider.name} unreachable at {provider.base_url}: {e}") from e
                    raise
                attempt += 1
                await asyncio.sleep(1.5 * attempt)

    async def complete(self, settings: Settings, ref: str, messages: list[dict], tools: list[dict] | None = None,
                       temperature: float = 0.2, max_tokens: int | None = None, on_usage: Any = None) -> Completion:
        text, reasoning, calls, usage = [], [], [], (0, 0)
        async for d in self.stream(settings, ref, messages, tools, temperature, max_tokens, on_usage):
            text.append(d.text)
            reasoning.append(d.reasoning)
            calls.extend(d.tool_calls)
            if d.usage:
                usage = d.usage
        return Completion("".join(text).strip(), "".join(reasoning), calls, usage)

    async def embed(self, settings: Settings, texts: list[str]) -> list[list[float]]:
        provider, model = self.resolve(settings, "@embed")
        return await self.adapter(provider).embed(model, texts)


_JSON_BLOCK = re.compile(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", re.S)


def parse_json(text: str) -> Any:
    """Best-effort JSON extraction from a model reply (fenced block, bare object, or first {...})."""
    text = text.strip()
    for candidate in ([m.group(1) for m in _JSON_BLOCK.finditer(text)] + [text]):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
    for open_, close in (("{", "}"), ("[", "]")):
        i, j = text.find(open_), text.rfind(close)
        if i != -1 and j > i:
            try:
                return json.loads(text[i: j + 1])
            except json.JSONDecodeError:
                continue
    raise ValueError("no JSON found in model reply")
