from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import settings
from app.services.repository_ingestion import initial_repository_ingestion


def get_redis_settings():

    return RedisSettings.from_dsn(settings.UPSTASH_REDIS_URL)


redis_pool = None


async def enqueue_ingestion(owner, repo):
    global redis_pool
    if redis_pool is None:
        redis_pool = await create_pool(get_redis_settings())
    return await redis_pool.enqueue_job("initial_repository_ingestion", owner, repo)


async def startup(ctx):
    global redis_pool
    redis_pool = await create_pool(get_redis_settings())
    ctx["redis"] = redis_pool


async def shutdown(ctx):
    global redis_pool
    redis = ctx.get("redis")

    if redis:
        await redis.close()
    redis_pool = None


class WorkerSettings:
    functions = [initial_repository_ingestion]
    on_startup = startup
    on_shutdown = shutdown

    redis_settings = get_redis_settings()

    max_jobs = 5
    job_timeout = 3600
