import os
import io
import re
import sys
import csv
import json
import time
from datetime import datetime
from typing import Optional
from flask import Flask, request, jsonify, send_from_directory, g, redirect, render_template_string
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv
from apply_zoom import apply_zoom, find_sidecar
from make_video_links import generate_video_links
from ui_templates import (
    DASHBOARD_TEMPLATE,
    UPLOAD_COMPANIES_TEMPLATE,
    WATCH_ERROR_TEMPLATE,
    WATCH_PLAYER_TEMPLATE,
)
from video_links import (
    MIN_COUNTED_SECONDS,
    generate_link_token,
    get_video_mime_type,
    sanitize_watch_seconds,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(BASE_DIR, "config", ".env"))
load_dotenv()

UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER", os.path.join(BASE_DIR, "uploads"))

DB_HOST = os.environ.get("DB_HOST", "localhost")
DB_PORT = int(os.environ.get("DB_PORT", "5432"))
DB_NAME = os.environ.get("DB_NAME", "videos")
DB_USER = os.environ.get("DB_USER", "video_user")
DB_PASSWORD = os.environ.get("DB_PASSWORD", "video_pass")

app = Flask(__name__)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER


def get_db_connection():
    return psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        cursor_factory=RealDictCursor,
    )


def wait_for_db(max_retries=30, delay=1.0):
    for attempt in range(1, max_retries + 1):
        try:
            conn = psycopg2.connect(
                host=DB_HOST,
                port=DB_PORT,
                dbname=DB_NAME,
                user=DB_USER,
                password=DB_PASSWORD,
                connect_timeout=3,
            )
            conn.close()
            print(f"Connected to PostgreSQL at {DB_HOST}:{DB_PORT}/{DB_NAME}")
            return True
        except Exception as exc:
            print(f"Waiting for database ({attempt}/{max_retries}): {exc}")
            time.sleep(delay)
    raise RuntimeError(f"Could not connect to PostgreSQL at {DB_HOST}:{DB_PORT} after {max_retries} attempts.")


