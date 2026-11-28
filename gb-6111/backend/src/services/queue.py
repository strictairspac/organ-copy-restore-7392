"""Capacity-aware admission for concurrent restores in one repository.

Restores share a single logical repository (库房). A restore may only start once the
actual archive bytes of its selected work orders fit in the remaining repository
capacity. Queued restores are considered in submission order; a restore that does not
fit may be overtaken by later restores that do, but no restore may be overtaken more
than ``MAX_BYPASS`` times. Interrupted restores release their capacity and return to
the queue so that a retry occupies the repository exactly once.
"""

from time import time

from sqlalchemy import select, text, update

from src.config import settings
from src.config.resources import engine
from src.constants.job_state import JobState
from src.models.runs import runs
from src.services.audit import record

# One repository per deployment, so a single advisory key serialises admission and reaping.
REPOSITORY_LOCK = 6111
CAPACITY = settings.REPOSITORY_CAPACITY_BYTES
MAX_BYPASS = settings.MAX_BYPASS
LEASE_SECONDS = settings.LEASE_SECONDS
MAX_ATTEMPTS = settings.MAX_ATTEMPTS

CAPACITY_REASON = "库房容量不足：需 {size} 字节，当前可用 {free} 字节，等待占用释放"
BLOCKED_REASON = "等候前序维护卷先复原，暂缓启动"
STARVED_REASON = "已连续被越过 {times} 次，须等待前序卷复原后启动"
REQUEUED_REASON = "复原中断，已释放占用并重新排队"


def _lock(db):
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": REPOSITORY_LOCK})


def _expire(db, run_id, now, reason):
    db.execute(update(runs).where(runs.c.id == run_id).values(
        status=JobState.FAILED, failure=reason[:320], finished_at=now, lease_until=None,
    ))
    record(db, JobState.FAILED, "worker", "run", run_id)


def _requeue(db, run_id, reason, attempts):
    if attempts >= MAX_ATTEMPTS:
        _expire(db, run_id, int(time()), "复原中断，重试次数已用尽")
        return False
    db.execute(update(runs).where(runs.c.id == run_id).values(
        status=JobState.QUEUED, started_at=None, lease_until=None, wait_reason=reason,
    ))
    record(db, "requeue", "worker", "run", run_id)
    return True


def reap():
    """Release capacity held by interrupted restores and queue them again.

    A restore whose lease lapsed was cut off (worker exit, crash or lost connection).
    Requeueing it drops the capacity reservation; a retry later occupies the
    repository exactly once. Restores past the attempt limit fail instead.
    """
    now = int(time())
    requeued = []
    with engine.begin() as db:
        _lock(db)
        statement = select(runs).where(
            runs.c.status == JobState.RUNNING,
            runs.c.lease_until.is_not(None),
            runs.c.lease_until < now,
        ).with_for_update(skip_locked=True)
        for row in db.execute(statement).mappings().all():
            if _requeue(db, row["id"], REQUEUED_REASON, row["attempts"] or 0):
                requeued.append(row["id"])
    return requeued


def interrupt(run_id, started_at, attempts):
    """Immediately release a restore that failed unexpectedly, for a queued retry."""
    with engine.begin() as db:
        _lock(db)
        row = db.execute(
            select(runs.c.status, runs.c.started_at, runs.c.attempts)
            .where(runs.c.id == run_id).with_for_update()
        ).mappings().first()
        if (
            row is None
            or row["status"] != JobState.RUNNING
            or row["started_at"] != started_at
            or row["attempts"] != attempts
        ):
            return
        _requeue(db, run_id, REQUEUED_REASON, attempts)


def admit(limit):
    """Start up to ``limit`` queued restores that fit the repository capacity.

    Returns ``(run_id, started_at, attempts)`` tuples ready to execute. ``started_at``
    and ``attempts`` act as a fencing token so a stray execution cannot finish a run
    that was requeued or retried by another worker.
    """
    now = int(time())
    started = []
    with engine.begin() as db:
        _lock(db)
        rows = db.execute(select(runs).order_by(runs.c.id)).mappings().all()
        used = sum(row["archive_bytes"] or 0 for row in rows if row["status"] == JobState.RUNNING)
        free = CAPACITY - used
        skipped = []  # queued restores that did not fit this pass
        blocked = False  # a skipped restore has used up its bypasses; start nothing after it
        for row in rows:
            if row["status"] != JobState.QUEUED:
                continue
            if len(started) >= limit:
                break
            size = row["archive_bytes"] or 0
            if size > CAPACITY:
                # Capacity shrank after admission; this volume can never fit now.
                _expire(db, row["id"], now, f"单卷归档字节 {size} 超出库房容量 {CAPACITY}")
                continue
            bypasses = row["bypasses"] or 0
            if not blocked and size <= free:
                attempts = (row["attempts"] or 0) + 1
                # Keep wait_reason: it records why this volume had to wait, for its result.
                db.execute(update(runs).where(runs.c.id == row["id"]).values(
                    status=JobState.RUNNING, started_at=now, lease_until=now + LEASE_SECONDS,
                    attempts=attempts,
                ))
                record(db, "start", "worker", "run", row["id"])
                started.append((row["id"], now, attempts))
                free -= size
                for wait in skipped:
                    # Every later restore that runs ahead overtakes this one once.
                    wait["bypasses"] += 1
                    db.execute(update(runs).where(runs.c.id == wait["id"]).values(bypasses=wait["bypasses"]))
                    if wait["bypasses"] >= MAX_BYPASS:
                        blocked = True
                continue
            if blocked:
                reason = BLOCKED_REASON
            elif bypasses >= MAX_BYPASS:
                blocked = True
                reason = STARVED_REASON.format(times=MAX_BYPASS)
            elif size > free:
                reason = CAPACITY_REASON.format(size=size, free=max(free, 0))
            else:
                reason = BLOCKED_REASON
            db.execute(update(runs).where(runs.c.id == row["id"]).values(wait_reason=reason))
            skipped.append({"id": row["id"], "bypasses": bypasses})
    return started


def heartbeat(run_id, started_at, attempts):
    """Extend a live lease; stopping the heartbeat lets the reaper reclaim the run."""
    with engine.begin() as db:
        db.execute(update(runs).where(
            runs.c.id == run_id,
            runs.c.status == JobState.RUNNING,
            runs.c.started_at == started_at,
            runs.c.attempts == attempts,
        ).values(lease_until=int(time()) + LEASE_SECONDS))


def occupancy(db):
    """Current occupied bytes in the repository, for reporting."""
    total = db.execute(
        select(runs.c.archive_bytes).where(runs.c.status == JobState.RUNNING)
    ).scalars().all()
    return sum(value or 0 for value in total)
