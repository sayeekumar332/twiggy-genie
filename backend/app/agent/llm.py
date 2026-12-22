"""Minimal streaming client for the Anthropic Messages API (plain httpx, no SDK).

The agent only needs one operation, so this stays small: stream() yields text deltas as
they arrive, then one final event with the complete content blocks, stop reason and token
usage. parse_sse/assemble are pure functions so they can be tested without a network.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Iterable, Iterator, Optional

import httpx

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
RETRYABLE = {429, 500, 502, 503, 529}


class LLMError(Exception):
    pass


@dataclass
class LLMResult:
    content: list[dict] = field(default_factory=list)
    stop_reason: Optional[str] = None
    input_tokens: int = 0
    output_tokens: int = 0


def parse_sse(lines: Iterable[str]) -> Iterator[tuple[Optional[str], dict]]:
    event, data = None, []
    for raw in lines:
        line = raw.rstrip("\r\n")
        if line == "":
            if data:
                yield event, json.loads("\n".join(data))
            event, data = None, []
        elif line.startswith(":"):
            continue
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].strip())
    if data:
        yield event, json.loads("\n".join(data))


def assemble(events: Iterable[tuple[Optional[str], dict]]) -> Iterator[dict]:
    blocks: dict[int, dict] = {}
    partial: dict[int, str] = {}
    result = LLMResult()
    for ev, d in events:
        kind = d.get("type", ev)
        if kind == "message_start":
            usage = d.get("message", {}).get("usage", {})
            result.input_tokens = usage.get("input_tokens", 0)
        elif kind == "content_block_start":
            i, cb = d["index"], d["content_block"]
            if cb["type"] == "text":
                blocks[i] = {"type": "text", "text": cb.get("text", "")}
            elif cb["type"] == "tool_use":
                blocks[i] = {"type": "tool_use", "id": cb["id"], "name": cb["name"], "input": {}}
                partial[i] = ""
            elif cb["type"] == "thinking":
                # must be sent back to the API unchanged, signature included
                blocks[i] = {"type": "thinking", "thinking": cb.get("thinking", ""), "signature": cb.get("signature", "")}
            else:
                blocks[i] = dict(cb)  # e.g. redacted_thinking: passed back as received
        elif kind == "content_block_delta":
            i, delta = d["index"], d["delta"]
            if delta["type"] == "text_delta":
                blocks[i]["text"] += delta["text"]
                yield {"type": "text", "text": delta["text"]}
            elif delta["type"] == "input_json_delta":
                partial[i] = partial.get(i, "") + delta["partial_json"]
            elif delta["type"] == "thinking_delta":
                blocks[i]["thinking"] += delta["thinking"]
            elif delta["type"] == "signature_delta":
                blocks[i]["signature"] += delta["signature"]
        elif kind == "content_block_stop":
            i = d["index"]
            if blocks.get(i, {}).get("type") == "tool_use":
                blocks[i]["input"] = json.loads(partial.get(i) or "{}")
        elif kind == "message_delta":
            result.stop_reason = d.get("delta", {}).get("stop_reason", result.stop_reason)
            result.output_tokens = d.get("usage", {}).get("output_tokens", result.output_tokens)
        elif kind == "error":
            raise LLMError(d.get("error", {}).get("message", "stream error"))
    result.content = [blocks[i] for i in sorted(blocks)]
    yield {"type": "done", "result": result}


class AnthropicClient:
    def __init__(self, api_key: str, model: str, max_tokens: int = 1024,
                 http: Optional[httpx.Client] = None):
        self.api_key, self.model, self.max_tokens = api_key, model, max_tokens
        self._http = http or httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0))

    def stream(self, system: str, messages: list[dict], tools: list[dict]) -> Iterator[dict]:
        body = {"model": self.model, "max_tokens": self.max_tokens, "system": system,
                "messages": messages, "tools": tools, "stream": True}
        headers = {"x-api-key": self.api_key, "anthropic-version": API_VERSION,
                   "content-type": "application/json"}
        started = False  # once text has gone out, a retry would repeat it
        for attempt in range(3):
            try:
                with self._http.stream("POST", API_URL, headers=headers, json=body) as r:
                    if r.status_code in RETRYABLE and attempt < 2:
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    if r.status_code != 200:
                        r.read()
                        raise LLMError(f"Anthropic API {r.status_code}: {r.text[:300]}")
                    for ev in assemble(parse_sse(r.iter_lines())):
                        started = True
                        yield ev
                    return
            except httpx.TransportError as e:
                if started or attempt == 2:
                    raise LLMError(f"Could not reach the Anthropic API: {e.__class__.__name__}") from e
                time.sleep(1.5 * (attempt + 1))