def init_db():
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    wait_for_db()
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS videos (
                    id SERIAL PRIMARY KEY,
                    company_name TEXT NOT NULL UNIQUE,
                    file_path TEXT NOT NULL,
                    video_url TEXT NOT NULL,
                    processed_video_url TEXT,
                    sidecar_path TEXT,
                    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
                );
                ALTER TABLE videos ADD COLUMN IF NOT EXISTS processed_video_url TEXT;
                ALTER TABLE videos ADD COLUMN IF NOT EXISTS sidecar_path TEXT;

                CREATE TABLE IF NOT EXISTS companies (
                    id SERIAL PRIMARY KEY,
                    company_name TEXT NOT NULL UNIQUE,
                    language TEXT,
                    country TEXT,
                    postcode TEXT,
                    city TEXT,
                    street TEXT,
                    house_no TEXT,
                    web TEXT,
                    status INTEGER,
                    impressum_url TEXT,
                    legal_name TEXT,
                    postal_address TEXT,
                    handelsregister TEXT,
                    vat_number TEXT,
                    phone TEXT,
                    email TEXT,
                    responsible_person TEXT,
                    raw_json JSONB,
                    link_token TEXT UNIQUE,
                    video_opened INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                CREATE INDEX IF NOT EXISTS idx_companies_status ON companies (status);

                -- Task 6: opaque shareable video link token + longest watch time
                ALTER TABLE companies ADD COLUMN IF NOT EXISTS link_token TEXT UNIQUE;
                ALTER TABLE companies ADD COLUMN IF NOT EXISTS video_opened INTEGER NOT NULL DEFAULT 0;

                -- Task 7: pipeline orchestration state (separate from companies.status)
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

                -- Backfill individual parsed address columns from raw_json if they were NULL
                UPDATE companies
                SET
                    postcode = COALESCE(companies.postcode, raw_json->'postal_address'->>'postcode'),
                    city = COALESCE(companies.city, raw_json->'postal_address'->>'city'),
                    street = COALESCE(companies.street, raw_json->'postal_address'->>'street'),
                    house_no = COALESCE(companies.house_no, raw_json->'postal_address'->>'house_no'),
                    country = COALESCE(companies.country, raw_json->'postal_address'->>'country')
                WHERE raw_json IS NOT NULL
                  AND (postcode IS NULL OR city IS NULL OR street IS NULL OR house_no IS NULL);
                """
            )
        conn.commit()
    finally:
        conn.close()


def get_db():
    if "db" not in g:
        g.db = get_db_connection()
    return g.db


@app.teardown_appcontext
def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def sanitize_filename(company_name: str, original_filename: str = "") -> str:
    ext = os.path.splitext(original_filename)[1] if original_filename else ".webm"
    if not ext:
        ext = ".webm"
    safe_name = re.sub(r"[^\w\-.]", "_", company_name).strip("_")
    if not safe_name:
        safe_name = "video"
    return f"{safe_name}{ext}"


def process_video_job(video_id: int, base_url: str) -> dict:
    """Executes zoom post-processing on a stored video and updates PostgreSQL."""
    db = get_db()
    with db.cursor() as cur:
        cur.execute(
            "SELECT id, company_name, file_path, video_url, processed_video_url, sidecar_path FROM videos WHERE id = %s",
            (video_id,),
        )
        row = cur.fetchone()

    if not row:
        raise ValueError(f"Video with id {video_id} not found")

    file_path = row["file_path"]
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"Video file not found at: {file_path}")

    sidecar_path = row["sidecar_path"]
    if not sidecar_path or not os.path.exists(sidecar_path):
        sidecar_path = find_sidecar(file_path)

    base, ext = os.path.splitext(file_path)
    zoomed_filename = f"{os.path.basename(base)}.zoomed{ext or '.webm'}"
    zoomed_path = os.path.join(UPLOAD_FOLDER, zoomed_filename)

    code, msg = apply_zoom(
        video_path=file_path,
        sidecar_path=sidecar_path,
        output_path=zoomed_path,
        dry_run=False,
    )
    if code != 0:
        raise RuntimeError(f"apply_zoom failed with exit code {code}: {msg}")

    processed_video_url = f"{base_url}/media/{zoomed_filename}"

    with db.cursor() as cur:
        cur.execute(
            """
            UPDATE videos
            SET processed_video_url = %s, sidecar_path = %s, updated_at = NOW()
            WHERE id = %s;
            """,
            (processed_video_url, sidecar_path, video_id),
        )
    db.commit()

    return {
        "id": video_id,
        "company_name": row["company_name"],
        "status": "completed",
        "video_url": row["video_url"],
        "processed_video_url": processed_video_url,
    }


def _format_ts(value):
    if value is not None and hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return value


def _secret_configured() -> bool:
    return bool(os.environ.get("VIDEO_LINK_SECRET", "").strip())


def _load_video_rows(db) -> list:
    with db.cursor() as cur:
        cur.execute(
            "SELECT id, company_name, file_path, video_url, processed_video_url, sidecar_path, created_at, updated_at "
            "FROM videos ORDER BY id DESC"
        )
        raw_rows = [dict(row) for row in cur.fetchall()]

    rows = []
    for r in raw_rows:
        orig_file = os.path.basename(r.get("video_url") or "")
        zoom_file = os.path.basename(r.get("processed_video_url") or "")
        r["rel_video_url"] = f"/media/{orig_file}" if orig_file else ""
        r["rel_processed_url"] = f"/media/{zoom_file}" if zoom_file else ""
        r["display_url"] = r["rel_processed_url"] or r["rel_video_url"]
        r["created_at"] = _format_ts(r.get("created_at"))
        r["updated_at"] = _format_ts(r.get("updated_at"))
        rows.append(r)
    return rows


def _load_share_links_payload(db, base_url: str) -> dict:
    base = base_url.rstrip("/")
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT
                COALESCE(c.company_name, v.company_name) AS company_name,
                c.web,
                c.status AS company_status,
                c.link_token,
                COALESCE(c.video_opened, 0) AS video_opened,
                c.updated_at AS company_updated_at,
                v.video_url,
                v.processed_video_url,
                v.updated_at AS video_updated_at,
                (c.company_name IS NOT NULL) AS in_companies,
                (v.company_name IS NOT NULL) AS has_video
            FROM companies c
            FULL OUTER JOIN videos v ON v.company_name = c.company_name
            ORDER BY (v.company_name IS NOT NULL) DESC,
                     (c.link_token IS NOT NULL) DESC,
                     COALESCE(c.video_opened, 0) DESC,
                     COALESCE(c.company_name, v.company_name) ASC;
            """
        )
        raw_rows = [dict(r) for r in cur.fetchall()]

    items = []
    total_videos = 0
    total_companies = 0
    active_links = 0
    watched_count = 0
    missing_links = 0

    for r in raw_rows:
        in_companies = bool(r.get("in_companies"))
        has_video = bool(r.get("has_video"))
        token = r.get("link_token") or None
        video_opened = int(r.get("video_opened") or 0)

        if has_video:
            total_videos += 1
        if in_companies:
            total_companies += 1
        if has_video and token:
            active_links += 1
        elif has_video and in_companies and not token:
            missing_links += 1
        if video_opened > 0:
            watched_count += 1

        orig_file = os.path.basename(r.get("video_url") or "")
        zoom_file = os.path.basename(r.get("processed_video_url") or "")
        watch_url = f"{base}/watch?id={token}" if (has_video and token) else None

        items.append({
            "company_name": r.get("company_name"),
            "web": r.get("web"),
            "company_status": r.get("company_status"),
            "in_companies": in_companies,
            "has_video": has_video,
            "rel_video_url": f"/media/{orig_file}" if orig_file else "",
            "rel_processed_url": f"/media/{zoom_file}" if zoom_file else "",
            "watch_url": watch_url,
            "video_opened": video_opened,
            "updated_at": _format_ts(r.get("video_updated_at") or r.get("company_updated_at")),
        })

    return {
        "secret_configured": _secret_configured(),
        "stats": {
            "total_videos": total_videos,
            "total_companies": total_companies,
            "active_links": active_links,
            "missing_links": missing_links,
            "watched_count": watched_count,
        },
        "items": items,
    }


