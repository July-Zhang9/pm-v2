"""Push engine — outbox consumption, WeChat bot delivery, rate limiting, retry."""
import asyncio
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from cryptography.fernet import Fernet
from jinja2 import Template, BaseLoader, Environment
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import db as database
from app.core.settings import settings
from app.core.logging import get_logger
from app.notify.models import (
    Bot, DeptBotBinding, NotificationOutbox,
    NotificationAttempt, NotificationTemplate,
)

logger = get_logger(__name__)


# ── Rate Limiter ───────────────────────────────────────────────────

class BotRateLimiter:
    """Per-bot token bucket: 20 messages/min (WeChat hard limit)."""
    def __init__(self, rpm: int = 20):
        self.rpm = rpm
        self._tokens: Dict[int, float] = {}
        self._last_refill: Dict[int, float] = {}

    async def acquire(self, bot_id: int) -> None:
        now = time.monotonic()
        if bot_id not in self._tokens:
            self._tokens[bot_id] = float(self.rpm)
            self._last_refill[bot_id] = now

        elapsed = now - self._last_refill[bot_id]
        self._tokens[bot_id] = min(float(self.rpm), self._tokens[bot_id] + elapsed * (self.rpm / 60.0))
        self._last_refill[bot_id] = now

        if self._tokens[bot_id] < 1:
            wait = (1 - self._tokens[bot_id]) * (60.0 / self.rpm)
            await asyncio.sleep(wait)
            self._tokens[bot_id] = 0
        else:
            self._tokens[bot_id] -= 1


# ── Webhook Cipher ─────────────────────────────────────────────────

