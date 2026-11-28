from redis.asyncio import Redis

from app.core.config import settings

redis = Redis.from_url(settings.UPSTASH_REDIS_URL, decode_responses=True)