@app.route("/", methods=["GET"])
def index():
    db = get_db()
    base_url = request.host_url.rstrip("/")
    video_rows = _load_video_rows(db)
    share_payload = _load_share_links_payload(db, base_url)
    initial_tab = (request.args.get("tab") or "links").strip().lower()
    if initial_tab not in ("links", "videos", "tools"):
        initial_tab = "links"
    return render_template_string(
        DASHBOARD_TEMPLATE,
        video_rows=video_rows,
        share_items=share_payload["items"],
        stats=share_payload["stats"],
        secret_configured=share_payload["secret_configured"],
        initial_tab=initial_tab,
    ), 200


@app.route("/links", methods=["GET"])
def links_redirect():
    return redirect("/?tab=links", code=302)


@app.route("/api/share_links", methods=["GET"])
def list_share_links():
    """Returns companies/videos joined with /watch URLs and VideoOpened stats."""
    db = get_db()
    payload = _load_share_links_payload(db, request.host_url.rstrip("/"))
    return jsonify(payload), 200


@app.route("/api/video_links/generate", methods=["POST"])
def generate_video_links_endpoint():
    """Admin endpoint wrapping make_video_links.generate_video_links (Task 6 §4)."""
    if not _secret_configured():
        return jsonify({
            "error": "VIDEO_LINK_SECRET is not set. Add a long random secret to config/.env and restart Docker."
        }), 400

    body = request.get_json(silent=True) or {}
    company_name = body.get("company_name")
    if isinstance(company_name, str):
        company_name = company_name.strip() or None
    else:
        company_name = None
    force = _parse_bool_flag(body.get("force"))
    base_url = (body.get("base_url") or request.host_url).rstrip("/")

    db = get_db()
    results = generate_video_links(
        db,
        base_url=base_url,
        company=company_name,
        force=force,
    )

    counts = {"created": 0, "regenerated": 0, "skipped": 0}
    public_items = []
    for item in results:
        action = item["action"]
        if action in counts:
            counts[action] += 1
        public_items.append({
            "company_name": item["company_name"],
            "token": item["token"],
            "url": item["url"],
            "action": action,
        })

    return jsonify({
        "total": len(public_items),
        "created": counts["created"],
        "regenerated": counts["regenerated"],
        "skipped": counts["skipped"],
        "items": public_items,
    }), 200


@app.route("/favicon.ico", methods=["GET"])
def favicon():
    return "", 204


