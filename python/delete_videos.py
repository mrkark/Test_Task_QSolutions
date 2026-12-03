#!/usr/bin/env python3
"""
Partial and full deletion utility for company videos in PostgreSQL (`videos` table).

Supports both direct PostgreSQL operations and remote HTTP API deletion (--server):
  - Partial deletion by exact company name (--company), video ID (--id), or pattern (--pattern)
  - Partial cleanup of only zoomed/processed videos (--only-processed)
  - Full deletion of all company videos (--all)
  - Safe preview (--dry-run), listing (--list), and optional local file cleanup (--delete-files)

Usage:
    python python/delete_videos.py --list
    python python/delete_videos.py --company "nutrimmun GmbH"
    python python/delete_videos.py --pattern "Test" --dry-run
    python python/delete_videos.py --company "ClientCorp" --only-processed --yes
    python python/delete_videos.py --all --delete-files --yes
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

import psycopg2
from dotenv import load_dotenv
from psycopg2.extras import RealDictCursor

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(_PROJECT_ROOT, "config", ".env"))
load_dotenv()

DEFAULT_DB_HOST = os.environ.get("DB_HOST", "localhost")
DEFAULT_DB_PORT = int(os.environ.get("DB_PORT", "5432"))
DEFAULT_DB_NAME = os.environ.get("DB_NAME", "videos")
DEFAULT_DB_USER = os.environ.get("DB_USER", "video_user")
DEFAULT_DB_PASSWORD = os.environ.get("DB_PASSWORD", "video_pass")


def get_connection(
    host: Optional[str] = None,
    port: Optional[int] = None,
    dbname: Optional[str] = None,
    user: Optional[str] = None,
    password: Optional[str] = None,
):
    """Creates a PostgreSQL connection with RealDictCursor."""
    return psycopg2.connect(
        host=host or os.environ.get("DB_HOST", DEFAULT_DB_HOST),
        port=int(port or os.environ.get("DB_PORT", DEFAULT_DB_PORT)),
        dbname=dbname or os.environ.get("DB_NAME", DEFAULT_DB_NAME),
        user=user or os.environ.get("DB_USER", DEFAULT_DB_USER),
        password=password or os.environ.get("DB_PASSWORD", DEFAULT_DB_PASSWORD),
        cursor_factory=RealDictCursor,
    )


def _normalize_like_pattern(pattern: str) -> str:
    """Wraps bare substrings with % for ILIKE matching unless wildcards are already present."""
    stripped = pattern.strip()
    if "%" in stripped or "_" in stripped:
        return stripped
    return f"%{stripped}%"


def _build_where_clause(
    companies: Optional[List[str]] = None,
    ids: Optional[List[int]] = None,
    pattern: Optional[str] = None,
    delete_all: bool = False,
) -> Tuple[str, List[Any]]:
    """Builds a parameterized SQL WHERE clause and parameter list for selecting videos."""
    if delete_all:
        return "", []

    clauses: List[str] = []
    params: List[Any] = []

    if companies:
        cleaned = [c.strip() for c in companies if c and c.strip()]
        if cleaned:
            clauses.append("company_name = ANY(%s)")
            params.append(cleaned)

    if ids:
        clauses.append("id = ANY(%s)")
        params.append([int(i) for i in ids])

    if pattern and pattern.strip():
        clauses.append("company_name ILIKE %s")
        params.append(_normalize_like_pattern(pattern))

    if not clauses:
        raise ValueError("Specify at least one target (--company, --id, --pattern, or --all).")

    return "WHERE " + " OR ".join(clauses), params


def fetch_matching_videos(
    conn,
    companies: Optional[List[str]] = None,
    ids: Optional[List[int]] = None,
    pattern: Optional[str] = None,
    fetch_all: bool = False,
) -> List[Dict[str, Any]]:
    """Fetches rows from `videos` matching the requested filter (or all rows)."""
    where_sql, params = _build_where_clause(
        companies=companies,
        ids=ids,
        pattern=pattern,
        delete_all=fetch_all,
    )
    query = (
        "SELECT id, company_name, file_path, video_url, processed_video_url, sidecar_path, created_at, updated_at "
        f"FROM videos {where_sql} ORDER BY id ASC;"
    )
    with conn.cursor() as cur:
        cur.execute(query, params)
        return [dict(row) for row in cur.fetchall()]


def collect_associated_files(row: Dict[str, Any], only_processed: bool = False) -> List[str]:
    """Returns candidate local file paths associated with a `videos` row."""
    candidates: List[str] = []
    file_path = row.get("file_path") or ""
    sidecar_path = row.get("sidecar_path") or ""

    if file_path:
        base, ext = os.path.splitext(file_path)
        zoomed_path = f"{base}.zoomed{ext or '.webm'}"
        if only_processed:
            candidates.append(zoomed_path)
        else:
            candidates.append(file_path)
            candidates.append(zoomed_path)

    if not only_processed and sidecar_path:
        candidates.append(sidecar_path)

    seen = set()
    unique: List[str] = []
    for path in candidates:
        if path and path not in seen:
            seen.add(path)
            unique.append(path)
    return unique


def _remove_files(paths: List[str]) -> List[str]:
    """Removes existing files from disk and returns the list of deleted paths."""
    removed: List[str] = []
    for path in paths:
        if path and os.path.isfile(path):
            try:
                os.remove(path)
                removed.append(path)
            except OSError as exc:
                print(f"[!] Could not remove file '{path}': {exc}", file=sys.stderr)
    return removed


def delete_videos_in_db(
    conn,
    companies: Optional[List[str]] = None,
    ids: Optional[List[int]] = None,
    pattern: Optional[str] = None,
    delete_all: bool = False,
    only_processed: bool = False,
    delete_files: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Deletes (or clears processed URL on) matching rows from PostgreSQL `videos`."""
    matches = fetch_matching_videos(
        conn,
        companies=companies,
        ids=ids,
        pattern=pattern,
        fetch_all=delete_all,
    )

    if not matches:
        return {
            "matched_count": 0,
            "deleted_count": 0,
            "only_processed": only_processed,
            "dry_run": dry_run,
            "records": [],
            "removed_files": [],
        }

    file_candidates: List[str] = []
    if delete_files:
        for row in matches:
            file_candidates.extend(collect_associated_files(row, only_processed=only_processed))

    if dry_run:
        return {
            "matched_count": len(matches),
            "deleted_count": 0,
            "only_processed": only_processed,
            "dry_run": True,
            "records": matches,
            "removed_files": [p for p in file_candidates if os.path.isfile(p)],
        }

    target_ids = [int(r["id"]) for r in matches]
    with conn.cursor() as cur:
        if only_processed:
            cur.execute(
                """
                UPDATE videos
                SET processed_video_url = NULL, updated_at = NOW()
                WHERE id = ANY(%s)
                RETURNING id, company_name;
                """,
                (target_ids,),
            )
        else:
            cur.execute(
                """
                DELETE FROM videos
                WHERE id = ANY(%s)
                RETURNING id, company_name;
                """,
                (target_ids,),
            )
        affected = [dict(r) for r in cur.fetchall()]
    conn.commit()

    removed_files = _remove_files(file_candidates) if delete_files else []
    return {
        "matched_count": len(matches),
        "deleted_count": len(affected),
        "only_processed": only_processed,
        "dry_run": False,
        "records": affected,
        "removed_files": removed_files,
    }


