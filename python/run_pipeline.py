#!/usr/bin/env python3
"""
Internship Task 7 — end-to-end pipeline orchestrator (enrich -> record -> link).

Turns every imported company in PostgreSQL into a ready-to-send shareable
`/watch?id=<token>` link by composing the existing Task 3/5/6 CLI tools:

    enrich  -> enrich_companies.py --company "<name>"
    record  -> capture_address_video.py --company "<name>"
    link    -> make_video_links.py --company "<name>" --base-url <VIDEO_BASE_URL>

Each stage is verified by re-reading PostgreSQL (not by trusting subprocess
exit codes), persisted per company/stage in `pipeline_state`, retried only on
transient failures, resumable across invocations, and summarized in
`pipeline_report.json`.

Usage:
    python python/run_pipeline.py [--company "ACME GmbH"] [--limit N]
        [--stages enrich,record,link] [--from-stage record]
        [--force] [--force-stage record] [--retries 1]
        [--stop-on-first] [--workers 1] [--dry-run]
        [--output pipeline_report.json] [--env-file config/.env]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

from pipeline import (
    DEFAULT_BASE_URL,
    OUTCOME_BLOCKED,
    OUTCOME_DONE,
    OUTCOME_FAILED,
    OUTCOME_SKIPPED,
    PIPELINE_SCHEMA_SQL,
    STAGE_INDEX,
    STAGES,
    STATUS_DONE,
    STATUS_ERROR,
    STATUS_FAILED,
    STATUS_NAMES,
    STATUS_RUNNING,
    STATUS_SKIPPED,
    StageResult,
    PlannedStage,
    build_full_plan,
    address_complete,
    has_video,
    make_watch_url,
    plan_stage,
    resolve_base_url,
    select_stages,
    summarize_companies,
    write_report,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ENV_FILE = os.path.join(PROJECT_ROOT, "config", ".env")
DEFAULT_OUTPUT = "pipeline_report.json"
SERIAL_STAGES = ("record", "link")  # headed browser / upload+DB writes stay serial


# ---------------------------------------------------------------------------
# Database access (one psycopg2 connection per worker thread, autocommit)
# ---------------------------------------------------------------------------


class Database:
    """Thread-safe DB facade: each worker thread lazily owns its connection."""

    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        dbname: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
    ):
        self.host = host or os.environ.get("DB_HOST", "localhost")
        self.port = int(port or os.environ.get("DB_PORT", "5432"))
        self.dbname = dbname or os.environ.get("DB_NAME", "videos")
        self.user = user or os.environ.get("DB_USER", "video_user")
        self.password = password or os.environ.get("DB_PASSWORD", "video_pass")
        self._local = threading.local()
        self._connections: List[Any] = []
        self._lock = threading.Lock()

    def _connect(self):
        conn = psycopg2.connect(
            host=self.host,
            port=self.port,
            dbname=self.dbname,
            user=self.user,
            password=self.password,
            cursor_factory=RealDictCursor,
        )
        conn.autocommit = True
        return conn

    def get_connection(self):
        conn = getattr(self._local, "conn", None)
        if conn is None or conn.closed:
            conn = self._connect()
            self._local.conn = conn
            with self._lock:
                self._connections.append(conn)
        return conn

    @contextmanager
    def cursor(self):
        conn = self.get_connection()
        cur = conn.cursor()
        try:
            yield cur
        finally:
            cur.close()

    def close(self) -> None:
        with self._lock:
            conns = list(self._connections)
            self._connections.clear()
        for conn in conns:
            try:
                conn.close()
            except Exception:
                pass
        self._local = threading.local()

    def ensure_schema(self) -> None:
        """Idempotent Task 7 migration: pipeline_state + pipeline_runs."""
        with self.cursor() as cur:
            cur.execute(PIPELINE_SCHEMA_SQL)

    def select_candidates(
        self,
        company: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        query = """
            SELECT c.id, c.company_name, c.status,
                   c.postcode, c.city, c.street, c.house_no,
                   c.link_token, v.video_url
            FROM companies c
            LEFT JOIN videos v ON v.company_name = c.company_name
        """
        clauses: List[str] = []
        params: List[Any] = []
        if company:
            clauses.append("c.company_name = %s")
            params.append(company)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY c.id ASC"
        if limit is not None and int(limit) > 0:
            query += " LIMIT %s"
            params.append(int(limit))
        with self.cursor() as cur:
            cur.execute(query, tuple(params))
            return [dict(row) for row in cur.fetchall()]

    def fetch_company(self, company_id: int) -> Optional[Dict[str, Any]]:
        with self.cursor() as cur:
            cur.execute(
                """
                SELECT c.id, c.company_name, c.status,
                       c.postcode, c.city, c.street, c.house_no,
                       c.link_token, c.impressum_url, c.postal_address,
                       v.video_url
                FROM companies c
                LEFT JOIN videos v ON v.company_name = c.company_name
                WHERE c.id = %s;
                """,
                (company_id,),
            )
            row = cur.fetchone()
        return dict(row) if row else None

    def load_states(self, company_id: int) -> Dict[str, Dict[str, Any]]:
        try:
            with self.cursor() as cur:
                cur.execute(
                    "SELECT stage, status, error, detail FROM pipeline_state WHERE company_id = %s ORDER BY id;",
                    (company_id,),
                )
                rows = cur.fetchall()
        except psycopg2.Error as exc:
            # Dry-run on a DB that has not been migrated yet: no states.
            if getattr(exc, "pgcode", None) == "42P01":
                return {}
            raise
        result: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            detail = row.get("detail") if isinstance(row, Mapping) else None
            if not isinstance(detail, Mapping):
                detail = {}
            result[row["stage"]] = {
                "status": row.get("status"),
                "error": row.get("error"),
                "detail": dict(detail),
            }
        return result

    def upsert_state(
        self,
        company_id: int,
        stage: str,
        status: str,
        *,
        error: Optional[str] = None,
        detail: Optional[Mapping[str, Any]] = None,
        finished: bool = True,
    ) -> None:
        detail_json = json.dumps(dict(detail or {}), ensure_ascii=False)
        if status == STATUS_RUNNING:
            sql = """
                INSERT INTO pipeline_state
                    (company_id, stage, status, started_at, finished_at, error, detail)
                VALUES (%s, %s, %s, NOW(), NULL, %s, %s::jsonb)
                ON CONFLICT (company_id, stage) DO UPDATE SET
                    status = EXCLUDED.status,
                    started_at = NOW(),
                    finished_at = NULL,
                    error = EXCLUDED.error,
                    detail = EXCLUDED.detail;
            """
            params: Tuple[Any, ...] = (company_id, stage, status, error, detail_json)
        else:
            sql = """
                INSERT INTO pipeline_state
                    (company_id, stage, status, started_at, finished_at, error, detail)
                VALUES (%s, %s, %s, NOW(), CASE WHEN %s THEN NOW() ELSE NULL END, %s, %s::jsonb)
                ON CONFLICT (company_id, stage) DO UPDATE SET
                    status = EXCLUDED.status,
                    started_at = COALESCE(pipeline_state.started_at, EXCLUDED.started_at, NOW()),
                    finished_at = CASE WHEN %s THEN NOW() ELSE pipeline_state.finished_at END,
                    error = EXCLUDED.error,
                    detail = EXCLUDED.detail;
            """
            params = (company_id, stage, status, bool(finished), error, detail_json, bool(finished))
        with self.cursor() as cur:
            cur.execute(sql, params)

    def delete_states(self, company_id: int, stages: Sequence[str]) -> None:
        if not stages:
            return
        with self.cursor() as cur:
            cur.execute(
                "DELETE FROM pipeline_state WHERE company_id = %s AND stage = ANY(%s);",
                (company_id, list(stages)),
            )

    def open_run(self, total: int) -> int:
        with self.cursor() as cur:
            cur.execute(
                "INSERT INTO pipeline_runs (status, total) VALUES ('running', %s) RETURNING id;",
                (int(total),),
            )
            row = cur.fetchone()
        return int(row["id"])

    def close_run(
        self,
        run_id: int,
        status: str,
        total: int,
        summary: Mapping[str, Any],
    ) -> None:
        with self.cursor() as cur:
            cur.execute(
                """
                UPDATE pipeline_runs
                SET finished_at = NOW(), status = %s, total = %s, summary = %s::jsonb
                WHERE id = %s;
                """,
                (status, int(total), json.dumps(dict(summary), ensure_ascii=False), int(run_id)),
            )


# ---------------------------------------------------------------------------
# Stage adapters — reuse the existing Task 3/5/6 tools unchanged via --company
# ---------------------------------------------------------------------------


def _default_runner(cmd: Sequence[str]):
    return subprocess.run(list(cmd), check=True, capture_output=True, text=True)


def _format_exception(exc: Exception) -> str:
    if isinstance(exc, subprocess.CalledProcessError):
        parts = [f"exit code {exc.returncode}"]
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        tail = (stderr or stdout).strip()
        if tail:
            parts.append(tail[-600:])
        return "; ".join(parts)
    return str(exc)


def _status_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _status_label(status: Any) -> str:
    val = _status_int(status)
    if val is None:
        return f"status={status}"
    return f"status={val} ({STATUS_NAMES.get(val, 'UNKNOWN')})"


def _retryable_status(row: Mapping[str, Any]) -> bool:
    # Task 3 status 4 (ERROR) is transient (network/API); 1/2/3/5 are deterministic.
    return _status_int(row.get("status")) == STATUS_ERROR


class EnrichAdapter:
    """Runs enrich_companies.py --company and verifies DB address completeness."""

    stage = "enrich"

    def __init__(
        self,
        db: Database,
        *,
        force: bool = False,
        runner: Optional[Callable[[Sequence[str]], Any]] = None,
        script_path: Optional[str] = None,
    ):
        self.db = db
        self.force = bool(force)
        self.runner = runner or _default_runner
        self.script_path = script_path or os.path.join(SCRIPT_DIR, "enrich_companies.py")

    def build_command(self, company: Mapping[str, Any]) -> List[str]:
        cmd = [sys.executable, self.script_path, "--company", str(company["company_name"])]
        if self.force:
            cmd.append("--force")
        return cmd

    def run(self, company: Mapping[str, Any]) -> StageResult:
        cid = company["id"]
        err_text = ""
        try:
            self.runner(self.build_command(company))
        except Exception as exc:  # subprocess failure is an ordinary stage failure
            err_text = _format_exception(exc)

        try:
            row = self.db.fetch_company(cid) or {}
        except Exception as exc:
            msg = f"enrich verification failed: {exc}"
            return StageResult(self.stage, STATUS_FAILED, msg, {"retryable": False, "error": str(exc)})

        if address_complete(row):
            detail: Dict[str, Any] = {"status": row.get("status")}
            return StageResult(self.stage, STATUS_DONE, "address complete", detail)

        retryable = _retryable_status(row)
        label = _status_label(row.get("status"))
        if _status_int(row.get("status")) == 0:
            message = "enrich failed (address incomplete, status=0)"
        else:
            message = f"enrich failed ({label})"
        if err_text:
            message += f": {err_text}"
        detail = {"status": row.get("status"), "retryable": retryable}
        if err_text:
            detail["error"] = err_text
        return StageResult(self.stage, STATUS_FAILED, message, detail)


class RecordAdapter:
    """Runs capture_address_video.py --company and verifies a videos row exists."""

    stage = "record"

    def __init__(
        self,
        db: Database,
        *,
        force: bool = False,
        runner: Optional[Callable[[Sequence[str]], Any]] = None,
        script_path: Optional[str] = None,
    ):
        self.db = db
        self.force = bool(force)
        self.runner = runner or _default_runner
        self.script_path = script_path or os.path.join(SCRIPT_DIR, "capture_address_video.py")

    def build_command(self, company: Mapping[str, Any]) -> List[str]:
        # capture_address_video.py accepts --company and automatically bypasses
        # previously failed result entries for an explicit company filter.
        return [sys.executable, self.script_path, "--company", str(company["company_name"])]

    def run(self, company: Mapping[str, Any]) -> StageResult:
        cid = company["id"]
        err_text = ""
        try:
            self.runner(self.build_command(company))
        except Exception as exc:
            err_text = _format_exception(exc)

        try:
            row = self.db.fetch_company(cid) or {}
        except Exception as exc:
            msg = f"record verification failed: {exc}"
            return StageResult(self.stage, STATUS_FAILED, msg, {"retryable": False, "error": str(exc)})

        if has_video(row):
            return StageResult(
                self.stage,
                STATUS_DONE,
                "video uploaded",
                {"video_url": row.get("video_url"), "status": row.get("status")},
            )

        retryable = _retryable_status(row)
        label = _status_label(row.get("status"))
        message = f"record failed (no video; {label})"
        if err_text:
            message += f": {err_text}"
        detail = {"status": row.get("status"), "retryable": retryable}
        if err_text:
            detail["error"] = err_text
        return StageResult(self.stage, STATUS_FAILED, message, detail)


class LinkAdapter:
    """Runs make_video_links.py and verifies companies.link_token is stored."""

    stage = "link"

    def __init__(
        self,
        db: Database,
        *,
        force: bool = False,
        base_url: Optional[str] = None,
        runner: Optional[Callable[[Sequence[str]], Any]] = None,
        script_path: Optional[str] = None,
    ):
        self.db = db
        self.force = bool(force)
        self.base_url = resolve_base_url(base_url)
        self.runner = runner or _default_runner
        self.script_path = script_path or os.path.join(SCRIPT_DIR, "make_video_links.py")

    def build_command(self, company: Mapping[str, Any]) -> List[str]:
        cmd = [
            sys.executable,
            self.script_path,
            "--company",
            str(company["company_name"]),
            "--base-url",
            self.base_url,
        ]
        if self.force:
            cmd.append("--force")
        return cmd

    def run(self, company: Mapping[str, Any]) -> StageResult:
        cid = company["id"]
        err_text = ""
        try:
            self.runner(self.build_command(company))
        except Exception as exc:
            err_text = _format_exception(exc)

        try:
            row = self.db.fetch_company(cid) or {}
        except Exception as exc:
            msg = f"link verification failed: {exc}"
            return StageResult(self.stage, STATUS_FAILED, msg, {"retryable": False, "error": str(exc)})

        token = str(row.get("link_token") or "").strip()
        if token:
            watch_url = make_watch_url(token, self.base_url)
            return StageResult(self.stage, STATUS_DONE, "link ready", {"watch_url": watch_url})
        message = "link failed: link_token was not stored"
        if err_text:
            message += f": {err_text}"
        detail: Dict[str, Any] = {"retryable": False}
        if err_text:
            detail["error"] = err_text
        return StageResult(self.stage, STATUS_FAILED, message, detail)


# Thin standalone helpers mirroring the PDF §5 adapter contract run(company).
def run_enrich(company: Mapping[str, Any], db: Optional[Database] = None, *, force: bool = False,
               runner: Optional[Callable[[Sequence[str]], Any]] = None) -> StageResult:
    own = db is None
    db = db or Database()
    try:
        return EnrichAdapter(db, force=force, runner=runner).run(company)
    finally:
        if own:
            db.close()


def run_record(company: Mapping[str, Any], db: Optional[Database] = None, *, force: bool = False,
               runner: Optional[Callable[[Sequence[str]], Any]] = None) -> StageResult:
    own = db is None
    db = db or Database()
    try:
        return RecordAdapter(db, force=force, runner=runner).run(company)
    finally:
        if own:
            db.close()


def run_link(company: Mapping[str, Any], db: Optional[Database] = None, *, force: bool = False,
             base_url: Optional[str] = None,
             runner: Optional[Callable[[Sequence[str]], Any]] = None) -> StageResult:
    own = db is None
    db = db or Database()
    try:
        return LinkAdapter(db, force=force, base_url=base_url, runner=runner).run(company)
    finally:
        if own:
            db.close()


# ---------------------------------------------------------------------------
# Configuration / CLI
# ---------------------------------------------------------------------------


@dataclass
class PipelineConfig:
    company: Optional[str] = None
    limit: Optional[int] = None
    stages: Optional[str] = None
    from_stage: Optional[str] = None
    force: bool = False
    force_stage: Optional[str] = None
    retries: int = 1
    stop_on_first: bool = False
    workers: int = 1
    dry_run: bool = False
    output: str = DEFAULT_OUTPUT
    env_file: Optional[str] = None


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on", "y")


def _env_int(name: str, default: Optional[int]) -> Optional[int]:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return int(raw.strip())


def _load_env_file(argv: Optional[List[str]]) -> str:
    pre_parser = argparse.ArgumentParser(add_help=False)
    pre_parser.add_argument("--env-file", default=None)
    pre_args, _ = pre_parser.parse_known_args(argv)
    if pre_args.env_file:
        env_path = pre_args.env_file
        if not os.path.isfile(env_path):
            pre_parser.error(f"Environment file not found: {env_path}")
        load_dotenv(env_path)
        return env_path
    env_path = os.environ.get("PIPELINE_ENV_FILE") or DEFAULT_ENV_FILE
    if os.path.isfile(env_path):
        load_dotenv(env_path)
    else:
        load_dotenv()
    return env_path


def build_parser(env_file: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Task 7 pipeline orchestrator: enrich -> record -> link per company",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--company", default=os.environ.get("PIPELINE_COMPANY"), help="Process only one company by name")
    parser.add_argument(
        "--limit",
        type=int,
        default=_env_int("PIPELINE_LIMIT", None),
        help="Cap the batch to N companies",
    )
    parser.add_argument(
        "--stages",
        default=os.environ.get("PIPELINE_STAGES"),
        help="Comma-separated stages to allow (default: enrich,record,link)",
    )
    parser.add_argument(
        "--from-stage",
        default=os.environ.get("PIPELINE_FROM_STAGE"),
        help="Drop stages before this stage (e.g. record)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        default=_env_bool("PIPELINE_FORCE", False),
        help="Re-run every selected stage even if already done/skipped",
    )
    parser.add_argument(
        "--force-stage",
        default=os.environ.get("PIPELINE_FORCE_STAGE"),
        help="Re-run only the named stage (enrich, record or link)",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=_env_int("PIPELINE_RETRIES", 1),
        help="Retries for transient failures (only enrich/record status=4 or retryable adapter failures)",
    )
    parser.add_argument(
        "--stop-on-first",
        action="store_true",
        default=_env_bool("PIPELINE_STOP_ON_FIRST", False),
        help="Abort the batch on the first failed stage",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=_env_int("PIPELINE_WORKERS", 1),
        help="Parallel workers for the enrich stage only; record/link always stay serial",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=_env_bool("PIPELINE_DRY_RUN", False),
        help="Print the per-company plan without DB writes, browser or DeepSeek calls",
    )
    parser.add_argument(
        "--output",
        default=os.environ.get("PIPELINE_OUTPUT") or DEFAULT_OUTPUT,
        help="Path to write the JSON pipeline report",
    )
    parser.add_argument("--env-file", default=env_file, help="Path to .env file (loaded before defaults)")
    return parser


def parse_args(argv: Optional[List[str]] = None) -> PipelineConfig:
    argv_list = list(argv) if argv is not None else None
    env_file = _load_env_file(argv_list)
    parser = build_parser(env_file)
    args = parser.parse_args(argv_list)

    if args.retries < 0:
        parser.error("--retries must be >= 0")
    if args.workers < 1:
        parser.error("--workers must be >= 1")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be >= 1")
    try:
        select_stages(args.stages, args.from_stage)
        if args.force_stage is not None and args.force_stage not in STAGE_INDEX:
            raise ValueError(
                f"Unknown --force-stage value: {args.force_stage}; expected {', '.join(STAGES)}"
            )
    except ValueError as exc:
        parser.error(str(exc))

    return PipelineConfig(
        company=args.company,
        limit=args.limit,
        stages=args.stages,
        from_stage=args.from_stage,
        force=bool(args.force),
        force_stage=args.force_stage,
        retries=int(args.retries),
        stop_on_first=bool(args.stop_on_first),
        workers=int(args.workers),
        dry_run=bool(args.dry_run),
        output=args.output,
        env_file=args.env_file,
    )


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------


def _default_adapters(db: Database, config: PipelineConfig) -> Dict[str, Any]:
    return {
        "enrich": EnrichAdapter(db, force=config.force or config.force_stage == "enrich"),
        "record": RecordAdapter(db, force=config.force or config.force_stage == "record"),
        "link": LinkAdapter(db, force=config.force or config.force_stage == "link"),
    }


def _stage_output_snapshot(stage: str, row: Mapping[str, Any]) -> Any:
    if stage == "enrich":
        return tuple(
            row.get(key)
            for key in ("status", "postcode", "city", "street", "house_no", "postal_address", "impressum_url")
        )
    if stage == "record":
        return row.get("video_url")
    if stage == "link":
        return row.get("link_token")
    return None


def _coerce_result(stage: str, result: Any) -> StageResult:
    if isinstance(result, StageResult):
        text = result.status if isinstance(result.status, str) else STATUS_FAILED
        detail = dict(result.detail) if isinstance(result.detail, Mapping) else {}
        return StageResult(stage, text, result.message or "", detail)
    status = getattr(result, "status", STATUS_FAILED)
    message = getattr(result, "message", "") or ""
    detail = getattr(result, "detail", {}) or {}
    return StageResult(stage, status if isinstance(status, str) else STATUS_FAILED, message,
                       dict(detail) if isinstance(detail, Mapping) else {})


def run_pipeline(
    config: Optional[PipelineConfig] = None,
    *,
    db: Optional[Database] = None,
    adapters: Optional[Mapping[str, Any]] = None,
    sleep_fn: Optional[Callable[[float], Any]] = None,
    **overrides: Any,
) -> Dict[str, Any]:
    """Runs the pipeline and returns the report dict (also written to config.output)."""
    if config is None:
        config = PipelineConfig(**overrides)
    elif overrides:
        config = replace(config, **overrides)

    if config.retries < 0:
        raise ValueError("retries must be >= 0")
    if config.workers < 1:
        raise ValueError("workers must be >= 1")
    if config.force_stage is not None and config.force_stage not in STAGE_INDEX:
        raise ValueError(f"Unknown force_stage: {config.force_stage}")
    if config.env_file and os.path.isfile(config.env_file):
        load_dotenv(config.env_file)

    selected = select_stages(config.stages, config.from_stage)
    selected_set = set(selected)
    base_url = resolve_base_url()
    sleep = sleep_fn or time.sleep

    owns_db = db is None
    db = db or Database()

    log_lock = threading.Lock()

    def log(message: str) -> None:
        with log_lock:
            print(message, flush=True)

    def empty_entry(company: Mapping[str, Any]) -> Dict[str, Any]:
        return {
            "company_name": company["company_name"],
            "stages": {stage: OUTCOME_SKIPPED for stage in STAGES},
            "video_url": company.get("video_url") or None,
            "watch_url": make_watch_url(company.get("link_token"), base_url),
        }

    try:
        if config.dry_run:
            return _run_dry(
                config, db, selected_set, base_url, log, log_lock,
            )

        adapters = adapters if adapters is not None else _default_adapters(db, config)
        db.ensure_schema()
        candidates = db.select_candidates(company=config.company, limit=config.limit)
        run_id = db.open_run(len(candidates))
        total = len(candidates)

        abort_event = threading.Event()
        serial_lock = threading.Lock()
        results: Dict[int, Dict[str, Any]] = {}

        def aborted_entry(index: int, company: Mapping[str, Any], reason: str = "aborted") -> Dict[str, Any]:
            entry = empty_entry(company)
            for stage in STAGES:
                if stage not in selected_set:
                    why = "not_selected"
                else:
                    why = reason
                entry["stages"][stage] = OUTCOME_SKIPPED
                log(f"[{index}/{total}] {company['company_name']} | {stage} | skipped | {why}")
            return entry

        def process_company(index: int, company: Mapping[str, Any]) -> Dict[str, Any]:
            if abort_event.is_set():
                return aborted_entry(index, company)
            cid = company["id"]
            name = company["company_name"]
            current_row: Dict[str, Any] = dict(company)
            states = db.load_states(cid)
            entry = empty_entry(company)
            failed_stage: Optional[str] = None
            pending_invalidations: set = set()
            executed_stages: set = set()

            for stage in STAGES:
                if stage not in selected_set:
                    entry["stages"][stage] = OUTCOME_SKIPPED
                    log(f"[{index}/{total}] {name} | {stage} | skipped | not selected")
                    continue
                if abort_event.is_set():
                    entry["stages"][stage] = OUTCOME_SKIPPED
                    log(f"[{index}/{total}] {name} | {stage} | skipped | aborted")
                    continue
                if failed_stage is not None:
                    blocked_detail = {
                        "reason": "blocked",
                        "predecessor": failed_stage,
                        "message": f"blocked by failed {failed_stage}",
                    }
                    db.upsert_state(cid, stage, STATUS_SKIPPED, detail=blocked_detail, finished=True)
                    states[stage] = {"status": STATUS_SKIPPED, "detail": blocked_detail}
                    entry["stages"][stage] = OUTCOME_BLOCKED
                    log(f"[{index}/{total}] {name} | {stage} | blocked | predecessor {failed_stage} failed")
                    continue

                forced = bool(config.force or config.force_stage == stage)
                planned: PlannedStage = plan_stage(
                    stage,
                    current_row,
                    states.get(stage),
                    forced=forced,
                    record_will_run=False,
                )
                if planned.action == "skip":
                    entry["stages"][stage] = OUTCOME_SKIPPED
                    if planned.persist:
                        skip_detail = {"reason": planned.reason, "message": f"skipped: {planned.reason}"}
                        db.upsert_state(cid, stage, STATUS_SKIPPED, detail=skip_detail, finished=True)
                        states[stage] = {"status": STATUS_SKIPPED, "detail": skip_detail}
                    log(f"[{index}/{total}] {name} | {stage} | skipped | {planned.reason}")
                    continue

                # Execute with retries for transient failures only.
                before_snapshot = _stage_output_snapshot(stage, current_row)
                attempts_allowed = 1 + max(0, int(config.retries))
                result: Optional[StageResult] = None
                for attempt in range(1, attempts_allowed + 1):
                    db.upsert_state(cid, stage, STATUS_RUNNING, detail={"attempt": attempt})
                    states[stage] = {"status": STATUS_RUNNING, "detail": {"attempt": attempt}}
                    try:
                        if stage in SERIAL_STAGES:
                            with serial_lock:
                                raw_result = adapters[stage].run(dict(current_row))
                        else:
                            raw_result = adapters[stage].run(dict(current_row))
                    except Exception as exc:
                        raw_result = StageResult(stage, STATUS_FAILED, str(exc), {"retryable": False, "error": str(exc)})
                    result = _coerce_result(stage, raw_result)
                    executed_stages.add(stage)
                    if (
                        result.status == STATUS_FAILED
                        and bool((result.detail or {}).get("retryable"))
                        and attempt < attempts_allowed
                    ):
                        delay = float(2 ** attempt)  # 2s, 4s, 8s, ...
                        log(
                            f"[{index}/{total}] {name} | {stage} | retry "
                            f"{attempt}/{config.retries} in {delay:g}s | {result.message}"
                        )
                        sleep(delay)
                        continue
                    break

                assert result is not None  # loop always runs at least once
                detail = dict(result.detail or {})
                detail.setdefault("message", result.message or "")

                if result.status == STATUS_DONE:
                    db.upsert_state(cid, stage, STATUS_DONE, detail=detail, finished=True)
                    states[stage] = {"status": STATUS_DONE, "detail": detail}
                    entry["stages"][stage] = OUTCOME_DONE
                    log(f"[{index}/{total}] {name} | {stage} | done | {result.message}")
                elif result.status == STATUS_SKIPPED:
                    detail.setdefault("reason", "adapter_skipped")
                    db.upsert_state(cid, stage, STATUS_SKIPPED, detail=detail, finished=True)
                    states[stage] = {"status": STATUS_SKIPPED, "detail": detail}
                    entry["stages"][stage] = OUTCOME_SKIPPED
                    log(f"[{index}/{total}] {name} | {stage} | skipped | {result.message or detail.get('reason')}")
                else:
                    error_message = result.message or f"{stage} failed"
                    detail["message"] = error_message
                    db.upsert_state(cid, stage, STATUS_FAILED, error=error_message, detail=detail, finished=True)
                    states[stage] = {"status": STATUS_FAILED, "detail": detail}
                    entry["stages"][stage] = OUTCOME_FAILED
                    if "error" not in entry:
                        entry["error"] = error_message
                    failed_stage = stage
                    log(f"[{index}/{total}] {name} | {stage} | failed | {error_message}")
                    if config.stop_on_first:
                        abort_event.set()
                    # Loop continues: remaining selected stages are marked blocked
                    # (or skipped/aborted when stop_on_first aborted the batch).

                if result.status in (STATUS_DONE, STATUS_SKIPPED):
                    try:
                        refreshed = db.fetch_company(cid)
                    except Exception:
                        refreshed = None
                    if refreshed:
                        current_row = dict(refreshed)
                    entry["video_url"] = current_row.get("video_url") or None
                    entry["watch_url"] = make_watch_url(current_row.get("link_token"), base_url)
                    if config.force_stage == stage and not config.force:
                        after_snapshot = _stage_output_snapshot(stage, current_row)
                        if after_snapshot != before_snapshot:
                            for downstream in STAGES[STAGE_INDEX[stage] + 1:]:
                                pending_invalidations.add(downstream)

            # Invalidate dependent stages on the next run only if a specifically
            # forced stage changed its output and the dependent stage did not run.
            to_invalidate = sorted(
                (stage for stage in pending_invalidations if stage not in executed_stages),
                key=lambda item: STAGE_INDEX[item],
            )
            if to_invalidate:
                try:
                    db.delete_states(cid, to_invalidate)
                except Exception:
                    pass

            entry["video_url"] = current_row.get("video_url") or entry.get("video_url")
            entry["watch_url"] = make_watch_url(current_row.get("link_token"), base_url) or entry.get("watch_url")
            return entry

        run_status = "completed"
        try:
            if config.workers <= 1:
                for index, candidate in enumerate(candidates, start=1):
                    if abort_event.is_set():
                        results[index] = aborted_entry(index, candidate)
                    else:
                        try:
                            results[index] = process_company(index, candidate)
                        except Exception as exc:
                            fallback = empty_entry(candidate)
                            fallback["error"] = f"orchestrator error: {exc}"
                            results[index] = fallback
                            log(f"[{index}/{total}] {candidate['company_name']} | pipeline | failed | {exc}")
            else:
                executor = ThreadPoolExecutor(max_workers=int(config.workers))
                futures = {}
                try:
                    for index, candidate in enumerate(candidates, start=1):
                        futures[executor.submit(process_company, index, candidate)] = (index, candidate)
                    for future in as_completed(futures):
                        index, candidate = futures[future]
                        try:
                            results[index] = future.result()
                        except Exception as exc:
                            fallback = empty_entry(candidate)
                            fallback["error"] = f"orchestrator error: {exc}"
                            results[index] = fallback
                            log(f"[{index}/{total}] {candidate['company_name']} | pipeline | failed | {exc}")
                except KeyboardInterrupt:
                    abort_event.set()
                    for future in futures:
                        future.cancel()
                    raise
                finally:
                    executor.shutdown(wait=True, cancel_futures=True)
        except KeyboardInterrupt:
            abort_event.set()
            for index, candidate in enumerate(candidates, start=1):
                if index not in results:
                    results[index] = aborted_entry(index, candidate, reason="interrupted")
            log("Interrupted by user (Ctrl-C); progress saved — re-run to resume.")

        companies = []
        for index, candidate in enumerate(candidates, start=1):
            entry = results.get(index)
            if entry is None:
                entry = aborted_entry(index, candidate)
            companies.append(entry)

        summary = summarize_companies(companies)
        if abort_event.is_set():
            run_status = "aborted"
        db.close_run(run_id, run_status, total, summary)

        report: Dict[str, Any] = {
            "run_id": run_id,
            "status": run_status,
            "total": total,
            "summary": summary,
            "companies": companies,
        }
        report_path = write_report(config.output, report)
        _print_summary(log, report, report_path)
        return report
    finally:
        if owns_db:
            db.close()


def _run_dry(
    config: PipelineConfig,
    db: Database,
    selected_set: set,
    base_url: str,
    log: Callable[[str], None],
    log_lock: threading.Lock,
) -> Dict[str, Any]:
    candidates = db.select_candidates(company=config.company, limit=config.limit)
    total = len(candidates)
    log(f"[*] Dry run: {total} candidate company(ies); no DB writes, browser or API calls.")
    companies: List[Dict[str, Any]] = []
    for index, company in enumerate(candidates, start=1):
        states = db.load_states(company["id"])
        plans = build_full_plan(
            company,
            states,
            force=config.force,
            force_stage=config.force_stage,
            stages=config.stages,
            from_stage=config.from_stage,
        )
        entry: Dict[str, Any] = {
            "company_name": company["company_name"],
            "stages": {},
            "plan": {},
            "video_url": company.get("video_url") or None,
            "watch_url": make_watch_url(company.get("link_token"), base_url),
        }
        for planned in plans:
            if planned.stage not in selected_set:
                outcome = "skipped"
            elif planned.action == "run":
                outcome = "run"
            else:
                outcome = "skipped"
            entry["stages"][planned.stage] = outcome
            entry["plan"][planned.stage] = {"action": planned.action, "reason": planned.reason}
            suffix = f" | {planned.reason}" if planned.reason else ""
            if planned.stage not in selected_set:
                suffix = " | not selected"
            with log_lock:
                print(
                    f"[dry-run] [{index}/{total}] {company['company_name']} | "
                    f"{planned.stage} | {planned.action}{suffix}",
                    flush=True,
                )
        companies.append(entry)

    summary: Dict[str, Dict[str, int]] = {}
    for stage in STAGES:
        summary[stage] = {"run": 0, "skipped": 0}
    for entry in companies:
        for stage in STAGES:
            value = entry["stages"].get(stage, "skipped")
            summary[stage][value if value in summary[stage] else "skipped"] += 1

    report: Dict[str, Any] = {
        "run_id": None,
        "status": "dry_run",
        "total": total,
        "summary": summary,
        "companies": companies,
    }
    report_path = write_report(config.output, report)
    log(f"[*] Dry-run report written to: {report_path}")
    return report


def _print_summary(
    log: Callable[[str], None],
    report: Mapping[str, Any],
    report_path: Optional[str],
) -> None:
    summary = report.get("summary") or {}
    log("=" * 78)
    log(f"  Pipeline run #{report.get('run_id')} — status: {report.get('status')} (total: {report.get('total')})")
    log("=" * 78)
    log(f"  {'stage':<8} {'done':>6} {'skipped':>8} {'failed':>7} {'blocked':>8}")
    for stage in STAGES:
        counts = summary.get(stage) or {}
        log(
            f"  {stage:<8} {int(counts.get(OUTCOME_DONE, 0)):>6} "
            f"{int(counts.get(OUTCOME_SKIPPED, 0)):>8} "
            f"{int(counts.get(OUTCOME_FAILED, 0)):>7} "
            f"{int(counts.get(OUTCOME_BLOCKED, 0)):>8}"
        )
    log("=" * 78)
    if report_path:
        log(f"Report JSON: {report_path}")


def main(argv: Optional[List[str]] = None) -> int:
    try:
        config = parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else (0 if code is None else 1)

    try:
        report = run_pipeline(config)
    except psycopg2.OperationalError as exc:
        print(
            f"[ERROR] Could not connect to PostgreSQL: {exc}\n"
            "        Check DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD in config/.env and that the Docker stack is running.",
            file=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        print("\n[!] Interrupted.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"[ERROR] Pipeline failed: {exc}", file=sys.stderr)
        return 1
    return 0 if report.get("status") in ("completed", "dry_run") else 1


if __name__ == "__main__":
    sys.exit(main())