@app.route("/watch", methods=["GET"])
def watch_video():
    """Renders the HTML5 player for an opaque company video token (Task 6 §5)."""
    token = (request.args.get("id") or "").strip()
    if not token:
        return render_template_string(
            WATCH_ERROR_TEMPLATE,
            status_code=400,
            title="Bad Request",
            message="Bad Request: missing 'id' parameter.",
            hint="Please open the full shareable /watch?id=… link that was sent to you.",
        ), 400

    db = get_db()
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT c.id, c.company_name, v.video_url
            FROM companies c
            JOIN videos v ON v.company_name = c.company_name
            WHERE c.link_token = %s;
            """,
            (token,),
        )
        row = cur.fetchone()

    if not row:
        return render_template_string(
            WATCH_ERROR_TEMPLATE,
            status_code=404,
            title="Video not found",
            message="Link invalid or unknown.",
            hint="This link may be incorrect or no longer available. Request a new link from the sender.",
        ), 404

    video_url = row["video_url"]
    return render_template_string(
        WATCH_PLAYER_TEMPLATE,
        company_name=row["company_name"],
        video_url=video_url,
        mime_type=get_video_mime_type(video_url),
        token=token,
    ), 200


@app.route("/watch_progress", methods=["POST"])
def watch_progress():
    """Stores the longest watch time > 5 seconds per company token (Task 6 §7.2)."""
    payload = request.get_json(silent=True)
    if payload is None:
        raw_body = request.get_data(as_text=True) or ""
        if raw_body.strip():
            try:
                payload = json.loads(raw_body)
            except (TypeError, ValueError):
                payload = None
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON body"}), 400

    token = payload.get("token")
    if not isinstance(token, str) or not token.strip():
        return jsonify({"error": "token is required"}), 400
    token = token.strip()

    seconds = sanitize_watch_seconds(payload.get("seconds"))
    if seconds is None:
        return jsonify({"error": "seconds must be a finite non-negative number"}), 400

    if seconds <= MIN_COUNTED_SECONDS:
        return jsonify({"status": "ignored", "counted": False}), 200

    db = get_db()
    with db.cursor() as cur:
        cur.execute(
            """
            UPDATE companies
            SET video_opened = GREATEST(video_opened, %s), updated_at = NOW()
            WHERE link_token = %s
            RETURNING video_opened;
            """,
            (seconds, token),
        )
        row = cur.fetchone()
    db.commit()

    if not row:
        return jsonify({"error": "Link invalid or unknown"}), 404

    return jsonify({
        "status": "recorded",
        "counted": True,
        "seconds": seconds,
        "video_opened": row["video_opened"],
    }), 200


@app.route("/upload", methods=["POST"])
def upload_video():
    if "file" not in request.files:
        return jsonify({"error": "No file part in request"}), 400

    uploaded_file = request.files["file"]
    company_name = request.form.get("company_name", "").strip()

    if not company_name:
        return jsonify({"error": "company_name is required"}), 400

    if not uploaded_file or uploaded_file.filename == "":
        return jsonify({"error": "No file selected for uploading"}), 400

    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    filename = sanitize_filename(company_name, uploaded_file.filename)
    absolute_file_path = os.path.abspath(os.path.join(UPLOAD_FOLDER, filename))
    uploaded_file.save(absolute_file_path)

    sidecar_path = None
    if "sidecar" in request.files:
        uploaded_sidecar = request.files["sidecar"]
        if uploaded_sidecar and uploaded_sidecar.filename:
            sidecar_filename = f"{filename}.zoom.json"
            sidecar_path = os.path.abspath(os.path.join(UPLOAD_FOLDER, sidecar_filename))
            uploaded_sidecar.save(sidecar_path)

    base_url = request.host_url.rstrip("/")
    video_url = f"{base_url}/media/{filename}"

    processed_video_url = None
    if "processed_file" in request.files:
        uploaded_processed = request.files["processed_file"]
        if uploaded_processed and uploaded_processed.filename:
            base, ext = os.path.splitext(filename)
            proc_filename = f"{base}.zoomed{ext or '.webm'}"
            proc_path = os.path.abspath(os.path.join(UPLOAD_FOLDER, proc_filename))
            uploaded_processed.save(proc_path)
            processed_video_url = f"{base_url}/media/{proc_filename}"

    auto_process = request.form.get("auto_process", "1").lower() in ("1", "true", "yes")

    db = get_db()
    with db.cursor() as cur:
        cur.execute(
            """
            INSERT INTO videos (company_name, file_path, video_url, processed_video_url, sidecar_path, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, NOW(), NOW())
            ON CONFLICT (company_name) DO UPDATE SET
                file_path = EXCLUDED.file_path,
                video_url = EXCLUDED.video_url,
                processed_video_url = COALESCE(EXCLUDED.processed_video_url, videos.processed_video_url),
                sidecar_path = COALESCE(EXCLUDED.sidecar_path, videos.sidecar_path),
                updated_at = NOW()
            RETURNING id;
            """,
            (company_name, absolute_file_path, video_url, processed_video_url, sidecar_path),
        )
        row = cur.fetchone()
        video_id = row["id"]
    db.commit()

    if not processed_video_url and auto_process and (sidecar_path or find_sidecar(absolute_file_path)):
        try:
            res = process_video_job(video_id, base_url)
            processed_video_url = res.get("processed_video_url")
        except Exception as p_err:
            print(f"Notice: auto-process failed: {p_err}")

    return jsonify({
        "id": video_id,
        "company_name": company_name,
        "video_url": video_url,
        "processed_video_url": processed_video_url,
        "sidecar_path": sidecar_path,
    }), 200


@app.route("/sync", methods=["POST", "GET"])
def sync_endpoint():
    """Scans UPLOAD_FOLDER and registers any video files into PostgreSQL."""
    base_url = request.host_url.rstrip("/")
    os.makedirs(UPLOAD_FOLDER, exist_ok=True)
    synced = []

    for fn in os.listdir(UPLOAD_FOLDER):
        if not fn.endswith(".webm") or fn.endswith(".zoomed.webm"):
            continue
        company_name = os.path.splitext(fn)[0]
        abs_path = os.path.abspath(os.path.join(UPLOAD_FOLDER, fn))
        video_url = f"{base_url}/media/{fn}"

        sidecar_fn = f"{fn}.zoom.json"
        sidecar_path = os.path.abspath(os.path.join(UPLOAD_FOLDER, sidecar_fn))
        if not os.path.exists(sidecar_path):
            sidecar_path = None

        zoomed_fn = f"{company_name}.zoomed.webm"
        zoomed_path = os.path.join(UPLOAD_FOLDER, zoomed_fn)
        proc_url = f"{base_url}/media/{zoomed_fn}" if os.path.exists(zoomed_path) else None

        db = get_db()
        with db.cursor() as cur:
            cur.execute(
                """
                INSERT INTO videos (company_name, file_path, video_url, processed_video_url, sidecar_path, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, NOW(), NOW())
                ON CONFLICT (company_name) DO UPDATE SET
                    file_path = EXCLUDED.file_path,
                    video_url = EXCLUDED.video_url,
                    processed_video_url = COALESCE(EXCLUDED.processed_video_url, videos.processed_video_url),
                    sidecar_path = COALESCE(EXCLUDED.sidecar_path, videos.sidecar_path),
                    updated_at = NOW()
                RETURNING id;
                """,
                (company_name, abs_path, video_url, proc_url, sidecar_path),
            )
            row = cur.fetchone()
        db.commit()
        synced.append({"id": row["id"], "company_name": company_name, "processed": bool(proc_url)})

    return jsonify({"status": "synced", "count": len(synced), "records": synced}), 200


@app.route("/jobs/<int:video_id>/process", methods=["POST"])
def process_job_endpoint(video_id):
    base_url = request.host_url.rstrip("/")
    try:
        if "sidecar" in request.files:
            sf = request.files["sidecar"]
            if sf and sf.filename:
                sc_name = f"{video_id}_{sf.filename}"
                sc_path = os.path.abspath(os.path.join(UPLOAD_FOLDER, sc_name))
                sf.save(sc_path)
                db = get_db()
                with db.cursor() as cur:
                    cur.execute("UPDATE videos SET sidecar_path = %s WHERE id = %s", (sc_path, video_id))
                db.commit()

        result = process_video_job(video_id, base_url)
        return jsonify(result), 200
    except ValueError as ve:
        return jsonify({"error": str(ve)}), 404
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/process", methods=["POST"])
def process_general_endpoint():
    base_url = request.host_url.rstrip("/")
    video_id = request.form.get("video_id") or (request.json.get("video_id") if request.is_json else None)
    company_name = request.form.get("company_name") or (request.json.get("company_name") if request.is_json else None)

    db = get_db()
    with db.cursor() as cur:
        if video_id:
            cur.execute("SELECT id FROM videos WHERE id = %s", (int(video_id),))
        elif company_name:
            cur.execute("SELECT id FROM videos WHERE company_name = %s", (company_name.strip(),))
        else:
            return jsonify({"error": "Either video_id or company_name must be provided"}), 400
        row = cur.fetchone()

    if not row:
        return jsonify({"error": "Video record not found"}), 404

    target_id = row["id"]
    try:
        result = process_video_job(target_id, base_url)
        return jsonify(result), 200
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/get_video_url", methods=["GET"])
def get_video_url():
    company_name = request.args.get("company_name", "").strip()
    if not company_name:
        return jsonify({"error": "company_name query parameter is required"}), 400

    db = get_db()
    with db.cursor() as cur:
        cur.execute(
            "SELECT id, company_name, video_url, processed_video_url FROM videos WHERE company_name = %s",
            (company_name,),
        )
        row = cur.fetchone()

    if not row:
        return jsonify({"error": f"Company '{company_name}' not found"}), 404

    return jsonify({
        "id": row["id"],
        "company_name": row["company_name"],
        "video_url": row["video_url"],
        "processed_video_url": row["processed_video_url"],
    }), 200


@app.route("/media/<path:filename>", methods=["GET"])
def serve_media(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)


@app.route("/videos", methods=["GET"])
def list_videos():
    db = get_db()
    with db.cursor() as cur:
        cur.execute("SELECT id, company_name, file_path, video_url, processed_video_url, sidecar_path, created_at, updated_at FROM videos ORDER BY id ASC")
        raw_rows = cur.fetchall()

    rows = []
    for r in raw_rows:
        item = dict(r)
        if "created_at" in item and hasattr(item["created_at"], "strftime"):
            item["created_at"] = item["created_at"].strftime("%Y-%m-%d %H:%M:%S")
        if "updated_at" in item and hasattr(item["updated_at"], "strftime"):
            item["updated_at"] = item["updated_at"].strftime("%Y-%m-%d %H:%M:%S")
        rows.append(item)

    return jsonify(rows), 200


def _remove_upload_file_safe(path: str) -> Optional[str]:
    """Removes a file only if it resides inside UPLOAD_FOLDER."""
    if not path:
        return None
    upload_root = os.path.abspath(UPLOAD_FOLDER)
    abs_target = os.path.abspath(path)
    try:
        if os.path.commonpath([upload_root, abs_target]) != upload_root:
            return None
    except ValueError:
        return None
    if os.path.isfile(abs_target):
        os.remove(abs_target)
        return abs_target
    return None


def _collect_upload_files_for_row(row: dict, only_processed: bool = False) -> list:
    candidates = []
    file_path = row.get("file_path") or ""
    sidecar_path = row.get("sidecar_path") or ""
    if file_path:
        base, ext = os.path.splitext(file_path)
        zoomed_path = f"{base}.zoomed{ext or '.webm'}"
        if only_processed:
            candidates.append(zoomed_path)
        else:
            candidates.extend([file_path, zoomed_path])
    if not only_processed and sidecar_path:
        candidates.append(sidecar_path)
    return candidates


def _parse_bool_flag(value) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in ("1", "true", "yes", "on")


@app.route("/videos", methods=["DELETE"])
def delete_videos_endpoint():
    """Partially or completely deletes company videos from PostgreSQL (`videos`)."""
    body = request.get_json(silent=True) or {}
    delete_all = _parse_bool_flag(request.args.get("all")) or _parse_bool_flag(body.get("all"))
    only_processed = _parse_bool_flag(request.args.get("only_processed")) or _parse_bool_flag(body.get("only_processed"))
    delete_files = _parse_bool_flag(request.args.get("delete_files")) or _parse_bool_flag(body.get("delete_files"))

    company_names = []
    if request.args.get("company_name"):
        company_names.append(request.args.get("company_name").strip())
    if body.get("company_name"):
        company_names.append(str(body.get("company_name")).strip())
    if isinstance(body.get("company_names"), list):
        company_names.extend(str(c).strip() for c in body["company_names"] if str(c).strip())

    ids = []
    if request.args.get("ids"):
        for raw_id in request.args.get("ids").split(","):
            if raw_id.strip().isdigit():
                ids.append(int(raw_id.strip()))
    if isinstance(body.get("ids"), list):
        for raw_id in body["ids"]:
            try:
                ids.append(int(raw_id))
            except (TypeError, ValueError):
                pass

    pattern = request.args.get("pattern") or body.get("pattern")

    clauses = []
    params = []
    if not delete_all:
        if company_names:
            clauses.append("company_name = ANY(%s)")
            params.append(company_names)
        if ids:
            clauses.append("id = ANY(%s)")
            params.append(ids)
        if pattern and str(pattern).strip():
            pat = str(pattern).strip()
            if "%" not in pat and "_" not in pat:
                pat = f"%{pat}%"
            clauses.append("company_name ILIKE %s")
            params.append(pat)
        if not clauses:
            return jsonify({"error": "Specify all=true, company_name(s), ids, or pattern"}), 400

    where_sql = f"WHERE {' OR '.join(clauses)}" if clauses else ""
    db = get_db()
    with db.cursor() as cur:
        cur.execute(
            f"SELECT id, company_name, file_path, sidecar_path FROM videos {where_sql} ORDER BY id ASC;",
            params,
        )
        rows = [dict(r) for r in cur.fetchall()]

        if not rows:
            return jsonify({
                "deleted_count": 0,
                "only_processed": only_processed,
                "deleted": [],
                "removed_files": [],
            }), 200

        target_ids = [r["id"] for r in rows]
        if only_processed:
            cur.execute(
                "UPDATE videos SET processed_video_url = NULL, updated_at = NOW() WHERE id = ANY(%s) RETURNING id, company_name;",
                (target_ids,),
            )
        else:
            cur.execute(
                "DELETE FROM videos WHERE id = ANY(%s) RETURNING id, company_name;",
                (target_ids,),
            )
        affected = [dict(r) for r in cur.fetchall()]
    db.commit()

    removed_files = []
    if delete_files:
        for row in rows:
            for candidate in _collect_upload_files_for_row(row, only_processed=only_processed):
                removed = _remove_upload_file_safe(candidate)
                if removed:
                    removed_files.append(removed)

    return jsonify({
        "deleted_count": len(affected),
        "only_processed": only_processed,
        "deleted": affected,
        "removed_files": removed_files,
    }), 200


@app.route("/videos/<int:video_id>", methods=["DELETE"])
def delete_single_video_endpoint(video_id):
    """Deletes a single video record by ID (or clears only its zoomed version)."""
    only_processed = _parse_bool_flag(request.args.get("only_processed"))
    delete_files = _parse_bool_flag(request.args.get("delete_files"))

    db = get_db()
    with db.cursor() as cur:
        cur.execute(
            "SELECT id, company_name, file_path, sidecar_path FROM videos WHERE id = %s;",
            (video_id,),
        )
        row = cur.fetchone()
        if not row:
            return jsonify({"error": f"Video with id {video_id} not found"}), 404

        if only_processed:
            cur.execute(
                "UPDATE videos SET processed_video_url = NULL, updated_at = NOW() WHERE id = %s RETURNING id, company_name;",
                (video_id,),
            )
        else:
            cur.execute(
                "DELETE FROM videos WHERE id = %s RETURNING id, company_name;",
                (video_id,),
            )
        affected = dict(cur.fetchone())
    db.commit()

    removed_files = []
    if delete_files:
        for candidate in _collect_upload_files_for_row(dict(row), only_processed=only_processed):
            removed = _remove_upload_file_safe(candidate)
            if removed:
                removed_files.append(removed)

    return jsonify({
        "deleted_count": 1,
        "only_processed": only_processed,
        "deleted": [affected],
        "removed_files": removed_files,
    }), 200


@app.route("/upload_companies", methods=["GET"])
def upload_companies_form():
    """Renders HTML form for CSV upload per §3."""
    return render_template_string(UPLOAD_COMPANIES_TEMPLATE), 200


@app.route("/upload_companies", methods=["POST"])
def upload_companies():
    """
    Imports/upserts companies from a semicolon-delimited CSV (§3).
    - multipart/form-data with a single file field.
    - Read with csv.DictReader(..., delimiter=";", quotechar='"').
    - For each row: upsert by company_name (ON CONFLICT DO UPDATE).
    - On upsert, update only CSV-provided columns (language, country, postcode, city, street, house_no, web, updated_at).
    - NEVER overwrite enrichment results (status, impressum_url, legal_name, postal_address, etc.).
    - Returns JSON: {"imported": N, "updated": M, "total_rows": K}.
    """
    if "file" not in request.files:
        return jsonify({"error": "No file field in request"}), 400

    uploaded_file = request.files["file"]
    if not uploaded_file or not uploaded_file.filename:
        return jsonify({"error": "Empty or missing file"}), 400

    try:
        raw_bytes = uploaded_file.read()
        text_stream = io.StringIO(raw_bytes.decode("utf-8-sig", errors="replace"))
        reader = csv.DictReader(text_stream, delimiter=";", quotechar='"')
    except Exception as read_err:
        return jsonify({"error": f"Failed to read CSV: {read_err}"}), 400

    db = get_db()
    imported_count = 0
    updated_count = 0
    total_rows = 0

    with db.cursor() as cur:
        for row in reader:
            if not row:
                continue
            row_clean = {str(k).strip(): (str(v).strip() if v is not None else "") for k, v in row.items() if k is not None}
            company_name = (
                row_clean.get("Company Name")
                or row_clean.get("company_name")
                or row_clean.get("Company")
                or row_clean.get("company")
            )
            if not company_name:
                continue

            total_rows += 1
            web = row_clean.get("Web") or row_clean.get("web") or None
            language = row_clean.get("Language") or row_clean.get("language") or None
            country = row_clean.get("Country") or row_clean.get("country") or None
            postcode = row_clean.get("Postcode") or row_clean.get("postcode") or None
            city = row_clean.get("City") or row_clean.get("city") or None
            street = row_clean.get("Street") or row_clean.get("street") or None
            house_no = row_clean.get("HouseNo") or row_clean.get("house_no") or None

            cur.execute(
                """
                INSERT INTO companies (
                    company_name, language, country, postcode, city, street, house_no, web, created_at, updated_at
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW()
                )
                ON CONFLICT (company_name) DO UPDATE SET
                    language = COALESCE(EXCLUDED.language, companies.language),
                    country = COALESCE(EXCLUDED.country, companies.country),
                    postcode = COALESCE(EXCLUDED.postcode, companies.postcode),
                    city = COALESCE(EXCLUDED.city, companies.city),
                    street = COALESCE(EXCLUDED.street, companies.street),
                    house_no = COALESCE(EXCLUDED.house_no, companies.house_no),
                    web = COALESCE(EXCLUDED.web, companies.web),
                    updated_at = NOW()
                RETURNING (xmax = 0) AS inserted;
                """,
                (company_name, language, country, postcode, city, street, house_no, web),
            )
            res = cur.fetchone()
            if res and res["inserted"]:
                imported_count += 1
            else:
                updated_count += 1

    db.commit()

    return jsonify({
        "imported": imported_count,
        "updated": updated_count,
        "total_rows": total_rows,
    }), 200


@app.route("/companies", methods=["GET"])
def list_companies():
    """
    Returns an array of all companies in PostgreSQL (JSON) per §3.
    Optionally ?status=N to filter by status code.
    ?status=null or ?status=pending filters for status IS NULL.
    """
    status_filter = request.args.get("status")
    db = get_db()
    with db.cursor() as cur:
        if status_filter is not None and str(status_filter).strip():
            val = str(status_filter).strip().lower()
            if val in ("null", "none", "pending"):
                cur.execute(
                    "SELECT * FROM companies WHERE status IS NULL ORDER BY id ASC;"
                )
            else:
                try:
                    status_int = int(val)
                    cur.execute(
                        "SELECT * FROM companies WHERE status = %s ORDER BY id ASC;",
                        (status_int,),
                    )
                except ValueError:
                    return jsonify({"error": f"Invalid status parameter: {status_filter}"}), 400
        else:
            cur.execute("SELECT * FROM companies ORDER BY id ASC;")

        raw_rows = cur.fetchall()

    rows = []
    for r in raw_rows:
        item = dict(r)
        if "created_at" in item and hasattr(item["created_at"], "strftime"):
            item["created_at"] = item["created_at"].strftime("%Y-%m-%d %H:%M:%S")
        if "updated_at" in item and hasattr(item["updated_at"], "strftime"):
            item["updated_at"] = item["updated_at"].strftime("%Y-%m-%d %H:%M:%S")
        rows.append(item)

    return jsonify(rows), 200


@app.route("/companies/<path:company_name>", methods=["GET"])
def get_company(company_name):
    """Returns single company by company_name as JSON (404 if not found)."""
    db = get_db()
    with db.cursor() as cur:
        cur.execute(
            "SELECT * FROM companies WHERE company_name = %s;",
            (company_name,),
        )
        row = cur.fetchone()

    if not row:
        return jsonify({"error": f"Company '{company_name}' not found"}), 404

    item = dict(row)
    if "created_at" in item and hasattr(item["created_at"], "strftime"):
        item["created_at"] = item["created_at"].strftime("%Y-%m-%d %H:%M:%S")
    if "updated_at" in item and hasattr(item["updated_at"], "strftime"):
        item["updated_at"] = item["updated_at"].strftime("%Y-%m-%d %H:%M:%S")

    return jsonify(item), 200


@app.route("/record/interactive", methods=["POST"])
def record_interactive_endpoint():
    data = request.get_json(silent=True) or {}
    url = data.get("url") or "https://duckduckgo.com"
    company_name = data.get("company_name") or "Operator_Recording"

    # If running inside Docker without an X11 / Wayland DISPLAY, visible browser cannot be opened inside container
    if not os.environ.get("DISPLAY") and sys.platform.startswith("linux"):
        return jsonify({
            "status": "host_launch_required",
            "message": "Контейнер Docker работает в headless-режиме (без графического дисплея). Для интерактивной записи с окном браузера запустите 'scripts/record_interactive.bat' или 'python python/record_interactive.py' на хосте Windows!"
        }), 200

    try:
        import qscript
        res = qscript.RecordInteractive(
            url=url,
            company_name=company_name,
            auto_apply_zoom=True,
            server_url=request.host_url.rstrip("/"),
        )
        return jsonify({
            "status": "completed",
            "result": res,
        }), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


try:
    init_db()
except Exception as init_err:
    print(f"Notice: init_db deferred or failed on import: {init_err}")


def main():
    host = os.environ.get("FLASK_HOST", "0.0.0.0")
    port = int(os.environ.get("FLASK_PORT", "8000"))
    app.run(host=host, port=port, debug=False)


if __name__ == "__main__":
    main()
