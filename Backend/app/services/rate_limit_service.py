from collections import defaultdict, deque
import hashlib
import hmac
import logging
import math
import threading
import time
from uuid import uuid4

from app.core.config import settings

logger = logging.getLogger("wsegvp.ratelimit")

# Atomic sliding-window check-and-record Lua script.
# Rejected requests MUST NOT call ZADD or EXPIRE so abusive bursts cannot
# extend an active lockout window.
SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

local cutoff = now - window
redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local current = redis.call('ZCARD', key)

if current >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_after = math.max(math.ceil(window), 1)
    if oldest[2] ~= nil then
        local remaining = math.ceil(window - (now - tonumber(oldest[2])))
        if remaining > 0 then
            retry_after = remaining
        else
            retry_after = 1
        end
    end
    return {0, retry_after}
end

redis.call('ZADD', key, now, member)
redis.call('EXPIRE', key, math.max(math.ceil(window), 1))
return {1, 0}
"""


class RateLimitExceeded(Exception):
    def __init__(self, retry_after_seconds: int):
        self.retry_after_seconds = max(int(retry_after_seconds), 1)
        super().__init__(
            f"Too many requests. Please try again in {self.retry_after_seconds} seconds."
        )


class RateLimitUnavailableError(Exception):
    def __init__(self):
        super().__init__(
            "Rate limiting service is temporarily unavailable. Please try again later."
        )


def hash_rate_limit_identifier(value: str) -> str:
    """
    Return a keyed HMAC-SHA256 digest for identifiers such as email addresses
    or reset tokens so raw sensitive values are never stored in Redis/memory keys.
    """
    normalized = value.strip().lower()
    key = settings.effective_rate_limit_pepper.encode("utf-8")
    message = f"rl-id:{normalized}".encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


class RateLimiter:
    """
    Atomic sliding-window rate limiter backed by Redis Lua scripts when REDIS_URL
    is configured.

    - A failed Redis connection enters a bounded exponential backoff cooldown and
      retries automatically once the cooldown elapses (never permanently disabled).
    - In production, missing/unreachable Redis fails closed with
      RateLimitUnavailableError so security-sensitive endpoints cannot silently
      bypass rate limits and raw Redis errors never leak to clients.
    - In non-production environments, falls back to a thread-safe in-memory
      sliding-window limiter so local development continues working without Redis.
    """

    def __init__(self, redis_factory=None):
        self._lock = threading.Lock()
        self._memory_buckets: dict[str, deque[float]] = defaultdict(deque)
        self._redis_factory = redis_factory
        self._redis_client = None
        self._redis_script = None
        self._redis_url_in_use: str | None = None
        self._next_retry_at: float = 0.0
        self._consecutive_failures: int = 0

    def _compute_backoff_seconds(self) -> float:
        base = max(float(settings.redis_retry_cooldown_seconds), 1.0)
        multiplier = 2 ** min(max(self._consecutive_failures - 1, 0), 3)
        return min(base * multiplier, base * 8.0)

    def _reset_redis_locked(self, *, record_failure: bool) -> None:
        self._redis_client = None
        self._redis_script = None
        if record_failure:
            self._consecutive_failures += 1
            self._next_retry_at = time.monotonic() + self._compute_backoff_seconds()
        else:
            self._consecutive_failures = 0
            self._next_retry_at = 0.0

    def _build_redis_client(self, redis_url: str):
        if self._redis_factory is not None:
            return self._redis_factory(redis_url)
        import redis

        timeout = max(float(settings.redis_socket_timeout_seconds), 0.1)
        return redis.Redis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=timeout,
            socket_timeout=timeout,
        )

    def _get_redis(self):
        redis_url = settings.redis_url
        if not redis_url:
            with self._lock:
                self._redis_url_in_use = None
                self._reset_redis_locked(record_failure=False)
            return None, None

        now_mono = time.monotonic()
        with self._lock:
            if self._redis_url_in_use != redis_url:
                self._redis_url_in_use = redis_url
                self._reset_redis_locked(record_failure=False)

            if self._redis_client is not None and self._redis_script is not None:
                return self._redis_client, self._redis_script

            if now_mono < self._next_retry_at:
                return None, None

            try:
                client = self._build_redis_client(redis_url)
                client.ping()
                script = client.register_script(SLIDING_WINDOW_LUA)
                self._redis_client = client
                self._redis_script = script
                self._consecutive_failures = 0
                self._next_retry_at = 0.0
                logger.info("Connected to Redis rate limiter.")
                return client, script
            except Exception as exc:
                self._reset_redis_locked(record_failure=True)
                backoff = max(int(self._next_retry_at - time.monotonic()), 1)
                if settings.is_production:
                    logger.error(
                        "Redis connection failed in production (%s); retrying in %ss.",
                        type(exc).__name__,
                        backoff,
                    )
                else:
                    logger.warning(
                        "Redis unavailable in dev mode (%s); using in-memory fallback and retrying in %ss.",
                        type(exc).__name__,
                        backoff,
                    )
                return None, None

    def _check_memory(self, key: str, max_requests: int, window_seconds: int) -> None:
        now = time.monotonic()
        with self._lock:
            bucket = self._memory_buckets[key]
            cutoff = now - window_seconds
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                retry_after = max(
                    math.ceil(window_seconds - (now - bucket[0])),
                    1,
                )
                raise RateLimitExceeded(retry_after)
            bucket.append(now)

    def check(self, key: str, max_requests: int, window_seconds: int) -> None:
        if max_requests <= 0 or window_seconds <= 0:
            raise ValueError("max_requests and window_seconds must be positive integers.")

        client, script = self._get_redis()
        if client is not None and script is not None:
            try:
                now = time.time()
                redis_key = f"rl:{key}"
                member = f"{now:.6f}:{uuid4().hex}"
                result = script(
                    keys=[redis_key],
                    args=[now, window_seconds, max_requests, member],
                )
                allowed = int(result[0]) == 1
                if not allowed:
                    retry_after = max(int(result[1]), 1)
                    raise RateLimitExceeded(retry_after)
                return
            except RateLimitExceeded:
                raise
            except Exception as exc:
                with self._lock:
                    if self._redis_client is client:
                        self._reset_redis_locked(record_failure=True)
                if settings.is_production:
                    logger.error(
                        "Redis error during rate limit check in production (%s); failing closed.",
                        type(exc).__name__,
                    )
                    raise RateLimitUnavailableError() from None
                logger.warning(
                    "Redis error during rate limit check (%s); falling back to memory.",
                    type(exc).__name__,
                )
        elif settings.is_production:
            raise RateLimitUnavailableError()

        self._check_memory(key, max_requests, window_seconds)

    def reset_memory(self) -> None:
        with self._lock:
            self._memory_buckets.clear()

    def reset_state(self) -> None:
        with self._lock:
            self._memory_buckets.clear()
            self._redis_url_in_use = None
            self._reset_redis_locked(record_failure=False)


rate_limiter = RateLimiter()
