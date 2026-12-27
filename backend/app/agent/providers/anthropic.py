"""Anthropic Messages API native tool-use provider."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx

from app.agent.providers.base import LLMProvider, LLMResult, ToolCall


class AnthropicProvider(LLMProvider):
    def __init__(self, *, api_key: str, model: str):
        self.name = f"anthropic:{model}"
        self.api_key = api_key
        self.model = model

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResult:
        formatted: list[dict[str, Any]] = []
        for msg in messages:
            role = msg["role"]
            if role == "user":
                formatted.append({"role": "user", "content": msg.get("content", "")})
            elif role == "assistant":
                blocks: list[dict[str, Any]] = []
                if msg.get("content"):
                    blocks.append({"type": "text", "text": msg["content"]})
                for tc in msg.get("tool_calls") or []:
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": tc["id"],
                            "name": tc["name"],
                            "input": tc.get("arguments", {}),
                        }
                    )
                formatted.append({"role": "assistant", "content": blocks or [{"type": "text", "text": ""}]})
            elif role == "tool":
                formatted.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": msg["tool_call_id"],
                                "content": json.dumps(msg["content"], ensure_ascii=False),
                            }
                        ],
                    }
                )

        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": 1024,
            "system": system_prompt,
            "messages": formatted,
        }
        if tools:
            body["tools"] = [
                {
                    "name": t["name"],
                    "description": t["description"],
                    "input_schema": t["parameters"],
                }
                for t in tools
            ]

        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": self.api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()

        text_chunks: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in data.get("content") or []:
            if block.get("type") == "text":
                text_chunks.append(block.get("text", ""))
            elif block.get("type") == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=block.get("id") or f"call_{uuid.uuid4().hex[:8]}",
                        name=block.get("name", ""),
                        arguments=dict(block.get("input") or {}),
                    )
                )
        return LLMResult(text="\n".join(text_chunks).strip(), tool_calls=tool_calls)
