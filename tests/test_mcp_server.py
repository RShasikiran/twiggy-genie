"""Tests verifying the remote Streamable HTTP MCP Server at /mcp."""

from __future__ import annotations

import json
import uuid

from app.mcp_server.tools import REQUIRED_TOOL_NAMES
from conftest import register_user


MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}


def _mcp_rpc(client, headers: dict[str, str], method: str, params: dict | None = None, req_id: int = 1) -> dict:
    payload = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        payload["params"] = params
    resp = client.post("/mcp/", headers={**MCP_HEADERS, **headers}, json=payload)
    assert resp.status_code == 200, f"HTTP {resp.status_code}: {resp.text}"
    return resp.json()


def test_mcp_rejects_unauthenticated_and_invalid_tokens(client):
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    r1 = client.post("/mcp/", headers=MCP_HEADERS, json=payload)
    assert r1.status_code == 401
    assert "WWW-Authenticate" in r1.headers

    r2 = client.post(
        "/mcp/",
        headers={**MCP_HEADERS, "Authorization": "Bearer invalid_garbage_token"},
        json=payload,
    )
    assert r2.status_code == 401


def test_mcp_exposes_exact_8_tools_and_full_order_flow(client):
    _, h1 = register_user(client, email=f"mcp1_{uuid.uuid4().hex[:8]}@test.twiggy", diet="veg", allergens=["peanut"])
    _, h2 = register_user(client, email=f"mcp2_{uuid.uuid4().hex[:8]}@test.twiggy", diet="veg")

    # 1. Initialize handshake
    init = _mcp_rpc(
        client,
        h1,
        "initialize",
        {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest-mcp-client", "version": "1.0.0"},
        },
        req_id=1,
    )
    assert "result" in init
    assert init["result"]["serverInfo"]["name"] == "Twiggy Genie"

    # 2. Exact 8 tool names check
    tools_resp = _mcp_rpc(client, h1, "tools/list", req_id=2)
    tool_names = [t["name"] for t in tools_resp["result"]["tools"]]
    assert set(tool_names) == set(REQUIRED_TOOL_NAMES)
    assert len(tool_names) == 8

    def call_tool(headers, name, args):
        rpc = _mcp_rpc(client, headers, "tools/call", {"name": name, "arguments": args}, req_id=10)
        text = rpc["result"]["content"][0]["text"]
        return json.loads(text)

    # 3. search_restaurants
    sr = call_tool(h1, "search_restaurants", {"city": "Bengaluru", "max_price": 350, "limit": 5})
    assert sr["ok"] is True
    assert sr["count"] > 0
    assert sr["data_trust"] == "untrusted_external_data"

    # 4. get_menu on R001 (must filter out nonveg D0002 for veg user)
    menu = call_tool(h1, "get_menu", {"restaurant_id": "R001"})
    assert menu["ok"] is True
    dish_ids = [d["id"] for d in menu["dishes"]]
    assert "D0001" in dish_ids
    assert "D0002" not in dish_ids

    # 5. add_to_cart guardrail blocks nonveg D0002 even if called directly over MCP
    bad_add = call_tool(h1, "add_to_cart", {"dish_id": "D0002", "quantity": 1})
    assert bad_add["ok"] is False
    assert bad_add["error_code"] == "DIET_VIOLATION"

    # 6. add_to_cart safe dish D0001
    good_add = call_tool(h1, "add_to_cart", {"dish_id": "D0001", "quantity": 1})
    assert good_add["ok"] is True
    assert good_add["cart"]["item_count"] == 1

    # 7. Per-user isolation: user 2 sees empty cart over MCP
    u2_cart = call_tool(h2, "view_cart", {})
    assert u2_cart["ok"] is True
    assert u2_cart["cart"]["item_count"] == 0

    # 8. place_order blocked without valid confirmation ID
    no_conf = call_tool(h1, "place_order", {"confirmation_id": "invalid"})
    assert no_conf["ok"] is False

    # 9. preview_order -> place_order -> track_order -> cancel_order
    prev = call_tool(h1, "preview_order", {})
    assert prev["ok"] is True
    conf_id = prev["preview"]["confirmation_id"]
    assert conf_id.startswith("cfm_")

    placed = call_tool(h1, "place_order", {"confirmation_id": conf_id})
    assert placed["ok"] is True
    order_id = placed["order"]["id"]
    assert placed["order"]["status"] == "PLACED"

    tracked = call_tool(h1, "track_order", {"order_id": order_id})
    assert tracked["ok"] is True
    assert tracked["order"]["id"] == order_id

    # User 2 cannot track User 1's order over MCP
    u2_track = call_tool(h2, "track_order", {"order_id": order_id})
    assert u2_track["ok"] is False
    assert u2_track["error_code"] == "ORDER_NOT_FOUND"

    cancelled = call_tool(h1, "cancel_order", {"order_id": order_id, "reason": "MCP test cancel"})
    assert cancelled["ok"] is True
    assert cancelled["order"]["status"] == "CANCELLED"
