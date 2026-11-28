import os

DATABASE_URL = os.environ["DATABASE_URL"]
REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")
JWT_SECRET = os.environ["JWT_SECRET"]
DEMO_PASSWORD = os.environ["DEMO_PASSWORD"]
SEED_DEMO = os.environ.get("SEED_DEMO", "true").lower() == "true"

# 库房容量：同一库内并发复原的归档字节总占用上限，以及单卷允许的最大归档字节。
REPOSITORY_CAPACITY_BYTES = int(os.environ.get("REPOSITORY_CAPACITY_BYTES", "320"))
# 同一卷最多被后面的卷越过的次数，超过后必须等待其先执行，避免饿死。
MAX_BYPASS = int(os.environ.get("MAX_BYPASS", "2"))
# worker 同时处理的复原卷数。
WORKER_CONCURRENCY = int(os.environ.get("WORKER_CONCURRENCY", "4"))
# 运行租约秒数；worker 崩溃后租约到期即释放容量并重新排队。
LEASE_SECONDS = int(os.environ.get("LEASE_SECONDS", "10"))
# 复原中断后最多重试次数，超过则判定失败。
MAX_ATTEMPTS = int(os.environ.get("MAX_ATTEMPTS", "3"))
