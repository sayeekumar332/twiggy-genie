"""A scripted stand-in for the LLM. Each script entry is the model's reply to one call:
a list of content blocks, or a function of the message history that returns one."""
import json

from app.agent.llm import LLMResult


def text(t):
    return {"type": "text", "text": t}


def use(id, name, **input):
    return {"type": "tool_use", "id": id, "name": name, "input": input}


def last_confirmation_id(messages):
    for m in reversed(messages):
        if m["role"] == "user" and isinstance(m["content"], list):
            for b in m["content"]:
                if b["type"] == "tool_result":
                    data = json.loads(b["content"])
                    if "confirmation_id" in data:
                        return data["confirmation_id"]
    raise AssertionError("no preview in history")


class FakeLLM:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def stream(self, system, messages, tools):
        self.calls.append({"system": system, "messages": json.loads(json.dumps(messages)), "tools": tools})
        step = self.script.pop(0)
        blocks = step(messages) if callable(step) else step
        if isinstance(blocks, Exception):
            raise blocks
        for b in blocks:
            if b["type"] == "text":
                half = len(b["text"]) // 2
                yield {"type": "text", "text": b["text"][:half]}
                yield {"type": "text", "text": b["text"][half:]}
        stop = "tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn"
        yield {"type": "done", "result": LLMResult(content=blocks, stop_reason=stop, input_tokens=10, output_tokens=5)}
