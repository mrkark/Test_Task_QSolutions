#!/usr/bin/env python3
"""
Internship Task 7 — pure pipeline model for the enrich -> record -> link batch.

Contains the stage model, pure DB-row gate predicates, planning logic,
state-transition helpers, schema DDL and report helpers. Kept free of
Playwright/network/subprocess imports so it can be unit-tested in isolation.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Union

STAGES: tuple = ("enrich", "record", "link")
STAGE_INDEX: Dict[str, int] = {stage: idx for idx, stage in enumerate(STAGES)}

# pipeline_state.status values (DB CHECK constraint)
STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_SKIPPED = "skipped"
STATUS_FAILED = "failed"
STATE_STATUSES = (STATUS_PENDING, STATUS_RUNNING, STATUS_DONE, STATUS_SKIPPED, STATUS_FAILED)

# Report outcome buckets (blocked is distinct from failed/skipped)
OUTCOME_DONE = "done"
OUTCOME_SKIPPED = "skipped"
OUTCOME_FAILED = "failed"
OUTCOME_BLOCKED = "blocked"

ADDRESS_COLUMNS = ("postcode", "city", "street", "house_no")

# Task 3 companies.status codes
STATUS_OK = 0
STATUS_NO_IMPRESSUM_LINK_FOUND = 1
STATUS_PARSING_FAILED = 2
STATUS_ADDRESS_INCOMPLETE = 3
STATUS_ERROR = 4
STATUS_NO_WEBSITE = 5
STATUS_NAMES = {
    STATUS_OK: "OK",
    STATUS_NO_IMPRESSUM_LINK_FOUND: "NO_IMPRESSUM_LINK_FOUND",
    STATUS_PARSING_FAILED: "PARSING_FAILED",
    STATUS_ADDRESS_INCOMPLETE: "ADDRESS_INCOMPLETE",
    STATUS_ERROR: "ERROR",
    STATUS_NO_WEBSITE: "NO_WEBSITE",
}

DEFAULT_BASE_URL = "http://localhost:8000"

PIPELINE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS pipeline_state (
    id          SERIAL PRIMARY KEY,
    company_id  INTEGER NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    stage       TEXT    NOT NULL CHECK (stage IN ('enrich', 'record', 'link')),
    status      TEXT    NOT NULL CHECK (status IN ('pending', 'running', 'done', 'skipped', 'failed')),
    started_at  TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    error       TEXT,
    detail      JSONB,
    UNIQUE (company_id, stage)
);

CREATE INDEX IF NOT EXISTS idx_pipeline_state_company ON pipeline_state (company_id);
CREATE INDEX IF NOT EXISTS idx_pipeline_state_status ON pipeline_state (status);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    id          SERIAL PRIMARY KEY,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    status      TEXT,
    total       INTEGER,
    summary     JSONB
);
"""


@dataclass
class StageResult:
    """Result returned by a stage adapter: status in done | skipped | failed."""
    stage: str
    status: str
    message: str = ""
    detail: dict = field(default_factory=dict)


@dataclass(frozen=True)
class PlannedStage:
    """Pure per-stage planning decision."""
    stage: str
    action: str  # "run" | "skip"
    reason: str = ""
    persist: bool = True


def _as_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _non_empty(value: Any) -> bool:
    return bool(str(value).strip()) if value is not None else False


# ---------------------------------------------------------------------------
# Pure gate predicates (PDF §3) — derived only from the live DB row
# ---------------------------------------------------------------------------


def address_complete(row: Mapping[str, Any]) -> bool:
    """Complete ⇔ postcode, city, street, house_no are all non-empty (Task 3 §4.6)."""
    return all(_non_empty(row.get(col)) for col in ADDRESS_COLUMNS)


def has_video(row: Mapping[str, Any]) -> bool:
    """True when a videos row with a non-empty video_url exists."""
    return _non_empty(row.get("video_url"))


def has_link(row: Mapping[str, Any]) -> bool:
    """True when companies.link_token has already been minted."""
    return _non_empty(row.get("link_token"))


def is_no_website(row: Mapping[str, Any]) -> bool:
    return _as_int(row.get("status")) == STATUS_NO_WEBSITE


def is_enrich_due(row: Mapping[str, Any]) -> bool:
    """Task 7 §3.1: status IS DISTINCT FROM 0 OR any address field is empty."""
    return _as_int(row.get("status")) != STATUS_OK or not address_complete(row)


def is_record_due(row: Mapping[str, Any]) -> bool:
    """Task 7 §3.2: no uploaded video yet."""
    return not has_video(row)


def is_link_due(row: Mapping[str, Any]) -> bool:
    """Task 7 §3.3: video exists, but no shareable link_token yet."""
    return has_video(row) and not has_link(row)


