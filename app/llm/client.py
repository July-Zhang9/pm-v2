"""LLM Gateway — single provider (DeepSeek), rate limiting, retry, cache, cost tracking."""
import hashlib
import json
import time
from typing import Any, Dict, List, Optional

import httpx

from app.core.settings import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class RateLimiter:
    """Token bucket rate limiter."""
    def __init__(self, qpm: int = 60):
        self.qpm = qpm
        self.tokens = qpm
        self.last_refill = time.monotonic()
        self._interval = 60.0 / qpm  # seconds per token

    async def acquire(self) -> None:
        """Wait until a token is available."""
        import asyncio
        now = time.monotonic()
        elapsed = now - self.last_refill
        self.tokens = min(self.qpm, self.tokens + elapsed / self._interval)
        self.last_refill = now

        if self.tokens < 1:
            wait = (1 - self.tokens) * self._interval
            await asyncio.sleep(wait)
            self.tokens = 0
        else:
            self.tokens -= 1


class MessageCache:
    """In-memory prompt cache with 24h TTL."""
    def __init__(self, max_size: int = 1000, ttl_sec: int = 86400):
        self._cache: Dict[str, tuple[float, dict]] = {}
        self._max_size = max_size
        self._ttl = ttl_sec

    def get(self, prompt_hash: str) -> Optional[dict]:
        entry = self._cache.get(prompt_hash)
        if entry:
            ts, value = entry
            if time.time() - ts < self._ttl:
                return value
            del self._cache[prompt_hash]
        return None

    def set(self, prompt_hash: str, value: dict) -> None:
        if len(self._cache) >= self._max_size:
            # Evict oldest
            oldest = min(self._cache, key=lambda k: self._cache[k][0], default=None)
            if oldest:
                del self._cache[oldest]
        self._cache[prompt_hash] = (time.time(), value)


class LLMClient:
    """OpenAI-compatible LLM client for DeepSeek."""

    def __init__(self):
        self.provider = settings.llm_provider
        self.api_key = settings.llm_api_key
        self.base_url = settings.llm_base_url.rstrip("/")
        self.model = settings.llm_model
        self.rate_limiter = RateLimiter(settings.llm_rate_limit_per_min)
        self.cache = MessageCache()
        self._client = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                timeout=httpx.Timeout(60.0),
            )
        return self._client

    def _hash_prompt(self, messages: List[Dict]) -> str:
        return hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest()

    async def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2048,
        response_format: Optional[dict] = None,
    ) -> Dict[str, Any]:
        """Send a chat completion request with retry and cache."""
        # Check cache
        prompt_hash = self._hash_prompt(messages)
        cached = self.cache.get(prompt_hash)
        if cached:
            logger.info("llm_cache_hit", extra={"hash": prompt_hash[:8]})
            return cached

        # Rate limit
        await self.rate_limiter.acquire()

        body = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format:
            body["response_format"] = response_format

        # Retry with exponential backoff
        last_error = None
        for attempt in range(3):
            try:
                resp = await self.client.post("/chat/completions", json=body)
                if resp.status_code == 200:
                    data = resp.json()
                    choice = data["choices"][0]
                    result = {
                        "content": choice["message"]["content"],
                        "model": data.get("model", self.model),
                        "usage": data.get("usage", {}),
                        "cached": False,
                    }
                    # Cache the result
                    self.cache.set(prompt_hash, result)
                    self._record_call(prompt_hash, "success", data.get("usage"))
                    return result

                elif resp.status_code == 429:
                    wait = 2 ** attempt
                    logger.warning("llm_rate_limited", extra={"attempt": attempt, "wait": wait})
                    import asyncio
                    await asyncio.sleep(wait)
                else:
                    last_error = f"HTTP {resp.status_code}: {resp.text[:200]}"
                    logger.error("llm_error", extra={"status": resp.status_code, "body": resp.text[:200]})

            except httpx.TimeoutException:
                last_error = "Request timeout"
                import asyncio
                await asyncio.sleep(2 ** attempt)

        # All retries exhausted
        self._record_call(prompt_hash, "failed")
        raise Exception(f"LLM call failed after 3 attempts: {last_error}")

    def _record_call(self, prompt_hash: str, status: str, usage: dict = None) -> None:
        """Log call details (full persistence via DB when available)."""
        tokens = usage.get("total_tokens", 0) if usage else 0
        logger.info("llm_call", extra={
            "model": self.model,
            "hash": prompt_hash[:8],
            "status": status,
            "tokens": tokens,
        })

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None


# Singleton
llm_client = LLMClient()
