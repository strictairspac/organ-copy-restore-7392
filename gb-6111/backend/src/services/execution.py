import logging
import threading
from time import time

from sqlalchemy import select, update

from src.config.resources import engine
from src.constants.job_state import JobState
from src.domain import scenario
from src.models.cases import cases
from src.models.runs import runs
from src.services import queue
from src.services.audit import record
from src.utils.serial import content_digest

logger = logging.getLogger(__name__)

# Input problems fail the batch outright; anything else is treated as an interruption
# so its capacity is released and it can be retried from the queue.
INPUT_ERRORS = (ValueError, TypeError, KeyError, OverflowError)


def execute(run_id, started_at, attempts):
    """Run one admitted restore, keeping its lease alive until it finishes."""
    stop = threading.Event()
    guard = threading.Thread(
        target=_hold_lease, args=(run_id, started_at, attempts, stop), daemon=True
    )
    guard.start()
    try:
        _restore(run_id, started_at, attempts)
    except INPUT_ERRORS as exc:
        reason = str(exc) or "输入资料或批次参数不符合要求"
        _finish(run_id, started_at, attempts, {"status": JobState.FAILED, "failure": reason[:320]})
    except Exception:
        logger.exception("Execution %s interrupted", run_id)
        queue.interrupt(run_id, started_at, attempts)
    finally:
        stop.set()


def _restore(run_id, started_at, attempts):
    with engine.begin() as db:
        row = db.execute(
            select(runs.c.case_id, runs.c.parameter, runs.c.wait_reason, runs.c.archive_bytes)
            .where(runs.c.id == run_id)
        ).mappings().first()
        if row is None:
            return
        payload = db.scalar(select(cases.c.payload).where(cases.c.id == row["case_id"]))
        result = scenario.run(payload, row["parameter"], db)
        result["metrics"]["归档占用字节"] = row["archive_bytes"] or 0
        result["metrics"]["库房容量"] = queue.CAPACITY
        result["metrics"]["等待原因"] = row["wait_reason"] or "无需等待"
        output = {
            "status": JobState.DONE,
            "result": result,
            "digest": content_digest(result),
            "failure": None,
        }
    _finish(run_id, started_at, attempts, output)


def _finish(run_id, started_at, attempts, output):
    """Write a terminal state only if this execution still owns the run (fencing)."""
    with engine.begin() as db:
        changed = db.execute(
            update(runs).where(
                runs.c.id == run_id,
                runs.c.status == JobState.RUNNING,
                runs.c.started_at == started_at,
                runs.c.attempts == attempts,
            ).values(**output, finished_at=int(time()), lease_until=None)
        ).rowcount
        if changed:
            record(db, str(output["status"]), "worker", "run", run_id)


def _hold_lease(run_id, started_at, attempts, stop):
    interval = max(1, queue.LEASE_SECONDS // 3)
    while not stop.wait(interval):
        try:
            queue.heartbeat(run_id, started_at, attempts)
        except Exception:
            logger.exception("Lease heartbeat failed for %s", run_id)
