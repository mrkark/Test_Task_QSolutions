#!/usr/bin/env python3
"""
Generate, store and print shareable /watch?id=<token> links (Internship Task 6 §4).

For every company that has an uploaded video (companies JOIN videos), compute an
opaque HMAC-SHA256 token from the internal company id and VIDEO_LINK_SECRET, store
it in companies.link_token, and print the public player URL. Re-running is
idempotent: existing tokens are skipped unless --force is given.

Usage:
    python python/make_video_links.py [--company "ACME GmbH"] [--base-url http://localhost:8000] [--force]
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import Optional

import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(_PROJECT_ROOT, "config", ".env"))
load_dotenv()

from video_links import generate_link_token

DEFAULT_BASE_URL = "http://localhost:8000"


def get_connection(
    host: Optional[str] = None,
    port: Optional[int] = None,
    dbname: Optional[str] = None,
    user: Optional[str] = None,
    password: Optional[str] = None,
):
    """Connects to PostgreSQL using CLI overrides or DB_* environment variables."""
    return psycopg2.connect(
        host=host or os.environ.get("DB_HOST", "localhost"),
        port=int(port or os.environ.get("DB_PORT", "5432")),
        dbname=dbname or os.environ.get("DB_NAME", "videos"),
        user=user or os.environ.get("DB_USER", "video_user"),
        password=password or os.environ.get("DB_PASSWORD", "video_pass"),
        cursor_factory=RealDictCursor,
    )


def resolve_base_url(base_url: Optional[str] = None) -> str:
    """Returns the externally reachable base URL without a trailing slash."""
    return (base_url or os.environ.get("VIDEO_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")


def ensure_link_columns(conn) -> None:
    """Idempotent Task 6 migration: adds link_token and video_opened columns."""
    with conn.cursor() as cur:
        cur.execute(
            """
            ALTER TABLE companies
                ADD COLUMN IF NOT EXISTS link_token TEXT UNIQUE,
                ADD COLUMN IF NOT EXISTS video_opened INTEGER NOT NULL DEFAULT 0;
            """
        )
    conn.commit()


def generate_video_links(
    conn,
    base_url: Optional[str] = None,
    company: Optional[str] = None,
    force: bool = False,
) -> list:
    """Computes/stores missing link_tokens and returns link records.

    Each returned item has: id, company_name, token, url, action
    where action is "created", "regenerated" or "skipped".
    """
    effective_base = resolve_base_url(base_url)
    ensure_link_columns(conn)

    query = """
        SELECT c.id, c.company_name, c.link_token
        FROM companies c
        JOIN videos v ON v.company_name = c.company_name
    """
    clauses = []
    params = []
    if company:
        clauses.append("c.company_name = %s")
        params.append(company)
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY c.id ASC;"

    with conn.cursor() as cur:
        cur.execute(query, tuple(params))
        rows = [dict(r) for r in cur.fetchall()]

    results = []
    with conn.cursor() as cur:
        for row in rows:
            existing_token = row.get("link_token")
            if existing_token and not force:
                token = existing_token
                action = "skipped"
            else:
                token = generate_link_token(row["id"])
                cur.execute(
                    "UPDATE companies SET link_token = %s WHERE id = %s;",
                    (token, row["id"]),
                )
                action = "regenerated" if existing_token else "created"
            results.append({
                "id": row["id"],
                "company_name": row["company_name"],
                "token": token,
                "url": f"{effective_base}/watch?id={token}",
                "action": action,
            })
    conn.commit()
    return results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate and store shareable /watch?id=<token> video links (Internship Task 6)"
    )
    parser.add_argument("--company", type=str, default=None, help="Process only this company name")
    parser.add_argument(
        "--base-url",
        type=str,
        default=None,
        help="Public base URL for printed links (defaults to VIDEO_BASE_URL env or http://localhost:8000)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Regenerate and overwrite existing link_token values (e.g. after secret rotation)",
    )
    parser.add_argument("--db-host", type=str, default=None, help="PostgreSQL host (defaults to DB_HOST env or localhost)")
    parser.add_argument("--db-port", type=int, default=None, help="PostgreSQL port (defaults to DB_PORT env or 5432)")
    parser.add_argument("--db-name", type=str, default=None, help="PostgreSQL database name (defaults to DB_NAME env or videos)")
    parser.add_argument("--db-user", type=str, default=None, help="PostgreSQL username (defaults to DB_USER env or video_user)")
    parser.add_argument("--db-password", type=str, default=None, help="PostgreSQL password (defaults to DB_PASSWORD env or video_pass)")
    args = parser.parse_args(argv)

    if not os.environ.get("VIDEO_LINK_SECRET", "").strip():
        print(
            "[ERROR] VIDEO_LINK_SECRET is not set. Add a long random secret to config/.env "
            "(see config/.env.example).",
            file=sys.stderr,
        )
        return 1

    try:
        conn = get_connection(
            host=args.db_host,
            port=args.db_port,
            dbname=args.db_name,
            user=args.db_user,
            password=args.db_password,
        )
    except Exception as exc:
        print(f"[ERROR] Could not connect to PostgreSQL: {exc}", file=sys.stderr)
        return 1

    try:
        results = generate_video_links(
            conn,
            base_url=args.base_url,
            company=args.company,
            force=args.force,
        )
    except psycopg2.Error as exc:
        print(f"[ERROR] Database error: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()

    if not results:
        print("No companies with an uploaded video matched the selection.")
        return 0

    for item in results:
        print(f"[{item['action']}] {item['company_name']}: {item['url']}")
    print(f"Total: {len(results)} link(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
