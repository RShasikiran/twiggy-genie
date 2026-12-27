"""Streaming SSE Genie Agent service executing the exact 8 MCP tools."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.orm import Session, joinedload

from app.agent.deterministic import run_deterministic_agent
from app.agent.prompts import build_system_prompt
from app.agent.providers.factory import get_llm_provider
from app.core.security import utcnow
from app.mcp_server.tools import MCP_TOOL_SPECS, dispatch_mcp_tool
from app.models import ChatMessage, ChatSession, User
from app.services import cart_service
from app.core.sanitizer import sanitize_external_payload

logger = logging.getLogger(__name__)
MAX_TOOL_HOPS = 6


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def get_or_create_session(db: Session, user: User, session_id: str | None, first_message: str) -> ChatSession:
    if session_id:
        existing = (
            db.query(ChatSession)
            .options(joinedload(ChatSession.messages))
            .filter(ChatSession.id == session_id, ChatSession.user_id == user.id)
            .first()
        )
        if existing:
            return existing
    title = (first_message.strip()[:60] or "New food order")
    session = ChatSession(user_id=user.id, title=title)
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


async def stream_chat_turn(
    db: Session,
    user: User,
    *,
    message: str,
    session_id: str | None = None,
) -> AsyncIterator[str]:
    session = get_or_create_session(db, user, session_id, message)
    yield _sse("session", {"session_id": session.id, "title": session.title})

    # Load recent conversation history before appending the new user message
    prior_rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session.id)
        .order_by(ChatMessage.created_at.asc())
        .all()
    )
    history = [{"role": m.role, "content": m.content} for m in prior_rows[-12:]]

    user_msg = ChatMessage(session_id=session.id, role="user", content=message.strip(), tool_calls=[], ui_cards={})
    db.add(user_msg)
    session.updated_at = utcnow()
    db.commit()

    tool_trace: list[dict[str, Any]] = []
    ui_cards: dict[str, Any] = {}
    queued_events: list[tuple[str, dict[str, Any]]] = []

    def emit_tool(kind: str, name: str, payload: dict[str, Any]) -> None:
        if kind == "call":
            tool_trace.append({"type": "call", "tool": name, "arguments": payload})
            queued_events.append(("tool_call", {"tool": name, "arguments": payload}))
        else:
            tool_trace.append({"type": "result", "tool": name, "result": payload})
            queued_events.append(("tool_result", {"tool": name, "result": payload}))

    provider = get_llm_provider()
    engine_label = provider.name if provider else "deterministic-fallback"
    yield _sse("meta", {"engine": engine_label})

    reply_text = ""

    if provider is not None:
        try:
            cart_out = cart_service.view_cart(db, user)

# Sanitize external restaurant and dish text before adding cart data to the LLM prompt.
            safe_cart_data = sanitize_external_payload(
                cart_out.model_dump(mode="json")
            )

            cart_summary = json.dumps(
                safe_cart_data,
                ensure_ascii=False
        )
            system_prompt = build_system_prompt(user, cart_summary)
            llm_messages: list[dict[str, Any]] = history + [{"role": "user", "content": message.strip()}]

            for _hop in range(MAX_TOOL_HOPS):
                result = await provider.generate(
                    system_prompt=system_prompt,
                    messages=llm_messages,
                    tools=MCP_TOOL_SPECS,
                )
                if not result.tool_calls:
                    reply_text = result.text or "Done! Let me know what you'd like to do next."
                    break

                llm_messages.append(
                    {
                        "role": "assistant",
                        "content": result.text,
                        "tool_calls": [
                            {"id": tc.id, "name": tc.name, "arguments": tc.arguments}
                            for tc in result.tool_calls
                        ],
                    }
                )
                for tc in result.tool_calls:
                    emit_tool("call", tc.name, tc.arguments)
                    yield _sse("tool_call", {"tool": tc.name, "arguments": tc.arguments})
                    tool_out = dispatch_mcp_tool(db, user.id, tc.name, tc.arguments)
                    llm_safe_tool_out = sanitize_external_payload(tool_out)
                    emit_tool("result", tc.name, tool_out)
                    yield _sse("tool_result", {"tool": tc.name, "result": tool_out})
                    if tool_out.get("ok"):
                        if tc.name == "search_restaurants":
                            ui_cards["restaurants"] = tool_out.get("restaurants", [])[:6]
                        elif tc.name == "get_menu":
                            ui_cards["dishes"] = tool_out.get("dishes", [])[:8]
                            ui_cards["restaurant"] = tool_out.get("restaurant")
                        elif tc.name in ("add_to_cart", "view_cart"):
                            ui_cards["cart"] = tool_out.get("cart")
                        elif tc.name == "preview_order":
                            ui_cards["preview"] = tool_out.get("preview")
                        elif tc.name in ("place_order", "track_order", "cancel_order"):
                            ui_cards["order"] = tool_out.get("order")
                    llm_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "name": tc.name,
                            "content": llm_safe_tool_out,
                        }
                    )
            else:
                reply_text = "I completed several steps — please check your cart or let me know how you'd like to proceed."
        except Exception as exc:
            logger.warning("LLM provider %s failed (%s); falling back to deterministic agent", provider.name, exc)
            engine_label = "deterministic-fallback"
            yield _sse("meta", {"engine": engine_label, "fallback_reason": str(exc)[:180]})
            reply_text, ui_cards = await run_deterministic_agent(
                db, user, message=message, history=history, emit_tool=emit_tool
            )
            for evt_name, evt_data in queued_events:
                yield _sse(evt_name, evt_data)
    else:
        reply_text, ui_cards = await run_deterministic_agent(
            db, user, message=message, history=history, emit_tool=emit_tool
        )
        for evt_name, evt_data in queued_events:
            yield _sse(evt_name, evt_data)

    # Always emit latest cart state so the live cart sidebar stays synchronized
    latest_cart = cart_service.view_cart(db, user).model_dump(mode="json")
    ui_cards["cart"] = latest_cart
    yield _sse("cart_update", {"cart": latest_cart})

    if ui_cards.get("restaurants"):
        yield _sse("restaurant_cards", {"restaurants": ui_cards["restaurants"]})
    if ui_cards.get("dishes"):
        yield _sse("dish_cards", {"dishes": ui_cards["dishes"], "restaurant": ui_cards.get("restaurant")})
    if ui_cards.get("preview"):
        yield _sse("preview_card", {"preview": ui_cards["preview"]})
    if ui_cards.get("order"):
        yield _sse("order_update", {"order": ui_cards["order"]})

    # Stream response in smooth token chunks
    words = reply_text.split(" ")
    chunk_size = 4
    for i in range(0, len(words), chunk_size):
        piece = " ".join(words[i : i + chunk_size])
        if i + chunk_size < len(words):
            piece += " "
        yield _sse("token", {"delta": piece})

    assistant_msg = ChatMessage(
        session_id=session.id,
        role="assistant",
        content=reply_text,
        tool_calls=tool_trace,
        ui_cards=ui_cards,
    )
    db.add(assistant_msg)
    session.updated_at = utcnow()
    db.commit()

    yield _sse(
        "done",
        {
            "session_id": session.id,
            "message_id": assistant_msg.id,
            "engine": engine_label,
        },
    )
