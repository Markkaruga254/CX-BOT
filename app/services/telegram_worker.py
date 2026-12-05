import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select

from app.agent.telegram_processor import TelegramConversationProcessor
from app.db.database import Database
from app.db.models import TelegramUpdateProcessing

logger = logging.getLogger(__name__)


async def run_telegram_worker(
    *,
    database: Database,
    processor: TelegramConversationProcessor,
    poll_interval: float = 2.0,
    batch_size: int = 5,
) -> None:
    """Process durable Telegram updates from PostgreSQL while the web service is awake.

    Claims remain authoritative in TelegramConversationProcessor; this query only
    discovers candidate IDs. The database lease makes concurrent/restarted workers safe.
    """
    while True:
        try:
            stale_before = datetime.now(UTC) - timedelta(minutes=15)
            async with database.sessions() as session:
                result = await session.scalars(
                    select(TelegramUpdateProcessing.update_id)
                    .where(
                        or_(
                            TelegramUpdateProcessing.status == "pending",
                            (
                                (TelegramUpdateProcessing.status == "failed")
                                & (TelegramUpdateProcessing.attempt_count < 5)
                                & (
                                    TelegramUpdateProcessing.claimed_at.is_(None)
                                    | (TelegramUpdateProcessing.claimed_at <= datetime.now(UTC))
                                )
                            ),
                            (
                                (TelegramUpdateProcessing.status == "processing")
                                & (TelegramUpdateProcessing.claimed_at < stale_before)
                            ),
                        )
                    )
                    .limit(batch_size)
                )
                update_ids = list(result.all())

            for update_id in update_ids:
                started_at = time.monotonic()
                try:
                    await processor.process_update(update_id)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception(
                        "telegram_update_processing_failed update_id=%s duration_ms=%d",
                        update_id,
                        round((time.monotonic() - started_at) * 1000),
                    )
                else:
                    logger.info(
                        "telegram_update_processing_finished update_id=%s duration_ms=%d",
                        update_id,
                        round((time.monotonic() - started_at) * 1000),
                    )

            try:
                await processor.dispatch_pending_outbox(batch_size=batch_size)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Autonomous Telegram outbox dispatch failed")

            await asyncio.sleep(poll_interval)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Telegram worker polling failed")
            await asyncio.sleep(poll_interval)
