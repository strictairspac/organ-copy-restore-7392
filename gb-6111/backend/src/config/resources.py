from redis import Redis
from sqlalchemy import create_engine

from .settings import DATABASE_URL, REDIS_URL

# Concurrent restores each hold a connection plus a lease-heartbeat connection, and the
# forecast/worker paths add a few more; size the pool above the configured concurrency.
engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_size=8, max_overflow=16, pool_timeout=10)
cache = Redis.from_url(REDIS_URL, socket_connect_timeout=2, socket_timeout=3)