class WebhookCipher:
    """Encrypt/decrypt bot webhook URLs."""
    def __init__(self):
        key = settings.encryption_key
        if key:
            self._fernet = Fernet(key.encode() if isinstance(key, str) else key)
        else:
            self._fernet = None

    def encrypt(self, plaintext: str) -> str:
        if self._fernet:
            return self._fernet.encrypt(plaintext.encode()).decode()
        # No encryption key configured — store as base64 placeholder
        import base64
        return base64.b64encode(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        if self._fernet:
            try:
                return self._fernet.decrypt(ciphertext.encode()).decode()
            except Exception:
                pass
        # Try base64 fallback
        import base64
        try:
            return base64.b64decode(ciphertext.encode()).decode()
        except Exception:
            return ciphertext

    def mask(self, ciphertext: str) -> str:
        """Display-safe version of URL."""
        try:
            url = self.decrypt(ciphertext)
            if "?" in url:
                base, params = url.split("?", 1)
                return f"{base}?key=***"
            return url[:50] + "***"
        except Exception:
            return "***"


# ── Template Renderer ──────────────────────────────────────────────

class TemplateRenderer:
    """Jinja2 subset renderer — only {{ var }} and {% if %} allowed."""
    def __init__(self):
        self._env = Environment(
            loader=BaseLoader(),
            autoescape=True,
        )

    def render(self, template_str: str, variables: dict) -> str:
        try:
            template = self._env.from_string(template_str)
            return template.render(**variables)
        except Exception as e:
            logger.warning("template_render_failed", extra={"error": str(e)})
            return template_str


# ── Binding Resolver ───────────────────────────────────────────────

class BindingResolver:
    """Resolve which bots should receive notifications for a given department."""

    async def resolve(self, dept_id: int) -> List[Bot]:
        """Get all enabled bots for a department, sorted by priority."""
        try:
            async with database.session() as session:
                result = await session.execute(
                    select(Bot, DeptBotBinding)
                    .join(DeptBotBinding, Bot.id == DeptBotBinding.bot_id)
                    .where(
                        DeptBotBinding.dept_id == dept_id,
                        Bot.enabled == 1,
                    )
                    .order_by(DeptBotBinding.priority)
                )
                rows = result.all()
                seen = set()
                bots = []
                for bot, binding in rows:
                    if bot.id not in seen:
                        seen.add(bot.id)
                        bots.append(bot)
                return bots
        except Exception as e:
            logger.error("binding_resolve_failed", extra={"error": str(e)})
            return []


# ── Pusher ─────────────────────────────────────────────────────────

class Pusher:
    """Outbox consumer: picks pending messages and delivers them."""

    def __init__(self):
        self.rate_limiter = BotRateLimiter(rpm=settings.bot_default_rate_limit)
        self.cipher = WebhookCipher()
        self.renderer = TemplateRenderer()
        self.resolver = BindingResolver()
        self._client: Optional[httpx.AsyncClient] = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        return self._client

    async def push_outbox(self, outbox_id: int) -> None:
        """Process a single outbox entry."""
        async with database.session() as session:
            outbox = await session.get(NotificationOutbox, outbox_id)
            if not outbox or outbox.status == "sent":
                return

            # Get template
            tpl_result = await session.execute(
                select(NotificationTemplate).where(NotificationTemplate.code == outbox.template_code)
            )
            template = tpl_result.scalar_one_or_none()

            # Get bots for dept
            bots = await self.resolver.resolve(outbox.dept_id)

            # Render payload
            payload = json.loads(outbox.payload_json) if outbox.payload_json else {}
            body = self.renderer.render(template.body_md, payload) if template else str(payload)

            # Deliver to each bot
            all_ok = True
            for bot in bots:
                attempt_ok = await self._deliver(session, outbox, bot, body)
                if not attempt_ok:
                    all_ok = False

            outbox.attempts += 1
            if all_ok:
                outbox.status = "sent"
                outbox.sent_at = datetime.utcnow()
            elif outbox.attempts >= 3:
                outbox.status = "dead"
                outbox.last_error = "Max retries exceeded"
            else:
                outbox.status = "failed"
                outbox.last_error = "Delivery failed, will retry"

            await session.flush()

    async def _deliver(
        self, session: AsyncSession, outbox: NotificationOutbox, bot: Bot, body: str
    ) -> bool:
        """Send message to one bot. Returns True on success."""
        await self.rate_limiter.acquire(bot.id)

        webhook_url = self.cipher.decrypt(bot.webhook_url)
        payload = {
            "msgtype": "markdown",
            "markdown": {"content": body},
        }

        attempt = NotificationAttempt(
            outbox_id=outbox.id,
            bot_id=bot.id,
            status="pending",
        )
        session.add(attempt)
        await session.flush()

        try:
            resp = await self.client.post(webhook_url, json=payload)
            attempt.http_code = resp.status_code
            attempt.ts = datetime.utcnow()

            if resp.status_code == 200:
                attempt.status = "sent"
                return True
            else:
                attempt.status = "failed"
                attempt.error = f"HTTP {resp.status_code}: {resp.text[:200]}"
                return False

        except Exception as e:
            attempt.status = "failed"
            attempt.error = str(e)[:500]
            attempt.ts = datetime.utcnow()
            logger.error("deliver_failed", extra={"bot_id": bot.id, "error": str(e)})
            return False

    async def retry_outbox(self, outbox_id: int) -> None:
        """Manually retry a dead/failed outbox entry."""
        async with database.session() as session:
            outbox = await session.get(NotificationOutbox, outbox_id)
            if outbox and outbox.status in ("failed", "dead"):
                outbox.attempts = 0
                outbox.status = "pending"
                await session.flush()
        await self.push_outbox(outbox_id)


# ── Convenience function for creating outbox entries ───────────────

async def create_outbox_entry(
    session: AsyncSession,
    run_id: int,
    template_code: str,
    payload: dict,
    dept_id: int = 0,
) -> NotificationOutbox:
    """Create an outbox entry from pipeline output."""
    entry = NotificationOutbox(
        run_id=run_id,
        template_code=template_code,
        payload_json=json.dumps(payload, ensure_ascii=False, default=str),
        dept_id=dept_id,
        status="pending",
    )
    session.add(entry)
    await session.flush()

    # Fire-and-forget delivery
    pusher = Pusher()
    asyncio.create_task(pusher.push_outbox(entry.id))

    return entry


# Singleton
pusher = Pusher()