def is_due(stage: str, row: Mapping[str, Any]) -> bool:
    if stage == "enrich":
        return is_enrich_due(row)
    if stage == "record":
        return is_record_due(row)
    if stage == "link":
        return is_link_due(row)
    raise ValueError(f"Unknown pipeline stage: {stage!r}")


# ---------------------------------------------------------------------------
# State / planning
# ---------------------------------------------------------------------------


def select_stages(
    stages: Optional[Union[str, Iterable[str]]] = None,
    from_stage: Optional[str] = None,
) -> List[str]:
    """Returns the ordered selected stages after applying --stages / --from-stage."""
    if stages is None or (isinstance(stages, str) and not stages.strip()):
        selected = list(STAGES)
    else:
        if isinstance(stages, str):
            requested = [part.strip() for part in stages.split(",") if part.strip()]
        else:
            requested = [str(part).strip() for part in stages if str(part).strip()]
        unknown = [stage for stage in requested if stage not in STAGE_INDEX]
        if unknown:
            raise ValueError(f"Unknown pipeline stage(s): {', '.join(unknown)}; expected {', '.join(STAGES)}")
        selected = [stage for stage in STAGES if stage in set(requested)]
        if not selected:
            raise ValueError("No pipeline stages selected")

    if from_stage:
        if from_stage not in STAGE_INDEX:
            raise ValueError(f"Unknown --from-stage value: {from_stage}; expected {', '.join(STAGES)}")
        selected = [stage for stage in selected if STAGE_INDEX[stage] >= STAGE_INDEX[from_stage]]
        if not selected:
            raise ValueError("No pipeline stages remain after --from-stage filtering")
    return selected


def normalize_state_map(state_rows: Any) -> Dict[str, Dict[str, Any]]:
    """Normalizes pipeline_state rows (list/dict) into stage -> {status, detail}."""
    result: Dict[str, Dict[str, Any]] = {}
    if not state_rows:
        return result

    if isinstance(state_rows, Mapping):
        for stage, value in state_rows.items():
            if stage not in STAGE_INDEX:
                continue
            if isinstance(value, Mapping):
                status = value.get("status")
                detail = value.get("detail")
            else:
                status = value
                detail = {}
            result[stage] = _normalize_state_entry(status, detail)
        return result

    for item in state_rows:
        if isinstance(item, Mapping):
            stage = item.get("stage")
            status = item.get("status")
            detail = item.get("detail")
        else:
            stage = getattr(item, "stage", None)
            status = getattr(item, "status", None)
            detail = getattr(item, "detail", None)
        if stage in STAGE_INDEX:
            result[stage] = _normalize_state_entry(status, detail)
    return result


def _normalize_state_entry(status: Any, detail: Any) -> Dict[str, Any]:
    if isinstance(detail, str):
        try:
            detail = json.loads(detail)
        except (TypeError, ValueError):
            detail = {}
    if not isinstance(detail, Mapping):
        detail = {}
    return {"status": status, "detail": dict(detail)}


def state_is_terminal(state: Any) -> bool:
    """done/skipped are terminal; blocked skips stay re-plannable for resume."""
    if not state:
        return False
    entry = state if isinstance(state, Mapping) else {"status": state, "detail": {}}
    status = entry.get("status")
    if status == STATUS_DONE:
        return True
    if status == STATUS_SKIPPED:
        detail = _normalize_state_entry(status, entry.get("detail")).get("detail") or {}
        # A stage blocked by an upstream failure must be re-planned on the next
        # invocation once the upstream stage succeeds (resume contract).
        return detail.get("reason") != "blocked"
    return False


def plan_stage(
    stage: str,
    company: Mapping[str, Any],
    state: Any = None,
    *,
    forced: bool = False,
    record_will_run: bool = False,
) -> PlannedStage:
    """Pure decision for one stage given the live row and its stored state."""
    if stage not in STAGE_INDEX:
        raise ValueError(f"Unknown pipeline stage: {stage!r}")

    if isinstance(state, Mapping):
        normalized = _normalize_state_entry(state.get("status"), state.get("detail"))
    elif isinstance(state, str):
        normalized = {"status": state, "detail": {}}
    else:
        normalized = None
    if not forced and state_is_terminal(normalized):
        detail = (normalized or {}).get("detail") or {}
        reason = "already_done" if (normalized or {}).get("status") == STATUS_DONE else (
            detail.get("reason") or "already_skipped"
        )
        return PlannedStage(stage, "skip", reason, persist=False)

    if stage == "enrich":
        if is_no_website(company):
            return PlannedStage(stage, "skip", "no_website", persist=True)
        if not forced and not is_enrich_due(company):
            return PlannedStage(stage, "skip", "already_satisfied", persist=True)
        return PlannedStage(stage, "run")

    if stage == "record":
        if is_no_website(company):
            return PlannedStage(stage, "skip", "no_website", persist=True)
        if not forced and not is_record_due(company):
            return PlannedStage(stage, "skip", "already_satisfied", persist=True)
        return PlannedStage(stage, "run")

    # link
    if not forced and has_link(company):
        return PlannedStage(stage, "skip", "already_satisfied", persist=True)
    has_vid = has_video(company)
    if forced:
        if has_vid or record_will_run:
            return PlannedStage(stage, "run")
        return PlannedStage(stage, "skip", "no_video", persist=is_no_website(company))
    if has_vid:
        return PlannedStage(stage, "run")
    if record_will_run:
        return PlannedStage(stage, "run")
    if is_no_website(company):
        return PlannedStage(stage, "skip", "no_website", persist=True)
    # Gate is not met because no video exists yet and record is not selected in
    # this invocation; do not persist a terminal skipped state.
    return PlannedStage(stage, "skip", "no_video", persist=False)


