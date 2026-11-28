import logging
import time
from concurrent.futures import ThreadPoolExecutor

from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from src.config import settings
from src.config.resources import cache, engine
from src.services import queue
from src.services.execution import execute

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("worker")

TICK = 0.5


def check():
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    heartbeat = cache.get("workbench:heartbeat")
    return heartbeat is not None and time.time() - float(heartbeat) < 90


def work():
    workers = max(1, settings.WORKER_CONCURRENCY)
    running = set()
    with ThreadPoolExecutor(max_workers=workers) as tasks:
        while True:
            try:
                cache.set("workbench:heartbeat", time.time(), ex=90)
                running = {future for future in running if not future.done()}
                freed = queue.reap()
                if freed:
                    logger.warning("Requeued interrupted restores: %s", freed)
                slots = workers - len(running)
                if slots <= 0:
                    time.sleep(TICK)
                    continue
                started = queue.admit(slots)
                for run_id, started_at, attempts in started:
                    running.add(tasks.submit(execute, run_id, started_at, attempts))
                if not started:
                    cache.blpop("workbench:wake", timeout=1)
            except (RedisError, SQLAlchemyError):
                logger.exception("Worker connection unavailable")
                time.sleep(2)
            except Exception:
                logger.exception("Worker scheduling error")
                time.sleep(TICK)


if __name__ == "__main__":
    work()
