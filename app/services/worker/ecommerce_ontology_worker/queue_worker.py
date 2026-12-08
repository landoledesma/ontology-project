from __future__ import annotations

import json
import signal
import time
from typing import Any

from ecommerce_ontology_core.db import get_conn, run_migrations
from ecommerce_ontology_core.settings import Settings, get_settings
from ecommerce_ontology_core.storage import StoragePort, get_storage
from ecommerce_ontology_worker.agent import run_analyst


def claim_next_job(cfg: Settings) -> dict[str, Any] | None:
    """Atomically claim one queued job using FOR UPDATE SKIP LOCKED."""
    with get_conn(cfg) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH next_job AS (
                    SELECT job_id
                    FROM harness.jobs
                    WHERE status = 'queued'
                    ORDER BY created_at ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                UPDATE harness.jobs j
                SET status = 'running',
                    updated_at = NOW(),
                    events_json = j.events_json || '[{"type":"worker_claimed"}]'::jsonb
                FROM next_job
                WHERE j.job_id = next_job.job_id
                RETURNING j.*
                """
            )
            return cur.fetchone()


def process_one_job(
    cfg: Settings | None = None,
    store: StoragePort | None = None,
) -> str | None:
    """Claim and execute a single queued job from PostgreSQL. Returns job_id or None if queue is empty."""
    settings = cfg or get_settings()
    storage = store or get_storage(settings)
    job = claim_next_job(settings)
    if not job:
        return None

    job_id = job["job_id"]
    live_events: list[dict[str, Any]] = list(job.get("events_json") or [])

    def _on_event(ev: dict[str, Any]) -> None:
        live_events.append(ev)
        try:
            with get_conn(settings) as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE harness.jobs SET events_json = %s::jsonb, updated_at = NOW() WHERE job_id = %s",
                        (json.dumps(live_events, ensure_ascii=False), job_id),
                    )
        except Exception:
            pass

    try:
        result, meta = run_analyst(
            question=job["question"],
            role=job["role"],
            cut_t=job["cut_t"],
            mode=job["mode"],
            store_id=job["store_id"],
            user_id=job["user_id"],
            provider_override=job["provider"] or None,
            model_override=job["model"] or None,
            settings=settings,
            storage=storage,
            on_event=_on_event,
        )
        final_status = "denied" if result.status == "denied" else "completed"
        all_events = live_events
        if meta.get("events"):
            # Ensure access_denied event is present when denied before agent run
            for ev in meta["events"]:
                if ev not in all_events:
                    all_events.append(ev)

        with get_conn(settings) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE harness.jobs
                    SET status = %s,
                        result_json = %s::jsonb,
                        events_json = %s::jsonb,
                        tokens_used = %s,
                        latency_ms = %s,
                        updated_at = NOW()
                    WHERE job_id = %s
                    """,
                    (
                        final_status,
                        json.dumps(result.model_dump(), ensure_ascii=False),
                        json.dumps(all_events, ensure_ascii=False),
                        int(meta.get("tokens_used", 0)),
                        int(meta.get("latency_ms", 0)),
                        job_id,
                    ),
                )
    except Exception as exc:
        live_events.append({"type": "failed", "error": str(exc)})
        with get_conn(settings) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE harness.jobs
                    SET status = 'failed',
                        error_message = %s,
                        events_json = %s::jsonb,
                        updated_at = NOW()
                    WHERE job_id = %s
                    """,
                    (str(exc), json.dumps(live_events, ensure_ascii=False), job_id),
                )
                # Refund reserved credit on internal failure
                cur.execute(
                    """
                    INSERT INTO harness.credit_ledger (store_id, job_id, delta, reason)
                    VALUES (%s, %s, 1, 'refund_failed_job')
                    """,
                    (job["store_id"], job_id),
                )
    return job_id


def run_worker_loop(poll_interval_seconds: float = 0.25) -> None:
    """Long-running queue worker daemon claiming jobs from PostgreSQL harness.jobs."""
    cfg = get_settings()
    run_migrations(cfg)
    store = get_storage(cfg)

    stopping = False

    def _stop(_sig: int, _frame: Any) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    print(f"[ecommerce-ontology-worker] Started queue daemon (storage={cfg.storage_backend}, provider={cfg.llm_provider})", flush=True)
    while not stopping:
        processed = process_one_job(cfg, store)
        if processed is None:
            time.sleep(poll_interval_seconds)
        else:
            print(f"[ecommerce-ontology-worker] Processed job {processed}", flush=True)