def build_plan(
    company: Mapping[str, Any],
    state_rows: Any = None,
    *,
    force: bool = False,
    force_stage: Optional[str] = None,
    stages: Optional[Union[str, Iterable[str]]] = None,
    from_stage: Optional[str] = None,
) -> List[PlannedStage]:
    """Returns plans for the selected stages in canonical order."""
    if force_stage is not None and force_stage not in STAGE_INDEX:
        raise ValueError(f"Unknown --force-stage value: {force_stage}; expected {', '.join(STAGES)}")
    selected = select_stages(stages, from_stage)
    state_map = normalize_state_map(state_rows)

    plans: List[PlannedStage] = []
    record_will_run = False
    for stage in selected:
        forced = bool(force or force_stage == stage)
        plan = plan_stage(
            stage,
            company,
            state_map.get(stage),
            forced=forced,
            record_will_run=record_will_run if stage == "link" else False,
        )
        if stage == "record":
            record_will_run = plan.action == "run"
        plans.append(plan)
    return plans


def build_full_plan(
    company: Mapping[str, Any],
    state_rows: Any = None,
    *,
    force: bool = False,
    force_stage: Optional[str] = None,
    stages: Optional[Union[str, Iterable[str]]] = None,
    from_stage: Optional[str] = None,
) -> List[PlannedStage]:
    """Returns entries for all three stages (non-selected marked skipped)."""
    selected = {p.stage: p for p in build_plan(
        company,
        state_rows,
        force=force,
        force_stage=force_stage,
        stages=stages,
        from_stage=from_stage,
    )}
    return [
        selected.get(stage, PlannedStage(stage, "skip", "not_selected", persist=False))
        for stage in STAGES
    ]


def plan_stages(
    company: Mapping[str, Any],
    state_rows: Any = None,
    *,
    force: bool = False,
    force_stage: Optional[str] = None,
    stages: Optional[Union[str, Iterable[str]]] = None,
    from_stage: Optional[str] = None,
) -> List[str]:
    """Ordered list of stages to run for a company (pure, per PDF §4)."""
    return [
        plan.stage
        for plan in build_plan(
            company,
            state_rows,
            force=force,
            force_stage=force_stage,
            stages=stages,
            from_stage=from_stage,
        )
        if plan.action == "run"
    ]


# ---------------------------------------------------------------------------
# Report / URL helpers
# ---------------------------------------------------------------------------


def resolve_base_url(base_url: Optional[str] = None) -> str:
    return (base_url or os.environ.get("VIDEO_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")


def make_watch_url(link_token: Optional[str], base_url: Optional[str] = None) -> Optional[str]:
    token = str(link_token or "").strip()
    if not token:
        return None
    return f"{resolve_base_url(base_url)}/watch?id={token}"


def empty_summary(stages: Sequence[str] = STAGES) -> Dict[str, Dict[str, int]]:
    return {
        stage: {
            OUTCOME_DONE: 0,
            OUTCOME_SKIPPED: 0,
            OUTCOME_FAILED: 0,
            OUTCOME_BLOCKED: 0,
        }
        for stage in stages
    }


def summarize_companies(
    companies: Sequence[Mapping[str, Any]],
    stages: Sequence[str] = STAGES,
) -> Dict[str, Dict[str, int]]:
    summary = empty_summary(stages)
    for company in companies:
        stage_map = company.get("stages") or {}
        for stage in stages:
            outcome = stage_map.get(stage, OUTCOME_SKIPPED)
            if outcome not in summary[stage]:
                outcome = OUTCOME_SKIPPED
            summary[stage][outcome] += 1
    return summary


def write_report(path: Optional[str], report: Mapping[str, Any]) -> Optional[str]:
    if not path:
        return None
    abs_path = os.path.abspath(path)
    parent = os.path.dirname(abs_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(abs_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return abs_path
