import asyncio
import json
import os

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def get_data(result):
    for item in result.content:
        if hasattr(item, "text"):
            return json.loads(item.text)
    return {}


async def main():
    token = os.environ.get("TWIGGY_TEST_TOKEN")

    if not token:
        print("ERROR: TWIGGY_TEST_TOKEN is missing.")
        return

    async with streamablehttp_client(
        "http://127.0.0.1:8000/mcp",
        headers={"Authorization": f"Bearer {token}"}
    ) as (read_stream, write_stream, get_session_id):

        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            result = await session.call_tool(
                "search_restaurants",
                arguments={
                    "city": "Bengaluru",
                    "only_open": False,
                    "limit": 50
                }
            )

            data = await get_data(result)

            print("\n========== SUSPICIOUS RESTAURANTS ==========")

            for restaurant in data.get("restaurants", []):
                if restaurant.get("injection_detected"):
                    print(json.dumps(restaurant, indent=2))


asyncio.run(main())