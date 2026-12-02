"""Redis: per-run agent notes, one LLM rate limit shared by every process, and a lookup cache."""
import asyncio
import json
import os
import time

import redis
from langchain_core.rate_limiters import BaseRateLimiter

R = redis.Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)
NOTES_TTL = 24 * 3600


# ---------- per-run notes (never shared between runs, so eval scenarios can't leak answers) ----------

def _notes(run_id) -> str:
    return f"agentops:run:{run_id}:notes"


def remember(run_id, note: str):
    R.rpush(_notes(run_id), note)
    R.expire(_notes(run_id), NOTES_TTL)


def recall(run_id) -> list[str]:
    return R.lrange(_notes(run_id), 0, -1)


# ---------- shared rate limit ----------

# Reserve the next free slot atomically, on Redis's clock: every process sees one schedule.
_RESERVE = R.register_script("""
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1e6
local slot = math.max(tonumber(redis.call('GET', KEYS[1]) or '0'), now)
redis.call('SET', KEYS[1], tostring(slot + tonumber(ARGV[1])), 'EX', 3600)
return tostring(slot - now)
""")


class RedisRateLimiter(BaseRateLimiter):
    """Spaces requests 60/rpm seconds apart across all processes that share `key`."""

    def __init__(self, key: str, rpm: float):
        self.key, self.gap = f"agentops:rate:{key}", 60 / rpm

    def _wait(self) -> float:
        return float(_RESERVE(keys=[self.key], args=[self.gap]))

    def acquire(self, *, blocking: bool = True) -> bool:
        # always blocks: the slot is already reserved, so giving up would waste it
        time.sleep(self._wait())
        return True

    async def aacquire(self, *, blocking: bool = True) -> bool:
        await asyncio.sleep(self._wait())
        return True


# ---------- cache ----------

def cached(key: str, ttl: int, compute):
    hit = R.get(key)
    if hit is not None:
        return json.loads(hit)
    value = compute()
    R.set(key, json.dumps(value), ex=ttl)
    return value
