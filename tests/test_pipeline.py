"""Unit tests for Internship Task 7: pipeline model, gates, adapters and orchestrator."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest import mock

import pytest

import pipeline
import run_pipeline
from pipeline import (
    OUTCOME_BLOCKED,
    OUTCOME_DONE,
    OUTCOME_FAILED,
    OUTCOME_SKIPPED,
    StageResult,
    address_complete,
    build_full_plan,
    build_plan,
    is_due,
    is_enrich_due,
    is_link_due,
    is_record_due,
    make_watch_url,
    plan_stage,
    plan_stages,
    select_stages,
    state_is_terminal,
    summarize_companies,
)
from run_pipeline import (
    EnrichAdapter,
    LinkAdapter,
    PipelineConfig,
    RecordAdapter,
    run_pipeline as execute_pipeline,
)


BASE = "http://localhost:8000"


@pytest.fixture(autouse=True)
def base_env(monkeypatch):
    monkeypatch.setenv("VIDEO_BASE_URL", BASE)


# ---------------------------------------------------------------------------
# Pure gates
# ---------------------------------------------------------------------------


def _complete_row(**overrides):
    row = {
        "id": 1,
        "company_name": "ACME GmbH",
        "status": 0,
        "postcode": "10115",
        "city": "Berlin",
        "street": "Musterstraße",
        "house_no": "12",
        "video_url": None,
        "link_token": None,
    }
    row.update(overrides)
    return row


def test_address_complete_and_enrich_gate():
    complete = _complete_row()
    assert address_complete(complete) is True
    assert is_enrich_due(complete) is False

    for col in ("postcode", "city", "street", "house_no"):
        assert address_complete({**complete, col: ""}) is False
        assert address_complete({**complete, col: "   "}) is False
        assert address_complete({**complete, col: None}) is False
        assert is_enrich_due({**complete, col: ""}) is True

    assert is_enrich_due({**complete, "status": None}) is True
    assert is_enrich_due({**complete, "status": 4}) is True
    assert is_enrich_due({**complete, "status": 5}) is True
    assert is_enrich_due({**complete, "status": 1}) is True


def test_record_and_link_gates():
    row = _complete_row(video_url="http://localhost:8000/media/ACME.webm")
    assert is_due("enrich", row) is False
    assert is_due("record", row) is False
    assert is_due("link", row) is True
    assert is_record_due(row) is False
    assert is_link_due(row) is True

    no_video = _complete_row()
    assert is_record_due(no_video) is True
    assert is_record_due({**no_video, "video_url": "  "}) is True
    assert is_link_due(no_video) is False

    with_token = {**row, "link_token": "abc"}
    assert is_link_due(with_token) is False

    with pytest.raises(ValueError):
        is_due("bogus", row)


# ---------------------------------------------------------------------------
# Pure planning
# ---------------------------------------------------------------------------


def test_plan_incomplete_company_runs_all_three_stages():
    raw = _complete_row(postcode="", city="", street="", house_no=None)
    assert plan_stages(raw) == ["enrich", "record", "link"]


def test_plan_complete_address_no_video_runs_only_record_and_link():
    row = _complete_row()
    plans = build_plan(row)
    assert [p.stage for p in plans if p.action == "run"] == ["record", "link"]
    enrich_plan = next(p for p in plans if p.stage == "enrich")
    assert enrich_plan.action == "skip"
    assert enrich_plan.reason == "already_satisfied"


def test_plan_existing_video_and_link_is_skipped_entirely():
    row = _complete_row(
        video_url="http://localhost:8000/media/ACME.webm",
        link_token="a" * 64,
    )
    assert plan_stages(row) == []
    full = build_full_plan(row)
    assert {p.stage: p.action for p in full} == {"enrich": "skip", "record": "skip", "link": "skip"}


def test_plan_video_without_token_runs_only_link():
    row = _complete_row(video_url="http://localhost:8000/media/ACME.webm")
    assert plan_stages(row) == ["link"]


def test_plan_no_website_status_skips_enrich_and_record():
    raw = _complete_row(status=5, postcode="", city="", street="", house_no="")
    assert plan_stages(raw) == []
    full = {p.stage: p for p in build_full_plan(raw)}
    assert full["enrich"].reason == "no_website"
    assert full["record"].reason == "no_website"

    # A company with an already existing video can still mint its link.
    with_video = _complete_row(status=5, video_url="http://localhost:8000/media/ACME.webm")
    assert plan_stages(with_video) == ["link"]


def test_plan_state_terminal_skip_and_blocked_resume():
    raw = _complete_row(postcode="", city="", street="", house_no="")
    # enrich done is terminal -> dropped even though its gate is still due
    states = [{"stage": "enrich", "status": "done", "detail": {}}]
    assert plan_stages(raw, states) == ["record", "link"]

    # a skipped(blocked) downstream stage is NOT terminal — resume re-plans it
    state_row = {"stage": "record", "status": "skipped", "detail": {"reason": "blocked", "predecessor": "enrich"}}
    assert state_is_terminal(state_row) is False
    assert plan_stages(_complete_row(), [state_row]) == ["record", "link"]

    # already-satisfied skipped is terminal
    satisfied = {"stage": "record", "status": "skipped", "detail": {"reason": "already_satisfied"}}
    assert state_is_terminal(satisfied) is True
    with_video = _complete_row(video_url="http://localhost:8000/media/ACME.webm")
    assert plan_stages(with_video, [satisfied]) == ["link"]


def test_plan_force_and_force_stage():
    row = _complete_row(
        video_url="http://localhost:8000/media/ACME.webm",
        link_token="a" * 64,
    )
    states = {
        "enrich": {"status": "done", "detail": {}},
        "record": {"status": "done", "detail": {}},
        "link": {"status": "done", "detail": {}},
    }
    assert plan_stages(row, states, force=True) == ["enrich", "record", "link"]
    assert plan_stages(row, states, force_stage="record") == ["record"]
    assert plan_stages(row, states, force_stage="link") == ["link"]


def test_plan_stages_filter_and_from_stage_ordering():
    raw = _complete_row(postcode="")
    assert select_stages("link,enrich") == ["enrich", "link"]
    assert select_stages(None, "record") == ["record", "link"]
    assert plan_stages(raw, stages="link,enrich") == ["enrich"]  # link needs video/record
    assert plan_stages(raw, from_stage="record") == ["record", "link"]

    with_video = _complete_row(video_url="http://localhost:8000/media/ACME.webm")
    assert plan_stages(with_video, stages="link,enrich") == ["link"]

    with pytest.raises(ValueError):
        select_stages("bogus")
    with pytest.raises(ValueError):
        select_stages(None, "bogus")
    with pytest.raises(ValueError):
        select_stages("enrich", "record")


def test_plan_stage_accepts_plain_state_values():
    row = _complete_row(video_url="http://localhost:8000/media/A.webm")
    assert plan_stage("link", row, "done").reason == "already_done"
    assert plan_stage("link", row, {"status": "failed"}).action == "run"
    assert plan_stage("link", row, "skipped").reason == "already_skipped"


def test_report_helpers():
    rows = [
        {"company_name": "A", "stages": {"enrich": "done", "record": "blocked", "link": "blocked"}},
        {"company_name": "B", "stages": {"enrich": "skipped", "record": "failed", "link": "done"}},
    ]
    summary = summarize_companies(rows)
    assert summary["enrich"] == {"done": 1, "skipped": 1, "failed": 0, "blocked": 0}
    assert summary["record"] == {"done": 0, "skipped": 0, "failed": 1, "blocked": 1}
    assert summary["link"] == {"done": 1, "skipped": 0, "failed": 0, "blocked": 1}
    assert make_watch_url("abc", "http://h:8000/") == "http://h:8000/watch?id=abc"
    assert make_watch_url(None) is None


# ---------------------------------------------------------------------------
# Fake DB + adapters for orchestrator tests
# ---------------------------------------------------------------------------


class FakeDatabase:
    def __init__(self):
        self.lock = threading.RLock()
        self.companies = {}
        self.states = {}
        self.runs = {}
        self.next_run_id = 1
        self.ensure_schema_calls = 0
        self.state_writes = []
        self.open_run_calls = 0

    def add_company(
        self,
        cid,
        name,
        *,
        status=0,
        postcode="10115",
        city="Berlin",
        street="Musterstraße",
        house_no="12",
        video_url=None,
        link_token=None,
    ):
        with self.lock:
            self.companies[cid] = {
                "id": cid,
                "company_name": name,
                "status": status,
                "postcode": postcode,
                "city": city,
                "street": street,
                "house_no": house_no,
                "video_url": video_url,
                "link_token": link_token,
            }

    def update_company(self, cid, **fields):
        with self.lock:
            self.companies[cid].update(fields)

    def set_address(self, cid, status=0):
        self.update_company(
            cid,
            status=status,
            postcode="10115",
            city="Berlin",
            street="Musterstraße",
            house_no="12",
        )

    def set_video(self, cid, url=None):
        self.update_company(cid, video_url=url or f"http://localhost:8000/media/Company_{cid}.webm")

    def set_token(self, cid, token=None):
        self.update_company(cid, link_token=token or f"{cid:064x}")

    def ensure_schema(self):
        with self.lock:
            self.ensure_schema_calls += 1

    def select_candidates(self, company=None, limit=None):
        with self.lock:
            rows = [copy.deepcopy(self.companies[cid]) for cid in sorted(self.companies)]
        if company:
            rows = [r for r in rows if r["company_name"] == company]
        if limit:
            rows = rows[:limit]
        return rows

    def fetch_company(self, company_id):
        with self.lock:
            row = self.companies.get(company_id)
            return copy.deepcopy(row) if row else None

    def load_states(self, company_id):
        with self.lock:
            return copy.deepcopy(self.states.get(company_id, {}))

    def upsert_state(self, company_id, stage, status, *, error=None, detail=None, finished=True):
        with self.lock:
            current = self.states.setdefault(company_id, {}).get(stage, {})
            if status == "running":
                current = {"status": status, "detail": copy.deepcopy(dict(detail or {})), "error": error}
            else:
                current.update({
                    "status": status,
                    "detail": copy.deepcopy(dict(detail or {})),
                    "error": error,
                    "finished": bool(finished),
                })
            self.states[company_id][stage] = current
            self.state_writes.append((company_id, stage, status, copy.deepcopy(dict(detail or {}))))

    def delete_states(self, company_id, stages):
        with self.lock:
            for stage in stages:
                self.states.get(company_id, {}).pop(stage, None)

    def open_run(self, total):
        with self.lock:
            self.open_run_calls += 1
            run_id = self.next_run_id
            self.next_run_id += 1
            self.runs[run_id] = {"id": run_id, "status": "running", "total": total, "summary": None}
            return run_id

    def close_run(self, run_id, status, total, summary):
        with self.lock:
            self.runs[run_id].update({
                "status": status,
                "total": total,
                "summary": copy.deepcopy(dict(summary)),
                "finished": True,
            })


class FakeAdapter:
    def __init__(self, stage, behavior=None):
        self.stage = stage
        self.behavior = behavior
        self.calls = []
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0

    def run(self, company):
        with self.lock:
            self.calls.append((company["id"], company["company_name"]))
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if self.behavior:
                return self.behavior(company)
            return StageResult(self.stage, "done", f"{self.stage} ok", {})
        finally:
            with self.lock:
                self.active -= 1


def default_adapters(db, *, enrich=None, record=None, link=None):
    def do_enrich(company):
        if enrich:
            return enrich(company)
        row = db.fetch_company(company["id"])
        if not address_complete(row):
            db.set_address(company["id"], status=0)
        return StageResult("enrich", "done", "address complete", {})

    def do_record(company):
        if record:
            return record(company)
        db.set_video(company["id"])
        return StageResult("record", "done", "video uploaded", {})

    def do_link(company):
        if link:
            return link(company)
        db.set_token(company["id"])
        return StageResult("link", "done", "link ready", {})

    return {
        "enrich": FakeAdapter("enrich", do_enrich),
        "record": FakeAdapter("record", do_record),
        "link": FakeAdapter("link", do_link),
    }


def _run(db, adapters, tmp_path, **config_kwargs):
    config = PipelineConfig(output=str(tmp_path / "pipeline_report.json"), **config_kwargs)
    sleeps = []
    report = execute_pipeline(config, db=db, adapters=adapters, sleep_fn=sleeps.append)
    return report, sleeps


# ---------------------------------------------------------------------------
# Orchestrator: happy path / idempotency / report
# ---------------------------------------------------------------------------


def test_pipeline_happy_path_persists_state_and_report(tmp_path):
    db = FakeDatabase()
    db.add_company(1, "Raw GmbH", postcode="", city="", street="", house_no="", status=None)
    adapters = default_adapters(db)

    report, _ = _run(db, adapters, tmp_path)

    assert report["run_id"] == 1
    assert report["status"] == "completed"
    assert report["total"] == 1
    assert report["summary"]["enrich"][OUTCOME_DONE] == 1
    assert report["summary"]["record"][OUTCOME_DONE] == 1
    assert report["summary"]["link"][OUTCOME_DONE] == 1

    entry = report["companies"][0]
    assert entry["company_name"] == "Raw GmbH"
    assert entry["stages"] == {"enrich": "done", "record": "done", "link": "done"}
    assert entry["video_url"] == "http://localhost:8000/media/Company_1.webm"
    token = f"{1:064x}"
    assert entry["watch_url"] == f"{BASE}/watch?id={token}"
    assert "error" not in entry

    assert [c[0] for c in adapters["enrich"].calls] == [1]
    assert [c[0] for c in adapters["record"].calls] == [1]
    assert [c[0] for c in adapters["link"].calls] == [1]
    assert db.states[1]["enrich"]["status"] == "done"
    assert db.states[1]["record"]["status"] == "done"
    assert db.states[1]["link"]["status"] == "done"

    saved = json.loads((tmp_path / "pipeline_report.json").read_text(encoding="utf-8"))
    assert saved == report
    run_row = db.runs[1]
    assert run_row["status"] == "completed"
    assert run_row["summary"] == report["summary"]
    assert db.ensure_schema_calls == 1


def test_pipeline_is_idempotent_on_rerun(tmp_path):
    db = FakeDatabase()
    db.add_company(1, "Raw GmbH", postcode="", city="", street="", house_no="")
    adapters = default_adapters(db)
    first, _ = _run(db, adapters, tmp_path)
    assert first["summary"]["enrich"]["done"] == 1

    for adapter in adapters.values():
        adapter.calls.clear()
    writes_before = len(db.state_writes)

    second, _ = _run(db, adapters, tmp_path)

    assert adapters["enrich"].calls == []
    assert adapters["record"].calls == []
    assert adapters["link"].calls == []
    assert len(db.state_writes) == writes_before  # terminal states untouched
    assert second["run_id"] == 2
    assert second["status"] == "completed"
    for stage in pipeline.STAGES:
        assert second["summary"][stage][OUTCOME_SKIPPED] == 1
        assert second["summary"][stage][OUTCOME_DONE] == 0
    assert second["companies"][0]["stages"] == {"enrich": "skipped", "record": "skipped", "link": "skipped"}
    # Existing video/link remain visible in the report.
    assert second["companies"][0]["watch_url"] == f"{BASE}/watch?id={1:064x}"


def test_pipeline_company_with_video_and_token_skipped_entirely(tmp_path):
    db = FakeDatabase()
    db.add_company(5, "Done GmbH", video_url="http://x/media/a.webm", link_token="b" * 64)
    adapters = default_adapters(db)
    report, _ = _run(db, adapters, tmp_path)
    for adapter in adapters.values():
        assert adapter.calls == []
    assert report["companies"][0]["stages"] == {"enrich": "skipped", "record": "skipped", "link": "skipped"}
    assert report["companies"][0]["watch_url"] == f"{BASE}/watch?id={'b' * 64}"


# ---------------------------------------------------------------------------
# Fault tolerance, blocked, retries, stop-on-first, resume
# ---------------------------------------------------------------------------


def test_failure_blocks_downstream_and_batch_continues_then_resumes(tmp_path):
    db = FakeDatabase()
    db.add_company(1, "Broken GmbH", postcode="", city="", street="", house_no="")
    db.add_company(2, "Good GmbH")

    fail_broken = {"value": True}

    def enrich_behavior(company):
        if company["id"] == 1:
            db.update_company(1, status=4)
            if fail_broken["value"]:
                return StageResult("enrich", "failed", "DeepSeek API 500", {"retryable": False})
            db.set_address(1, status=0)
            return StageResult("enrich", "done", "address complete", {})
        return StageResult("enrich", "done", "address complete", {})

    adapters = default_adapters(db, enrich=enrich_behavior)
    report, sleeps = _run(db, adapters, tmp_path, retries=3)

    assert sleeps == []  # non-retryable failure was not retried
    assert [c[0] for c in adapters["enrich"].calls] == [1]  # good company was already enriched
    assert [c[0] for c in adapters["record"].calls] == [2]
    assert [c[0] for c in adapters["link"].calls] == [2]

    broken = report["companies"][0]
    assert broken["company_name"] == "Broken GmbH"
    assert broken["stages"] == {"enrich": "failed", "record": "blocked", "link": "blocked"}
    assert "DeepSeek API 500" in broken["error"]
    good = report["companies"][1]
    assert good["stages"] == {"enrich": "skipped", "record": "done", "link": "done"}

    assert report["summary"]["enrich"] == {"done": 0, "skipped": 1, "failed": 1, "blocked": 0}
    assert report["summary"]["record"] == {"done": 1, "skipped": 0, "failed": 0, "blocked": 1}
    assert report["summary"]["link"] == {"done": 1, "skipped": 0, "failed": 0, "blocked": 1}
    assert report["status"] == "completed"

    assert db.states[1]["enrich"]["status"] == "failed"
    assert db.states[1]["record"]["status"] == "skipped"
    assert db.states[1]["record"]["detail"]["reason"] == "blocked"
    assert db.states[1]["link"]["detail"]["predecessor"] == "enrich"

    # Resume after fixing the transient upstream failure: blocked stages re-plan.
    fail_broken["value"] = False
    for adapter in adapters.values():
        adapter.calls.clear()
    report2, _ = _run(db, adapters, tmp_path, retries=1)

    assert [c[0] for c in adapters["enrich"].calls] == [1]
    assert [c[0] for c in adapters["record"].calls] == [1]
    assert [c[0] for c in adapters["link"].calls] == [1]
    assert report2["companies"][0]["stages"] == {"enrich": "done", "record": "done", "link": "done"}
    assert report2["companies"][1]["stages"] == {"enrich": "skipped", "record": "skipped", "link": "skipped"}
    assert db.states[1]["record"]["status"] == "done"
    assert db.states[1]["link"]["status"] == "done"


def test_transient_failure_retries_with_backoff(tmp_path):
    db = FakeDatabase()
    db.add_company(1, "Flaky GmbH", postcode="", city="", street="", house_no="")
    attempts = {"n": 0}

    def enrich_behavior(company):
        attempts["n"] += 1
        if attempts["n"] < 3:
            db.update_company(1, status=4)
            return StageResult("enrich", "failed", "HTTP 503", {"retryable": True})
        db.set_address(1, status=0)
        return StageResult("enrich", "done", "address complete", {})

    adapters = default_adapters(db, enrich=enrich_behavior)
    report, sleeps = _run(db, adapters, tmp_path, retries=2)

    assert attempts["n"] == 3
    assert sleeps == [2.0, 4.0]
    assert report["companies"][0]["stages"] == {"enrich": "done", "record": "done", "link": "done"}
    assert db.states[1]["enrich"]["status"] == "done"


def test_permanent_failure_not_retried_even_with_retries(tmp_path):
    db = FakeDatabase()
    db.add_company(1, "Permanent GmbH", postcode="", city="", street="", house_no="")

    def enrich_behavior(company):
        db.update_company(1, status=1)
        return StageResult("enrich", "failed", "no impressum", {"retryable": False})

    adapters = default_adapters(db, enrich=enrich_behavior)
    report, sleeps = _run(db, adapters, tmp_path, retries=5)
    assert len(adapters["enrich"].calls) == 1
    assert sleeps == []
    assert report["companies"][0]["stages"]["enrich"] == "failed"


def test_adapter_exception_is_isolated(tmp_path):
    db = FakeDatabase()
    db.add_company(1, "Explodes GmbH", postcode="", city="", street="", house_no="")
    db.add_company(2, "Fine GmbH")

    def enrich_behavior(company):
        if company["id"] == 1:
            raise RuntimeError("boom")
        return StageResult("enrich", "done", "ok", {})

    adapters = default_adapters(db, enrich=enrich_behavior)
    report, _ = _run(db, adapters, tmp_path, retries=0)

    assert report["companies"][0]["stages"] == {"enrich": "failed", "record": "blocked", "link": "blocked"}
    assert "boom" in report["companies"][0]["error"]
    assert report["companies"][1]["stages"] == {"enrich": "skipped", "record": "done", "link": "done"}
    assert [c[0] for c in adapters["record"].calls] == [2]


def test_stop_on_first_aborts_run_and_does_not_process_later_companies(tmp_path):
    db = FakeDatabase()
    db.add_company(1, "First Bad GmbH", postcode="", city="", street="", house_no="")
    db.add_company(2, "Second Fine GmbH", postcode="", city="", street="", house_no="")

    def enrich_behavior(company):
        if company["id"] == 1:
            db.update_company(1, status=4)
            return StageResult("enrich", "failed", "hard failure", {"retryable": False})
        db.set_address(2)
        return StageResult("enrich", "done", "ok", {})

    adapters = default_adapters(db, enrich=enrich_behavior)
    report, _ = _run(db, adapters, tmp_path, stop_on_first=True, retries=0)

    assert report["status"] == "aborted"
    assert db.runs[report["run_id"]]["status"] == "aborted"
    assert report["companies"][0]["stages"] == {"enrich": "failed", "record": "skipped", "link": "skipped"}
    assert report["companies"][1]["stages"] == {"enrich": "skipped", "record": "skipped", "link": "skipped"}
    assert [c[0] for c in adapters["enrich"].calls] == [1]
    assert adapters["record"].calls == []
    assert adapters["link"].calls == []
    assert 2 not in db.states  # untouched, so the next run resumes it


# ---------------------------------------------------------------------------
# Force / force-stage
# ---------------------------------------------------------------------------


def test_force_reruns_every_stage(tmp_path):
    db = FakeDatabase()
    db.add_company(
        1,
        "Done GmbH",
        video_url="http://localhost:8000/media/old.webm",
        link_token="old" + "a" * 61,
    )
    adapters = default_adapters(
        db,
        record=lambda c: (db.set_video(1, "http://localhost:8000/media/new.webm"), StageResult("record", "done", "re-recorded", {}))[1],
    )
    report, _ = _run(db, adapters, tmp_path, force=True)
    assert len(adapters["enrich"].calls) == 1
    assert len(adapters["record"].calls) == 1
    assert len(adapters["link"].calls) == 1
    assert report["companies"][0]["stages"] == {"enrich": "done", "record": "done", "link": "done"}
    assert report["companies"][0]["video_url"].endswith("/media/new.webm")


def test_force_stage_runs_only_named_stage_and_invalidates_dependents(tmp_path):
    db = FakeDatabase()
    db.add_company(
        1,
        "Done GmbH",
        video_url="http://localhost:8000/media/old.webm",
        link_token="a" * 64,
    )
    db.states[1] = {
        "enrich": {"status": "done", "detail": {}},
        "record": {"status": "done", "detail": {}},
        "link": {"status": "done", "detail": {}},
    }
    adapters = default_adapters(
        db,
        record=lambda c: (db.set_video(1, "http://localhost:8000/media/new.webm"), StageResult("record", "done", "re-recorded", {}))[1],
    )
    report, _ = _run(db, adapters, tmp_path, force_stage="record")

    assert adapters["enrich"].calls == []
    assert len(adapters["record"].calls) == 1
    assert adapters["link"].calls == []
    assert report["companies"][0]["stages"] == {"enrich": "skipped", "record": "done", "link": "skipped"}
    # record produced a new video_url -> dependent link state is invalidated for the next run
    assert "link" not in db.states[1]
    assert db.states[1]["record"]["status"] == "done"


# ---------------------------------------------------------------------------
# Dry run
# ---------------------------------------------------------------------------


def test_dry_run_is_side_effect_free_and_prints_plan(tmp_path, capsys):
    db = FakeDatabase()
    db.add_company(1, "Incomplete GmbH", postcode="", city="", street="", house_no="")
    db.add_company(2, "Ready GmbH", video_url="http://x/media/r.webm")
    db.add_company(3, "Finished GmbH", video_url="http://x/media/f.webm", link_token="c" * 64)
    # Existing terminal state for company 1 enrich should be respected in plan.
    db.states[1] = {"enrich": {"status": "done", "detail": {}}}
    adapters = default_adapters(db)
    report, _ = _run(db, adapters, tmp_path, dry_run=True)

    assert report["status"] == "dry_run"
    assert report["run_id"] is None
    assert db.ensure_schema_calls == 0
    assert db.open_run_calls == 0
    assert db.state_writes == []
    assert db.runs == {}
    assert all(adapter.calls == [] for adapter in adapters.values())

    plans = {c["company_name"]: c["stages"] for c in report["companies"]}
    assert plans["Incomplete GmbH"] == {"enrich": "skipped", "record": "run", "link": "run"}
    assert plans["Ready GmbH"] == {"enrich": "skipped", "record": "skipped", "link": "run"}
    assert plans["Finished GmbH"] == {"enrich": "skipped", "record": "skipped", "link": "skipped"}
    assert report["summary"]["enrich"]["run"] == 0
    assert report["summary"]["record"]["run"] == 1
    assert report["summary"]["link"]["run"] == 2
    out = capsys.readouterr().out
    assert "[dry-run]" in out
    assert "Incomplete GmbH" in out and "Ready GmbH" in out
    assert (tmp_path / "pipeline_report.json").exists()

    # And an actual dry-run against the fake DB must not even create tables.
    assert db.states[1]["enrich"]["status"] == "done"


# ---------------------------------------------------------------------------
# Ordering / parallelism
# ---------------------------------------------------------------------------


def test_enrich_runs_in_parallel_but_record_and_link_stay_serial(tmp_path):
    db = FakeDatabase()
    for cid in range(1, 5):
        db.add_company(cid, f"Company {cid}", postcode="", city="", street="", house_no="")

    state = {
        "enrich_active": 0,
        "enrich_max": 0,
        "record_active": 0,
        "record_max": 0,
        "link_active": 0,
        "link_max": 0,
    }
    lock = threading.Lock()

    def enrich_behavior(company):
        with lock:
            state["enrich_active"] += 1
            state["enrich_max"] = max(state["enrich_max"], state["enrich_active"])
        time.sleep(0.08)
        with lock:
            state["enrich_active"] -= 1
        db.set_address(company["id"])
        return StageResult("enrich", "done", "ok", {})

    def record_behavior(company):
        with lock:
            state["record_active"] += 1
            state["record_max"] = max(state["record_max"], state["record_active"])
        time.sleep(0.02)
        with lock:
            state["record_active"] -= 1
        db.set_video(company["id"])
        return StageResult("record", "done", "ok", {})

    def link_behavior(company):
        with lock:
            state["link_active"] += 1
            state["link_max"] = max(state["link_max"], state["link_active"])
        time.sleep(0.01)
        with lock:
            state["link_active"] -= 1
        db.set_token(company["id"])
        return StageResult("link", "done", "ok", {})

    adapters = default_adapters(db, enrich=enrich_behavior, record=record_behavior, link=link_behavior)
    report, _ = _run(db, adapters, tmp_path, workers=3)

    assert report["status"] == "completed"
    assert len(adapters["enrich"].calls) == 4
    assert len(adapters["record"].calls) == 4
    assert len(adapters["link"].calls) == 4
    assert state["enrich_max"] >= 2, "enrich stage should run in parallel with --workers"
    assert state["record_max"] == 1, "record stage must stay strictly serial"
    assert state["link_max"] == 1, "link stage must stay strictly serial"


def test_record_does_not_wait_for_another_companys_enrich(tmp_path):
    db = FakeDatabase()
    db.add_company(1, "Slow Enrich GmbH", postcode="", city="", street="", house_no="")
    db.add_company(2, "Fast Record GmbH")  # complete address -> record immediately

    flags = {"slow_enrich_active": False, "record_ran_during_enrich": False}
    lock = threading.Lock()

    def enrich_behavior(company):
        with lock:
            flags["slow_enrich_active"] = True
        time.sleep(0.15)
        db.set_address(company["id"])
        with lock:
            flags["slow_enrich_active"] = False
        return StageResult("enrich", "done", "ok", {})

    def record_behavior(company):
        with lock:
            if flags["slow_enrich_active"]:
                flags["record_ran_during_enrich"] = True
        time.sleep(0.02)
        db.set_video(company["id"])
        return StageResult("record", "done", "ok", {})

    adapters = default_adapters(db, enrich=enrich_behavior, record=record_behavior)
    report, _ = _run(db, adapters, tmp_path, workers=2)

    assert report["status"] == "completed"
    assert flags["record_ran_during_enrich"] is True
    assert [c[0] for c in adapters["enrich"].calls] == [1]
    assert sorted(c[0] for c in adapters["record"].calls) == [1, 2]


# ---------------------------------------------------------------------------
# Real adapters: verify DB outcome, not subprocess exit code
# ---------------------------------------------------------------------------


def test_enrich_adapter_reuses_tool_and_verifies_db():
    db = FakeDatabase()
    db.add_company(1, "ACME GmbH", postcode="", city="", street="", house_no="", status=None)
    seen = []

    def runner(cmd):
        seen.append(list(cmd))
        # Simulate enrich_companies.py writing the parsed address.
        db.set_address(1, status=0)

    adapter = EnrichAdapter(db, runner=runner)
    result = adapter.run(db.fetch_company(1))
    assert result.status == "done"
    assert result.stage == "enrich"
    assert seen and str(Path(seen[0][1]).name) == "enrich_companies.py"
    assert "--company" in seen[0] and "ACME GmbH" in seen[0]

    seen.clear()
    forced = EnrichAdapter(db, runner=runner, force=True)
    forced.run(db.fetch_company(1))
    assert "--force" in seen[0]


def test_enrich_adapter_checks_db_even_when_subprocess_raises_or_succeeds():
    db = FakeDatabase()
    db.add_company(1, "ACME GmbH", postcode="", city="", street="", house_no="", status=None)

    def crashing_runner(cmd):
        db.set_address(1, status=0)  # DB says success despite non-zero exit
        raise subprocess.CalledProcessError(1, cmd, stderr="warnings only")

    result = EnrichAdapter(db, runner=crashing_runner).run(db.fetch_company(1))
    assert result.status == "done"

    db2 = FakeDatabase()
    db2.add_company(1, "Broken GmbH", postcode="", city="", street="", house_no="", status=4)
    result2 = EnrichAdapter(db2, runner=lambda cmd: None).run(db2.fetch_company(1))
    assert result2.status == "failed"
    assert result2.detail["retryable"] is True
    assert "ERROR" in result2.message

    db3 = FakeDatabase()
    db3.add_company(1, "No Web GmbH", postcode="", city="", street="", house_no="", status=5)
    result3 = EnrichAdapter(db3, runner=lambda cmd: None).run(db3.fetch_company(1))
    assert result3.status == "failed"
    assert result3.detail["retryable"] is False


def test_record_adapter_reuses_tool_and_verifies_video_row():
    db = FakeDatabase()
    db.add_company(1, "ACME GmbH")
    seen = []

    def runner(cmd):
        seen.append(list(cmd))
        db.set_video(1)

    result = RecordAdapter(db, runner=runner).run(db.fetch_company(1))
    assert result.status == "done"
    assert result.detail["video_url"].endswith("Company_1.webm")
    assert seen and str(Path(seen[0][1]).name) == "capture_address_video.py"
    assert "--company" in seen[0] and "ACME GmbH" in seen[0]

    # Exit 0 but no DB video -> failure (status 4 is retryable; status 3 is not).
    db2 = FakeDatabase()
    db2.add_company(1, "Broken GmbH", status=4)
    failed_retryable = RecordAdapter(db2, runner=lambda cmd: None).run(db2.fetch_company(1))
    assert failed_retryable.status == "failed"
    assert failed_retryable.detail["retryable"] is True

    db3 = FakeDatabase()
    db3.add_company(1, "Incomplete GmbH", status=3)
    failed_permanent = RecordAdapter(db3, runner=lambda cmd: None).run(db3.fetch_company(1))
    assert failed_permanent.status == "failed"
    assert failed_permanent.detail["retryable"] is False

    # Subprocess crash but DB already has the video -> verified done.
    db4 = FakeDatabase()
    db4.add_company(1, "ACME GmbH")

    def crash_after_ok(cmd):
        db4.set_video(1, "http://x/verified.webm")
        raise RuntimeError("child crashed after upload")

    ok = RecordAdapter(db4, runner=crash_after_ok).run(db4.fetch_company(1))
    assert ok.status == "done"
    assert ok.detail["video_url"].endswith("verified.webm")


def test_link_adapter_reuses_tool_and_verifies_token():
    db = FakeDatabase()
    db.add_company(1, "ACME GmbH", video_url="http://x/media/a.webm")
    seen = []

    def runner(cmd):
        seen.append(list(cmd))
        db.set_token(1, "f" * 64)

    adapter = LinkAdapter(db, runner=runner, base_url="http://example.test/")
    result = adapter.run(db.fetch_company(1))
    assert result.status == "done"
    assert result.detail["watch_url"] == f"http://example.test/watch?id={'f' * 64}"
    cmd = seen[0]
    assert str(Path(cmd[1]).name) == "make_video_links.py"
    assert "--company" in cmd and "ACME GmbH" in cmd
    assert "--base-url" in cmd and "http://example.test" in cmd
    assert "--force" not in cmd

    seen.clear()
    LinkAdapter(db, runner=runner, base_url="http://example.test", force=True).run(db.fetch_company(1))
    assert "--force" in seen[0]

    db2 = FakeDatabase()
    db2.add_company(1, "No Link GmbH")
    failed = LinkAdapter(db2, runner=lambda cmd: None).run(db2.fetch_company(1))
    assert failed.status == "failed"
    assert failed.detail["retryable"] is False


# ---------------------------------------------------------------------------
# CLI / environment / schema
# ---------------------------------------------------------------------------


def test_parse_args_loads_env_file_before_defaults(tmp_path):
    env_file = tmp_path / "test.env"
    env_file.write_text(
        "\n".join([
            "PIPELINE_COMPANY=Env GmbH",
            "PIPELINE_LIMIT=7",
            "PIPELINE_STAGES=enrich,link",
            "PIPELINE_FROM_STAGE=link",
            "PIPELINE_FORCE=true",
            "PIPELINE_FORCE_STAGE=link",
            "PIPELINE_RETRIES=4",
            "PIPELINE_STOP_ON_FIRST=1",
            "PIPELINE_WORKERS=3",
            "PIPELINE_DRY_RUN=yes",
            "PIPELINE_OUTPUT=data/custom_report.json",
        ]),
        encoding="utf-8",
    )
    with mock.patch.dict(os.environ, {}, clear=False):
        for key in list(os.environ):
            if key.startswith("PIPELINE_"):
                os.environ.pop(key, None)
        cfg = run_pipeline.parse_args(["--env-file", str(env_file)])
        assert cfg.company == "Env GmbH"
        assert cfg.limit == 7
        assert cfg.stages == "enrich,link"
        assert cfg.from_stage == "link"
        assert cfg.force is True
        assert cfg.force_stage == "link"
        assert cfg.retries == 4
        assert cfg.stop_on_first is True
        assert cfg.workers == 3
        assert cfg.dry_run is True
        assert cfg.output == "data/custom_report.json"
        assert cfg.env_file == str(env_file)

        # CLI flags override env defaults.
        cfg2 = run_pipeline.parse_args([
            "--env-file", str(env_file), "--workers", "1", "--retries", "0", "--company", "CLI GmbH",
        ])
        assert cfg2.workers == 1
        assert cfg2.retries == 0
        assert cfg2.company == "CLI GmbH"


def test_parse_args_validation_errors(tmp_path):
    env_file = tmp_path / "empty.env"
    env_file.write_text("", encoding="utf-8")
    with mock.patch.dict(os.environ, {}, clear=False):
        for key in list(os.environ):
            if key.startswith("PIPELINE_"):
                os.environ.pop(key, None)
        for bad_args in (
            ["--workers", "0"],
            ["--retries", "-1"],
            ["--limit", "0"],
            ["--stages", "unknown"],
            ["--from-stage", "unknown"],
            ["--force-stage", "unknown"],
        ):
            with pytest.raises(SystemExit) as exc:
                run_pipeline.parse_args(["--env-file", str(env_file), *bad_args])
            assert exc.value.code == 2
        with pytest.raises(SystemExit):
            run_pipeline.parse_args(["--env-file", str(tmp_path / "missing.env")])


def test_schema_file_and_module_define_pipeline_tables():
    project_root = Path(__file__).resolve().parent.parent
    schema_sql = (project_root / "docker" / "schema.sql").read_text(encoding="utf-8")
    for sql in (schema_sql, pipeline.PIPELINE_SCHEMA_SQL):
        assert "CREATE TABLE IF NOT EXISTS pipeline_state" in sql
        assert "CREATE TABLE IF NOT EXISTS pipeline_runs" in sql
        assert "UNIQUE (company_id, stage)" in sql
        assert "ON DELETE CASCADE" in sql
        assert "CHECK (stage IN ('enrich', 'record', 'link'))" in sql
        assert "CHECK (status IN ('pending', 'running', 'done', 'skipped', 'failed'))" in sql