def delete_videos_via_api(
    server_url: str,
    companies: Optional[List[str]] = None,
    ids: Optional[List[int]] = None,
    pattern: Optional[str] = None,
    delete_all: bool = False,
    only_processed: bool = False,
    delete_files: bool = False,
) -> Dict[str, Any]:
    """Deletes matching videos through the web service REST API (`DELETE /videos`)."""
    import requests

    payload: Dict[str, Any] = {
        "all": bool(delete_all),
        "only_processed": bool(only_processed),
        "delete_files": bool(delete_files),
    }
    if companies:
        payload["company_names"] = [c.strip() for c in companies if c and c.strip()]
    if ids:
        payload["ids"] = [int(i) for i in ids]
    if pattern and pattern.strip():
        payload["pattern"] = pattern.strip()

    url = f"{server_url.rstrip('/')}/videos"
    response = requests.delete(url, json=payload, timeout=30)
    response.raise_for_status()
    return response.json()


def _print_video_table(rows: List[Dict[str, Any]]) -> None:
    if not rows:
        print("[*] No records found in `videos` table.")
        return
    print("=" * 96)
    print(f"{'ID':<5} | {'Company Name':<32} | {'Zoomed':<8} | {'Video URL'}")
    print("=" * 96)
    for row in rows:
        has_zoom = "YES" if row.get("processed_video_url") else "NO"
        print(f"{str(row.get('id', '')):<5} | {str(row.get('company_name', ''))[:32]:<32} | {has_zoom:<8} | {row.get('video_url', '')}")
    print("=" * 96)
    print(f"Total: {len(rows)} record(s)")


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Partially or completely delete company video records from PostgreSQL (`videos` table).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--list", action="store_true", help="List all video records in PostgreSQL and exit")
    parser.add_argument("--company", action="append", default=[], help="Delete video for exact company_name (repeatable)")
    parser.add_argument("--id", type=int, action="append", default=[], dest="ids", help="Delete video by ID (repeatable)")
    parser.add_argument("--pattern", type=str, default=None, help="Delete videos whose company_name matches ILIKE pattern")
    parser.add_argument("--all", action="store_true", dest="delete_all", help="Delete ALL video records from PostgreSQL")
    parser.add_argument(
        "--only-processed",
        action="store_true",
        help="Clear only processed_video_url (zoomed version) instead of deleting the whole video row",
    )
    parser.add_argument(
        "--delete-files",
        action="store_true",
        help="Also remove associated video/sidecar files from disk (or server uploads)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview matching records without deleting anything")
    parser.add_argument("-y", "--yes", action="store_true", help="Skip interactive confirmation prompt")
    parser.add_argument("--server", type=str, default=None, help="Optional web service base URL to delete via HTTP API")
    parser.add_argument("--db-host", type=str, default=None, help="PostgreSQL host")
    parser.add_argument("--db-port", type=int, default=None, help="PostgreSQL port")
    parser.add_argument("--db-name", type=str, default=None, help="PostgreSQL database name")
    parser.add_argument("--db-user", type=str, default=None, help="PostgreSQL username")
    parser.add_argument("--db-password", type=str, default=None, help="PostgreSQL password")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)

    if args.server:
        if args.list:
            import requests
            resp = requests.get(f"{args.server.rstrip('/')}/videos", timeout=15)
            resp.raise_for_status()
            _print_video_table(resp.json())
            return 0

        has_target = bool(args.delete_all or args.company or args.ids or args.pattern)
        if not has_target:
            print("[!] Specify --list, --company, --id, --pattern, or --all.", file=sys.stderr)
            return 2

        if args.dry_run:
            print("[!] --dry-run is only supported in direct PostgreSQL mode (without --server).", file=sys.stderr)
            return 2

        if not args.yes:
            scope = "ALL videos" if args.delete_all else "selected videos"
            answer = input(f"Confirm deletion of {scope} via {args.server}? Type 'yes' to continue: ").strip().lower()
            if answer != "yes":
                print("[*] Cancelled.")
                return 0

        res = delete_videos_via_api(
            server_url=args.server,
            companies=args.company,
            ids=args.ids,
            pattern=args.pattern,
            delete_all=args.delete_all,
            only_processed=args.only_processed,
            delete_files=args.delete_files,
        )
        print(f"[+] API deletion complete: deleted_count={res.get('deleted_count')}, removed_files={len(res.get('removed_files', []))}")
        return 0

    conn = get_connection(
        host=args.db_host,
        port=args.db_port,
        dbname=args.db_name,
        user=args.db_user,
        password=args.db_password,
    )
    try:
        if args.list:
            rows = fetch_matching_videos(conn, fetch_all=True)
            _print_video_table(rows)
            return 0

        has_target = bool(args.delete_all or args.company or args.ids or args.pattern)
        if not has_target:
            print("[!] Specify --list, --company, --id, --pattern, or --all.", file=sys.stderr)
            return 2

        matches = fetch_matching_videos(
            conn,
            companies=args.company,
            ids=args.ids,
            pattern=args.pattern,
            fetch_all=args.delete_all,
        )
        if not matches:
            print("[*] No matching video records found in PostgreSQL.")
            return 0

        print("[*] Matching records:")
        _print_video_table(matches)

        if args.dry_run:
            preview = delete_videos_in_db(
                conn,
                companies=args.company,
                ids=args.ids,
                pattern=args.pattern,
                delete_all=args.delete_all,
                only_processed=args.only_processed,
                delete_files=args.delete_files,
                dry_run=True,
            )
            print(f"[DRY-RUN] Would affect {preview['matched_count']} DB row(s) and {len(preview['removed_files'])} local file(s).")
            return 0

        if not args.yes:
            action = "clear processed_video_url for" if args.only_processed else "DELETE"
            scope = "ALL" if args.delete_all else str(len(matches))
            answer = input(f"Confirm: {action} {scope} video record(s)? Type 'yes' to continue: ").strip().lower()
            if answer != "yes":
                print("[*] Deletion cancelled.")
                return 0

        result = delete_videos_in_db(
            conn,
            companies=args.company,
            ids=args.ids,
            pattern=args.pattern,
            delete_all=args.delete_all,
            only_processed=args.only_processed,
            delete_files=args.delete_files,
            dry_run=False,
        )
        action_label = "Cleared processed_video_url for" if args.only_processed else "Deleted"
        print(f"[+] {action_label} {result['deleted_count']} video record(s) from PostgreSQL.")
        if result["removed_files"]:
            print(f"[+] Removed {len(result['removed_files'])} local file(s):")
            for path in result["removed_files"]:
                print(f"    - {path}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
