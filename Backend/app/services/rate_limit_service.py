from collections import defaultdict, deque
import logging
import threading
import time

from app.core.config import settings

logger = logging.getLogger("wsegvp.ratelimit")


class RateLimitExceeded(Exception):
    def __init__(self, retry_after_seconds: int):
        self.retry_after_seconds = max(int(retry_after_seconds), 1)
        super().__init__(
            f"Too many requests. Please try again in {self.retry_after_seconds} seconds."
        )


class RateLimiter:
    """
    Sliding-window rate limiter backed by Redis when REDIS_URL is configured.
    Falls back to a thread-safe in-memory limiter ONLY in non-production environments
    so local development works smoothly even if Redis is not running.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._memory_buckets: dict[str, deque[float]] = defaultdict(deque)
        self._redis_client = None
        self._redis_attempted = False

    def _get_redis(self):
        if not settings.redis_url:
            return None
        if self._redis_attempted:
            return self._redis_client
        self._redis_attempted = True
        try:
            import redis

            client = redis.Redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
            )
            client.ping()
            self._redis_client = client
            logger.info("Connected to Redis rate limiter.")
        except Exception:
            if settings.is_production:
                logger.exception("Redis connection failed in production.")
            else:
                logger.warning(
                    "Redis unavailable in dev mode; using in-memory rate limiter fallback."
                )
            self._redis_client = None
        return self._redis_client

    def check(self, key: str, max_requests: int, window_seconds: int) -> None:
        client = self._get_redis()
        if client is not None:
            try:
                now = time.time()
                redis_key = f"rl:{key}"
                pipe = client.pipeline()
                pipe.zremrangebyscore(redis_key, 0, now - window_seconds)
                pipe.zadd(redis_key, {f"{now}:{time.monotonic_ns()}": now})
                pipe.zcard(redis_key)
                pipe.expire(redis_key, window_seconds)
                _, _, count, _ = pipe.execute()
                if count > max_requests:
                    oldest = client.zrange(redis_key, 0, 0, withscores=True)
                    retry_after = (
                        int(window_seconds - (now - oldest[0][1]))
                        if oldest
                        else window_seconds
                    )
                    raise RateLimitExceeded(retry_after)
                return
            except RateLimitExceeded:
                raise
            except Exception:
                if settings.is_production:
                    raise
                logger.warning("Redis error during rate limit check; falling back to memory.")

        now = time.monotonic()
        with self._lock:
            bucket = self._memory_buckets[key]
            cutoff = now - window_seconds
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                retry_after = int(window_seconds - (now - bucket[0])) + 1
                raise RateLimitExceeded(retry_after)
            bucket.append(now)

    def reset_memory(self) -> None:
        with self._lock:
            self._memory_buckets.clear()


rate_limiter = RateLimiter()
