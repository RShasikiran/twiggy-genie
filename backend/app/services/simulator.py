"""Background asyncio task simulating order lifecycle progression."""

from __future__ import annotations

import asyncio
import logging

from app.db.session import SessionLocal
from app.services.order_service import advance_all_active_orders

logger = logging.getLogger(__name__)


async def run_order_simulator(stop_event: asyncio.Event, interval_seconds: float = 5.0) -> None:
    logger.info("Order lifecycle simulator started (poll interval=%ss)", interval_seconds)
    while not stop_event.is_set():
        try:
            db = SessionLocal()
            try:
                count = advance_all_active_orders(db)
                if count:
                    logger.debug("Order simulator advanced %s order(s)", count)
            finally:
                db.close()
        except Exception as exc:
            logger.warning("Order simulator tick error: %s", exc)

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue
    logger.info("Order lifecycle simulator stopped")
