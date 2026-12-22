"""Helpers for Internship Task 6 shareable HTML5 video links.

Provides the opaque HMAC-SHA256 token generator, MIME-type detection for
uploaded videos, and server-side watch-time validation.
"""
from __future__ import annotations

import hashlib
import hmac
import math
import os
from typing import Optional
from urllib.parse import urlparse

# Only views strictly longer than this many seconds are counted.
MIN_COUNTED_SECONDS = 5.0
# Upper bound for client-reported watch time (24 hours); larger values are clamped.
MAX_WATCH_SECONDS = 24 * 60 * 60

_VIDEO_MIME_TYPES = {
    ".webm": "video/webm",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".ogv": "video/ogg",
    ".ogg": "video/ogg",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
}


def generate_link_token(company_id: int, secret: Optional[str] = None) -> str:
    """Return an opaque hex HMAC-SHA256 token for ``company_id``.

    The key is ``secret`` when provided, otherwise the ``VIDEO_LINK_SECRET``
    environment variable. Raises ``RuntimeError`` when the secret is missing
    or blank so the service never falls back to a hard-coded/default key.
    """
    key = secret if secret is not None else os.environ.get("VIDEO_LINK_SECRET", "")
    if not isinstance(key, str) or not key.strip():
        raise RuntimeError(
            "VIDEO_LINK_SECRET environment variable is required and must not be empty"
        )
    try:
        cid = int(company_id)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid company_id: {company_id!r}") from exc
    return hmac.new(
        key.encode("utf-8"),
        str(cid).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def get_video_mime_type(video_url: Optional[str]) -> str:
    """Derive the HTML5 ``<source type>`` value from the video URL extension."""
    path = urlparse(video_url or "").path
    ext = os.path.splitext(path)[1].lower()
    # Task 5 screencast (and Task 1 default) writes .webm; use it for unknown ext.
    return _VIDEO_MIME_TYPES.get(ext, "video/webm")


def sanitize_watch_seconds(value) -> Optional[float]:
    """Validate/normalize a client-reported watch duration.

    Returns a finite non-negative float clamped to ``MAX_WATCH_SECONDS``, or
    ``None`` when the input is not a valid number (bool, None, NaN, inf, < 0).
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        seconds = float(value)
    except (OverflowError, TypeError, ValueError):
        return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    if seconds > MAX_WATCH_SECONDS:
        seconds = float(MAX_WATCH_SECONDS)
    return seconds
