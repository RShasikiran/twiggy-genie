"""Google Gemini native function-calling REST provider."""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from app.agent.providers.base import LLMProvider, LLMResult, ToolCall


def _clean_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Strip JSON-schema keys Gemini rejects (like default) while keeping types/enums/required."""
    allowed = {"type", "description", "properties", "required", "enum", "items"}
    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k not in allowed:
            continue
        if k == "properties" and isinstance(v, dict):
            out[k] = {pk: _clean_schema(pv) for pk, pv in v.items()}
        elif k == "items" and isinstance(v, dict):
            out[k] = _clean_schema(v)
        elif k == "type" and isinstance(v, str):
            out[k] = v.upper()
        else:
            out[k] = v
    return out


class GeminiProvider(LLMProvider):
    def __init__(self, *, api_key: str, model: str):
        self.name = f"gemini:{model}"
        self.api_key = api_key
        self.model = model

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResult:
        contents: list[dict[str, Any]] = []
        for msg in messages:
            role = msg["role"]
            if role == "user":
                contents.append({"role": "user", "parts": [{"text": msg.get("content", "")}]})
            elif role == "assistant":
                parts: list[dict[str, Any]] = []
                if msg.get("content"):
                    parts.append({"text": msg["content"]})
                for tc in msg.get("tool_calls") or []:
                    parts.append({"functionCall": {"name": tc["name"], "args": tc.get("arguments", {})}})
                if parts:
                    contents.append({"role": "model", "parts": parts})
            elif role == "tool":
                contents.append(
                    {
                        "role": "user",
                        "parts": [
                            {
                                "functionResponse": {
                                    "name": msg["name"],
                                    "response": msg["content"] if isinstance(msg["content"], dict) else {"result": msg["content"]},
                                }
                            }
                        ],
                    }
                )

        body: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {"temperature": 0.2},
        }
        if tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t["name"],
                            "description": t["description"],
                            "parameters": _clean_schema(t["parameters"]),
                        }
                        for t in tools
                    ]
                }
            ]

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(url, params={"key": self.api_key}, json=body)
            resp.raise_for_status()
            data = resp.json()

        candidates = data.get("candidates") or []
        if not candidates:
            return LLMResult(text="I couldn't generate a response right now. Please try again.")

        parts = (candidates[0].get("content") or {}).get("parts") or []
        text_chunks: list[str] = []
        tool_calls: list[ToolCall] = []
        for part in parts:
            if "text" in part:
                text_chunks.append(part["text"])
            if "functionCall" in part:
                fc = part["functionCall"]
                tool_calls.append(
                    ToolCall(
                        id=f"call_{uuid.uuid4().hex[:8]}",
                        name=fc.get("name", ""),
                        arguments=dict(fc.get("args") or {}),
                    )
                )
        return LLMResult(text="\n".join(text_chunks).strip(), tool_calls=tool_calls)
