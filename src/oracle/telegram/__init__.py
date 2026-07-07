"""
Telegram Notification & Command Interface.
PRD 2 §5 (TG-001)
"""

from __future__ import annotations

from oracle.logging import get_logger

log = get_logger(__name__)


class TelegramBot:
    """
    TODO (PRD 2): Sends trade alerts, P&L reports, and error notifications
    via Telegram.  Also accepts /status, /pause, /close commands.
    """

    async def start(self) -> None:
        log.info("telegram_bot_stub_active", message="PRD 2 TelegramBot not yet implemented")

    async def stop(self) -> None:
        pass

    async def send_message(self, text: str) -> None:
        log.debug("telegram_stub_send", text=text[:100])

    async def send_trade_alert(self, trade) -> None:  # type: ignore[type-arg]
        raise NotImplementedError

    async def send_daily_report(self, snapshot) -> None:  # type: ignore[type-arg]
        raise NotImplementedError
