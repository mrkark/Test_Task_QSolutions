#!/usr/bin/env python3
"""
Task 5: Record Postal-Address Entry on Magento Checkout with QWFV Extension.

Walks the `companies` table in PostgreSQL for companies without a recorded video
in `videos`, ensures their postal address is present (falling back to Task 3
Impressum extraction if any of postcode/city/street/house_no is missing),
opens the company's shop inside a headed persistent Chromium profile with the
QWFV Chrome extension loaded, adds a product to the cart and navigates to the
checkout shipping address form (Task 4 flow), starts Playwright's per-page
Screencast with pointer/click highlighting only when the form is visible, executes
the deterministic address-entry scenario, stops recording, uploads the video via
POST /upload (Task 1), and updates PostgreSQL + results JSON.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from dotenv import load_dotenv
from playwright.sync_api import BrowserContext, Page, sync_playwright

import address_entry
import enrich_companies
import impressum
from impressum import CompanyStatus
from qscript import _sanitize_filename
from video_client import UploadVideo

DEFAULT_EXTENSION_DIR = os.path.join("extensions", "qwfv-integration-chrome-extension-1.0.0")
DEFAULT_PROFILE_DIR = ".chrome-profile"
DEFAULT_VIDEO_DIR = "video"
DEFAULT_SERVER_URL = "http://127.0.0.1:8000"
DEFAULT_OUTPUT_JSON = os.path.join("data", "address_video_results.json")
DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 720


def ensure_tables_exist(conn) -> None:
    """Ensure both `companies` and `videos` tables exist idempotently."""
    enrich_companies.ensure_table_exists(conn)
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
            """
        )
    conn.commit()


def fetch_companies_needing_video(
    conn,
    company_filter: Optional[str] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    Select companies from PostgreSQL that do not yet have a non-empty `video_url`
    in the `videos` table (§2). Uses parameterized `%s` placeholders.
    """
    query = """
        SELECT c.*
        FROM companies c
        LEFT JOIN videos v ON v.company_name = c.company_name
        WHERE (v.company_name IS NULL OR COALESCE(TRIM(v.video_url), '') = '')
    """
    params: List[Any] = []

    if company_filter:
        query += " AND c.company_name = %s"
        params.append(company_filter)

    query += " ORDER BY c.id ASC"

    if limit and limit > 0:
        query += " LIMIT %s"
        params.append(int(limit))

    with conn.cursor() as cur:
        cur.execute(query, tuple(params))
        rows = [dict(row) for row in cur.fetchall()]
    conn.commit()
    return rows


def _has_complete_address(row: Dict[str, Any]) -> bool:
    """Return True if postcode, city, street, and house_no are all non-empty."""
    return all(
        bool(str(row.get(col) or "").strip())
        for col in ("postcode", "city", "street", "house_no")
    )


def _merge_non_empty_address(
    existing: Dict[str, Any],
    extracted: Dict[str, Any],
) -> Dict[str, Optional[str]]:
    """
    Merge extracted address columns into existing DB values without ever
    overwriting columns that are already non-empty (§3).
    """
    merged: Dict[str, Optional[str]] = {}
    for col in ("postcode", "city", "street", "house_no", "country"):
        cur_val = str(existing.get(col) or "").strip()
        if cur_val:
            merged[col] = cur_val
        else:
            ext_val = str(extracted.get(col) or "").strip()
            merged[col] = ext_val or None
    return merged


def ensure_company_address(
    conn,
    company_row: Dict[str, Any],
    api_key: Optional[str] = None,
    model: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Optional[str]]], str, Optional[str]]:
    """
    Ensure `postcode`, `city`, `street`, and `house_no` are present for `company_row`.
    If any is missing, re-runs Task 3 Impressum extraction and fills only missing
    columns back into `companies`. If still incomplete, sets status = 3
    (ADDRESS_INCOMPLETE) and returns (None, 'Impressum', error_reason).
    """
    if _has_complete_address(company_row):
        return (
            {
                "postcode": str(company_row["postcode"]).strip(),
                "city": str(company_row["city"]).strip(),
                "street": str(company_row["street"]).strip(),
                "house_no": str(company_row["house_no"]).strip(),
                "country": str(company_row.get("country") or "Deutschland").strip() or "Deutschland",
            },
            "DB",
            None,
        )

    c_id = company_row["id"]
    c_name = company_row["company_name"]
    print(f"    [~] Address incomplete in DB for '{c_name}'; running Task 3 Impressum fallback...")

    norm_url = impressum.normalize_url(company_row.get("web"))
    if not norm_url:
        enrich_companies._update_company(conn, c_id, status=CompanyStatus.NO_WEBSITE.value)
        return None, "Impressum", "NO_WEBSITE: company web URL is empty"

    try:
        impressum_url = impressum.find_impressum_link(norm_url)
    except Exception as exc:
        enrich_companies._update_company(conn, c_id, status=CompanyStatus.ERROR.value)
        return None, "Impressum", f"Impressum homepage error: {exc}"

    if not impressum_url:
        enrich_companies._update_company(conn, c_id, status=CompanyStatus.NO_IMPRESSUM_LINK_FOUND.value)
        return None, "Impressum", "NO_IMPRESSUM_LINK_FOUND"

    try:
        resp = requests.get(
            impressum_url,
            headers={"User-Agent": impressum.DEFAULT_USER_AGENT},
            timeout=20,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code} fetching {impressum_url}")
        raw_text = impressum.extract_visible_text(resp.text)
    except Exception as exc:
        enrich_companies._update_company(conn, c_id, status=CompanyStatus.ERROR.value, impressum_url=impressum_url)
        return None, "Impressum", f"Impressum fetch error: {exc}"

    optimized_text, _ = impressum.optimize_impressum_text(raw_text)
    effective_key = api_key or os.environ.get("DEEPSEEK_API_KEY")
    if not effective_key:
        enrich_companies._update_company(conn, c_id, status=CompanyStatus.ERROR.value, impressum_url=impressum_url)
        return None, "Impressum", "DEEPSEEK_API_KEY is not set for Impressum fallback"

    try:
        parsed_json = impressum.extract_with_deepseek(
            optimized_text=optimized_text,
            api_key=effective_key,
            model=model,
        )
    except Exception as exc:
        enrich_companies._update_company(conn, c_id, status=CompanyStatus.ERROR.value, impressum_url=impressum_url)
        return None, "Impressum", f"DeepSeek API error: {exc}"

    ext_status, fields = impressum.evaluate_extraction_status(parsed_json, fallback_company_name=c_name)
    merged = _merge_non_empty_address(company_row, fields)

    # Recompute human-readable postal_address if any piece was merged
    parts = []
    street_part = " ".join(filter(None, [merged.get("street"), merged.get("house_no")]))
    if street_part:
        parts.append(street_part)
    city_part = " ".join(filter(None, [merged.get("postcode"), merged.get("city")]))
    if city_part:
        parts.append(city_part)
    if merged.get("country"):
        parts.append(merged["country"])
    merged_postal_address = ", ".join(parts) if parts else fields.get("postal_address")

    is_complete = _has_complete_address(merged)
    new_status = CompanyStatus.OK.value if is_complete else CompanyStatus.ADDRESS_INCOMPLETE.value

    update_kwargs: Dict[str, Any] = {
        "status": new_status,
        "impressum_url": impressum_url,
        "postcode": merged.get("postcode"),
        "city": merged.get("city"),
        "street": merged.get("street"),
        "house_no": merged.get("house_no"),
        "country": merged.get("country"),
        "postal_address": merged_postal_address,
        "raw_json": fields.get("raw_json"),
    }
    for extra_col in ("legal_name", "handelsregister", "vat_number", "phone", "email", "responsible_person"):
        if not str(company_row.get(extra_col) or "").strip() and fields.get(extra_col):
            update_kwargs[extra_col] = fields[extra_col]

    enrich_companies._update_company(conn, c_id, **update_kwargs)

    if not is_complete:
        print(f"    [-] Address still incomplete after Impressum extraction (status={ext_status.value} -> 3).")
        return None, "Impressum", "ADDRESS_INCOMPLETE"

    print(
        f"    [+] Impressum fallback filled address: "
        f"{merged['street']} {merged['house_no']}, {merged['postcode']} {merged['city']}"
    )
    return merged, "Impressum", None


def validate_extension_dir(extension_dir: str) -> str:
    """Validate that `extension_dir` exists and contains `manifest.json`."""
    abs_path = os.path.abspath(extension_dir)
    manifest = os.path.join(abs_path, "manifest.json")
    if not os.path.isfile(manifest):
        raise FileNotFoundError(
            f"QWFV extension manifest.json not found at '{manifest}'. "
            "Download and extract qwfv-integration-chrome-extension-1.0.0.zip first."
        )
    return abs_path


def verify_extension_loaded(context: BrowserContext, page: Optional[Page] = None) -> str:
    """
    Verify that the QWFV Chrome extension is active inside the persistent context.
    Checks MV3 service workers first (if present) and falls back to checking the
    injected `chrome-extension://<id>/css/qAutocomplete.css` resource for
    content-script-only MV3 extensions (such as QWFV 1.0.0).
    """
    for sw in context.service_workers:
        if sw.url.startswith("chrome-extension://"):
            ext_id = sw.url.split("/")[2]
            print(f"[+] QWFV extension service worker active: chrome-extension://{ext_id}")
            return ext_id

    if page is not None:
        try:
            hrefs = page.evaluate(
                """() => Array.from(document.querySelectorAll('link[href^="chrome-extension://"]'))
                    .map(el => el.href)"""
            )
            for href in hrefs or []:
                if href.startswith("chrome-extension://"):
                    ext_id = href.split("/")[2]
                    print(f"[+] QWFV extension content script active: chrome-extension://{ext_id}")
                    return ext_id
        except Exception:
            pass

        try:
            has_qac = page.evaluate(
                """() => document.querySelector('[qautocomplete]') !== null
                    || document.querySelector('.q-autocomplete-suggestions') !== null"""
            )
            if has_qac:
                print("[+] QWFV extension DOM hooks ([qautocomplete]) verified on page.")
                return "content-script-active"
        except Exception:
            pass

    raise RuntimeError(
        "QWFV Chrome extension did not load (neither a chrome-extension:// service worker "
        "nor injected chrome-extension:// resources were detected). Ensure launch_persistent_context "
        "with Playwright's bundled Chromium (headless=False, no --channel chrome/msedge)."
    )


def _is_cloudflare_blocked(page: Page) -> bool:
    """Detect Cloudflare interstitial / anti-bot challenge pages."""
    try:
        title = (page.title() or "").lower()
        if "just a moment" in title or "attention required" in title:
            return True
        return bool(
            page.evaluate(
                """() => (
                    document.querySelector('#challenge-form') !== null ||
                    document.querySelector('#challenge-running') !== null ||
                    document.querySelector('.cf-browser-verification') !== null
                )"""
            )
        )
    except Exception:
        return False


def _dismiss_overlays(page: Page) -> None:
    """Dismiss common German/English cookie banners and popup modals."""
    selectors = [
        "#rupp-cc button:has-text('Alle akzeptieren')",
        "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
        "#onetrust-accept-btn-handler",
        "button[data-testid='uc-accept-all-button']",
        "button:has-text('Alle akzeptieren')",
        "button:has-text('Alles akzeptieren')",
        "button:has-text('Alle Cookies akzeptieren')",
        "button:has-text('Akzeptieren')",
        "button:has-text('Accept all')",
        "button:has-text('Zustimmen')",
        "a:has-text('Alle akzeptieren')",
        ".modal-popup._show button.action-close",
    ]
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible():
                loc.click(timeout=2000)
                time.sleep(0.3)
        except Exception:
            continue

    # Usercentrics Shadow DOM button
    try:
        page.evaluate(
            """() => {
                const uc = document.querySelector('#usercentrics-root');
                if (uc && uc.shadowRoot) {
                    const btn = uc.shadowRoot.querySelector('[data-testid="uc-accept-all-button"]');
                    if (btn) btn.click();
                }
            }"""
        )
    except Exception:
        pass


def _is_magento_cart_populated(page: Page) -> bool:
    """Check Magento `mage-cache-storage` in localStorage (or header cart counter)."""
    try:
        res = page.evaluate(
            """() => {
                try {
                    const raw = localStorage.getItem('mage-cache-storage');
                    if (raw) {
                        const data = JSON.parse(raw);
                        const cart = data && data.cart;
                        if (cart && ((cart.summary_count || 0) > 0 || (cart.items && cart.items.length > 0))) {
                            return true;
                        }
                    }
                } catch (e) {}
                const cnt = document.querySelector('.minicart-wrapper .counter-number');
                if (cnt && parseInt((cnt.textContent || '').trim(), 10) > 0) return true;
                return false;
            }"""
        )
        return bool(res)
    except Exception:
        return False


def _select_required_product_options(page: Page) -> None:
    """Select first available option for Magento configurable swatches or dropdowns."""
    # Swatch attributes
    try:
        groups = page.locator(".swatch-attribute")
        for g_idx in range(groups.count()):
            grp = groups.nth(g_idx)
            if not grp.is_visible():
                continue
            if grp.locator(".swatch-option.selected").count() > 0:
                continue
            opts = grp.locator(".swatch-option:not(.disabled)")
            if opts.count() > 0 and opts.first.is_visible():
                opts.first.click()
                time.sleep(0.2)
    except Exception:
        pass

    # Super-attribute <select> dropdowns
    try:
        selects = page.locator("select.super-attribute-select")
        for s_idx in range(selects.count()):
            sel = selects.nth(s_idx)
            if not sel.is_visible():
                continue
            if sel.input_value():
                continue
            vals = sel.evaluate(
                "el => Array.from(el.options).map(o => o.value).filter(v => v && v !== '')"
            )
            if vals:
                sel.select_option(value=vals[0])
                time.sleep(0.2)
    except Exception:
        pass


def _collect_product_urls(page: Page, base_url: str, max_urls: int = 8) -> List[str]:
    """Collect candidate product detail URLs from the current Magento page."""
    raw_hrefs = page.evaluate(
        """() => {
            const sels = [
                'a.product-item-link',
                '.product-item a.product-item-photo',
                '.products-grid a[href]',
                '.product-items a[href]'
            ];
            const found = [];
            const seen = new Set();
            for (const sel of sels) {
                for (const a of document.querySelectorAll(sel)) {
                    const href = a.getAttribute('href');
                    if (!href || href.startsWith('#') || href.startsWith('javascript:')) continue;
                    if (!seen.has(href)) {
                        seen.add(href);
                        found.push(href);
                    }
                }
            }
            return found;
        }"""
    )
    urls: List[str] = []
    for href in raw_hrefs or []:
        abs_url = urllib.parse.urljoin(base_url, href)
        if abs_url not in urls:
            urls.append(abs_url)
        if len(urls) >= max_urls:
            break
    return urls


def _collect_category_urls(page: Page, base_url: str, max_urls: int = 5) -> List[str]:
    """Collect top-level category URLs from navigation if homepage shows no products."""
    raw_hrefs = page.evaluate(
        """() => {
            const sels = ['nav.navigation a.level-top', 'nav a.level-top', 'header nav a[href]'];
            const found = [];
            const seen = new Set();
            for (const sel of sels) {
                for (const a of document.querySelectorAll(sel)) {
                    const href = a.getAttribute('href');
                    if (!href || href.startsWith('#') || href.startsWith('javascript:')) continue;
                    const lower = href.toLowerCase();
                    if (lower.includes('checkout') || lower.includes('customer') || lower.includes('wishlist')) continue;
                    if (!seen.has(href)) {
                        seen.add(href);
                        found.push(href);
                    }
                }
            }
            return found;
        }"""
    )
    urls: List[str] = []
    for href in raw_hrefs or []:
        abs_url = urllib.parse.urljoin(base_url, href)
        if abs_url not in urls:
            urls.append(abs_url)
        if len(urls) >= max_urls:
            break
    return urls


def navigate_to_checkout_address_form(page: Page, site_url: str) -> address_entry.AddressFormLocators:
    """
    Deterministic Task-4-style Magento navigation:
    open storefront -> dismiss overlays -> add an in-stock product to cart ->
    verify cart in `mage-cache-storage` -> navigate to checkout shipping address form.
    """
    norm_url = impressum.normalize_url(site_url)
    if not norm_url:
        raise RuntimeError("Empty website URL")

    print(f"    [+] Navigating to storefront: {norm_url}")
    page.goto(norm_url, wait_until="domcontentloaded", timeout=45000)
    time.sleep(1.5)
    if _is_cloudflare_blocked(page):
        raise RuntimeError("Blocked by Cloudflare anti-bot interstitial")
    _dismiss_overlays(page)

    # Check if cart already has an item in this persistent profile
    if not _is_magento_cart_populated(page):
        product_urls = _collect_product_urls(page, page.url)
        if not product_urls:
            for cat_url in _collect_category_urls(page, page.url):
                print(f"    [~] Exploring category for products: {cat_url}")
                page.goto(cat_url, wait_until="domcontentloaded", timeout=45000)
                time.sleep(1.2)
                _dismiss_overlays(page)
                product_urls = _collect_product_urls(page, page.url)
                if product_urls:
                    break

        if not product_urls:
            raise RuntimeError("No product links found on storefront or categories")

        added = False
        for p_url in product_urls[:5]:
            print(f"    [~] Opening product page: {p_url}")
            page.goto(p_url, wait_until="domcontentloaded", timeout=45000)
            time.sleep(1.2)
            if _is_cloudflare_blocked(page):
                raise RuntimeError("Blocked by Cloudflare on product page")
            _dismiss_overlays(page)
            _select_required_product_options(page)

            add_btn = None
            btn_deadline = time.time() + 7.0
            while time.time() < btn_deadline:
                for btn_sel in (
                    "#product-addtocart-button",
                    "button.action.tocart",
                    "button[title*='Warenkorb' i]",
                    "button[title*='In den' i]",
                    "button[title*='Add to Cart' i]",
                ):
                    cand = page.locator(btn_sel).first
                    try:
                        if cand.count() > 0 and cand.is_visible() and cand.is_enabled():
                            add_btn = cand
                            break
                    except Exception:
                        continue
                if add_btn is not None:
                    break
                time.sleep(0.3)

            if add_btn is None:
                continue

            add_btn.scroll_into_view_if_needed()
            add_btn.click()

            # Wait up to 10s for Magento cart update
            for _ in range(20):
                if _is_magento_cart_populated(page):
                    added = True
                    break
                time.sleep(0.5)

            if added:
                print("    [+] Verified product added to Magento cart.")
                break

        if not added:
            raise RuntimeError("Could not add any product to Magento cart")

    # Proceed to checkout
    parsed = urllib.parse.urlparse(page.url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    checkout_url = urllib.parse.urljoin(origin, "/checkout/#shipping")
    print(f"    [+] Navigating to checkout: {checkout_url}")
    page.goto(checkout_url, wait_until="domcontentloaded", timeout=35000)
    time.sleep(1.5)
    _dismiss_overlays(page)

    try:
        fields = address_entry.wait_for_address_form(page, timeout_ms=20000)
        return fields
    except Exception:
        # Fallback via /checkout/cart/ -> "Zur Kasse" / "Proceed to Checkout"
        cart_url = urllib.parse.urljoin(origin, "/checkout/cart/")
        print(f"    [~] Direct checkout form not visible; trying cart page: {cart_url}")
        page.goto(cart_url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(1.2)
        _dismiss_overlays(page)
        for c_sel in (
            "button[data-role='proceed-to-checkout']",
            "button.action.primary.checkout",
            "button:has-text('Zur Kasse')",
            "a:has-text('Zur Kasse')",
            "button:has-text('Proceed to Checkout')",
        ):
            btn = page.locator(c_sel).first
            try:
                if btn.count() > 0 and btn.is_visible():
                    btn.click()
                    break
            except Exception:
                continue
        time.sleep(1.5)
        _dismiss_overlays(page)
        return address_entry.wait_for_address_form(page, timeout_ms=25000)


def _load_previously_failed(output_path: Optional[str]) -> Dict[str, Dict[str, Any]]:
    """Return mapping of company_name -> entry for companies that previously failed."""
    if not output_path or not os.path.isfile(output_path):
        return {}
    try:
        with open(output_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            return {}
        return {
            str(item["company_name"]): item
            for item in data
            if isinstance(item, dict)
            and item.get("company_name")
            and item.get("status") in ("failed", "upload_failed")
        }
    except Exception:
        return {}


def _write_results_json(output_path: Optional[str], results: List[Dict[str, Any]]) -> None:
    """Write per-company results JSON, creating parent directories if needed."""
    if not output_path:
        return
    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print(f"\n[*] Results JSON written to: {output_path}")


def process_companies(
    company_filter: Optional[str] = None,
    limit: Optional[int] = None,
    extension_dir: str = DEFAULT_EXTENSION_DIR,
    profile_dir: str = DEFAULT_PROFILE_DIR,
    server_url: str = DEFAULT_SERVER_URL,
    video_dir: str = DEFAULT_VIDEO_DIR,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    stop_on_first: bool = False,
    output_path: Optional[str] = DEFAULT_OUTPUT_JSON,
    no_upload: bool = False,
    clean_profile: bool = False,
    retry_failed: bool = False,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    db_host: Optional[str] = None,
    db_port: Optional[int] = None,
    db_name: Optional[str] = None,
    db_user: Optional[str] = None,
    db_password: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Main orchestration loop for Task 5."""
    ext_path = validate_extension_dir(extension_dir)
    abs_profile_dir = os.path.abspath(profile_dir)
    abs_video_dir = os.path.abspath(video_dir)
    os.makedirs(abs_video_dir, exist_ok=True)

    if clean_profile and os.path.exists(abs_profile_dir):
        shutil.rmtree(abs_profile_dir, ignore_errors=True)

    conn = enrich_companies.get_connection(
        host=db_host,
        port=db_port,
        dbname=db_name,
        user=db_user,
        password=db_password,
    )
    ensure_tables_exist(conn)
    companies = fetch_companies_needing_video(conn, company_filter=company_filter, limit=limit)

    if not companies:
        print("[*] No companies found needing a video.")
        conn.close()
        _write_results_json(output_path, [])
        return []

    prev_failed = {} if (retry_failed or company_filter) else _load_previously_failed(output_path)
    results: List[Dict[str, Any]] = []
    ready_items: List[Tuple[Dict[str, Any], Dict[str, Optional[str]], str]] = []

    try:
        # Pre-validate addresses and skip unrecordable / previously failed rows before launching Chromium
        for comp in companies:
            c_name = comp["company_name"]
            if c_name in prev_failed:
                prev_entry = dict(prev_failed[c_name])
                results.append(prev_entry)
                print(
                    f"[-] Skipping '{c_name}': previously failed ({prev_entry.get('error') or 'failed'}). "
                    "Use --retry-failed or --company to retry."
                )
                continue

            if (
                not company_filter
                and comp.get("status") in (
                    CompanyStatus.NO_IMPRESSUM_LINK_FOUND.value,
                    CompanyStatus.ADDRESS_INCOMPLETE.value,
                    CompanyStatus.NO_WEBSITE.value,
                )
                and not _has_complete_address(comp)
            ):
                results.append(
                    {
                        "company_name": c_name,
                        "status": "skipped_incomplete_address",
                        "video_path": None,
                        "video_url": None,
                        "address_source": "DB",
                        "country": "Deutschland",
                        "city_autofilled": False,
                        "city_suggested": False,
                        "street_suggested": False,
                        "error": f"Company status={comp.get('status')} with incomplete address/website",
                    }
                )
                print(f"[-] Skipping '{c_name}': incomplete address/website (status={comp.get('status')}).")
                continue

            addr, addr_source, addr_err = ensure_company_address(
                conn,
                comp,
                api_key=api_key,
                model=model,
            )
            if addr is None:
                results.append(
                    {
                        "company_name": c_name,
                        "status": "skipped_incomplete_address",
                        "video_path": None,
                        "video_url": None,
                        "address_source": addr_source,
                        "country": "Deutschland",
                        "city_autofilled": False,
                        "city_suggested": False,
                        "street_suggested": False,
                        "error": addr_err,
                    }
                )
                print(f"[-] Skipping '{c_name}': {addr_err}")
                continue

            ready_items.append((comp, addr, addr_source))

        if not ready_items:
            print("[*] No eligible companies ready to record (all recorded, incomplete, or previously failed).")
            _write_results_json(output_path, results)
            return results

        print(f"[*] Found {len(ready_items)} eligible company row(s) to record.")

        with sync_playwright() as p:
            viewport_w = max(int(width), 1440)
            viewport_h = max(int(height), 900)
            context = p.chromium.launch_persistent_context(
                abs_profile_dir,
                headless=False,
                args=[
                    f"--disable-extensions-except={ext_path}",
                    f"--load-extension={ext_path}",
                    "--disable-blink-features=AutomationControlled",
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
                viewport={"width": viewport_w, "height": viewport_h},
            )
            try:
                for idx, (comp, addr, addr_source) in enumerate(ready_items, start=1):
                    c_id = comp["id"]
                    c_name = comp["company_name"]
                    print(f"\n[{idx}/{len(ready_items)}] Processing '{c_name}' (id={c_id})")

                    entry: Dict[str, Any] = {
                        "company_name": c_name,
                        "status": "pending",
                        "video_path": None,
                        "video_url": None,
                        "address_source": addr_source,
                        "country": "Deutschland",
                        "city_autofilled": False,
                        "city_suggested": False,
                        "street_suggested": False,
                        "error": None,
                    }

                    page = context.pages[-1] if context.pages else context.new_page()
                    recording_started = False
                    safe_name = _sanitize_filename(c_name)
                    video_path = os.path.join(abs_video_dir, f"{safe_name}_address.webm")
                    if os.path.exists(video_path):
                        os.remove(video_path)

                    try:
                        # Step 4: Add product to cart & reach checkout address form
                        fields = navigate_to_checkout_address_form(page, comp.get("web") or "")
                        fields.country.scroll_into_view_if_needed()
                        qwfv_ready = address_entry.wait_for_qwfv_hooks(fields, timeout_ms=6000)
                        if not qwfv_ready:
                            print("    [!] Warning: QWFV qautocomplete attribute not detected before timeout; continuing.")
                        time.sleep(0.3)

                        # Verify QWFV extension is loaded on this page
                        verify_extension_loaded(context, page=page)

                        # Step 5: Start per-page Screencast ONLY now when form is visible
                        page = context.pages[-1]
                        page.screencast.show_actions(cursor="pointer", duration=600)
                        page.screencast.start(
                            path=str(video_path),
                            size={"width": int(width), "height": int(height)},
                        )
                        recording_started = True
                        print(f"    [+] Screencast started -> {video_path}")

                        # Step 6: Execute deterministic address-entry scenario
                        scenario_res = address_entry.run_address_entry_scenario(
                            page=page,
                            postcode=addr["postcode"] or "",
                            city=addr["city"] or "",
                            street=addr["street"] or "",
                            house_no=addr["house_no"] or "",
                            country="Deutschland",
                            log_fn=print,
                        )
                        entry["country"] = scenario_res["country"]
                        entry["city_autofilled"] = scenario_res["city_autofilled"]
                        entry["city_suggested"] = scenario_res["city_suggested"]
                        entry["street_suggested"] = scenario_res["street_suggested"]
                        entry["final_values"] = scenario_res["final_values"]

                    except Exception as run_err:
                        entry["status"] = "failed"
                        entry["error"] = str(run_err)
                        print(f"    [!] Error during checkout/recording for '{c_name}': {run_err}", file=sys.stderr)
                    finally:
                        if recording_started:
                            try:
                                page.screencast.stop()
                                print(f"    [+] Screencast stopped: {video_path}")
                            except Exception as stop_err:
                                print(f"    [!] Error stopping screencast: {stop_err}", file=sys.stderr)

                    if entry["status"] == "pending":
                        if not os.path.isfile(video_path) or os.path.getsize(video_path) == 0:
                            entry["status"] = "failed"
                            entry["error"] = "Screencast video file was not written"
                        else:
                            try:
                                rel_vp = os.path.relpath(video_path).replace("\\", "/")
                            except ValueError:
                                rel_vp = video_path
                            entry["video_path"] = rel_vp
                            # Step 7: Upload video to web service & update companies table
                            if not no_upload and server_url:
                                try:
                                    uploaded_url = UploadVideo(
                                        server_url=server_url,
                                        video_path=video_path,
                                        company_name=c_name,
                                        auto_process=False,
                                    )
                                    entry["video_url"] = uploaded_url
                                    print(f"    [+] Uploaded video -> {uploaded_url}")
                                except Exception as up_err:
                                    entry["status"] = "upload_failed"
                                    entry["error"] = f"Upload failed: {up_err}"
                                    print(f"    [!] Upload error for '{c_name}': {up_err}", file=sys.stderr)

                            if entry["status"] == "pending":
                                enrich_companies._update_company(
                                    conn,
                                    c_id,
                                    status=CompanyStatus.OK.value,
                                    postcode=addr["postcode"],
                                    city=addr["city"],
                                    street=addr["street"],
                                    house_no=addr["house_no"],
                                    country=addr["country"],
                                )
                                entry["status"] = "success"

                    results.append(entry)
                    if stop_on_first and entry["status"] == "success":
                        print("[*] Stopping after first successful company (--stop-on-first).")
                        break
            finally:
                try:
                    context.close()
                except Exception:
                    pass
    finally:
        conn.close()

    _write_results_json(output_path, results)
    return results


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Pre-parse `--env-file`, load dotenv, and parse Task 5 CLI arguments."""
    pre_parser = argparse.ArgumentParser(add_help=False)
    pre_parser.add_argument("--env-file", default=None, help="Path to .env file")
    pre_args, remaining = pre_parser.parse_known_args(argv)

    default_env = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", ".env")
    env_path = pre_args.env_file or os.environ.get("QWFV_ENV_FILE") or default_env
    if os.path.exists(env_path):
        load_dotenv(env_path)
    else:
        load_dotenv()

    parser = argparse.ArgumentParser(
        description="Record Magento checkout postal-address entry with the QWFV Chrome extension (Task 5)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--company", default=os.environ.get("QWFV_COMPANY"), help="Process a single company by name")
    parser.add_argument(
        "--limit",
        type=int,
        default=int(os.environ["QWFV_LIMIT"]) if os.environ.get("QWFV_LIMIT") else None,
        help="Process at most N companies",
    )
    parser.add_argument(
        "--extension-dir",
        default=os.environ.get("QWFV_EXTENSION_DIR", DEFAULT_EXTENSION_DIR),
        help="Path to unpacked QWFV Chrome extension directory (containing manifest.json)",
    )
    parser.add_argument(
        "--profile-dir",
        default=os.environ.get("QWFV_PROFILE_DIR", DEFAULT_PROFILE_DIR),
        help="Persistent Chromium user_data_dir (Chrome profile)",
    )
    parser.add_argument(
        "--server",
        default=os.environ.get("QWFV_SERVER", os.environ.get("SERVER_URL", DEFAULT_SERVER_URL)),
        help="Task 1 web service base URL",
    )
    parser.add_argument(
        "--video-dir",
        default=os.environ.get("QWFV_VIDEO_DIR", DEFAULT_VIDEO_DIR),
        help="Local directory to save recorded .webm videos",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=int(os.environ.get("QWFV_WIDTH", str(DEFAULT_WIDTH))),
        help="Screencast video width",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=int(os.environ.get("QWFV_HEIGHT", str(DEFAULT_HEIGHT))),
        help="Screencast video height",
    )
    parser.add_argument(
        "--stop-on-first",
        action="store_true",
        default=os.environ.get("QWFV_STOP_ON_FIRST", "").lower() in ("1", "true", "yes"),
        help="Stop after the first successfully recorded company",
    )
    parser.add_argument(
        "--output",
        default=os.environ.get("QWFV_OUTPUT", DEFAULT_OUTPUT_JSON),
        help="Path to write per-company results JSON",
    )
    parser.add_argument("--no-upload", action="store_true", help="Skip uploading recorded video to web service")
    parser.add_argument("--clean-profile", action="store_true", help="Delete Chrome profile dir before starting")
    parser.add_argument("--retry-failed", action="store_true", help="Retry companies that previously failed in output JSON")
    parser.add_argument("--env-file", default=env_path, help="Path to .env file")
    parser.add_argument("--api-key", default=None, help="DeepSeek API key override for Impressum fallback")
    parser.add_argument("--model", default=None, help="DeepSeek model override for Impressum fallback")
    parser.add_argument("--db-host", default=None, help="PostgreSQL host")
    parser.add_argument("--db-port", type=int, default=None, help="PostgreSQL port")
    parser.add_argument("--db-name", default=None, help="PostgreSQL database name")
    parser.add_argument("--db-user", default=None, help="PostgreSQL username")
    parser.add_argument("--db-password", default=None, help="PostgreSQL password")

    return parser.parse_args(remaining)


def main() -> None:
    import psycopg2

    args = parse_args()
    try:
        process_companies(
            company_filter=args.company,
            limit=args.limit,
            extension_dir=args.extension_dir,
            profile_dir=args.profile_dir,
            server_url=args.server,
            video_dir=args.video_dir,
            width=args.width,
            height=args.height,
            stop_on_first=args.stop_on_first,
            output_path=args.output,
            no_upload=args.no_upload,
            clean_profile=args.clean_profile,
            retry_failed=args.retry_failed,
            api_key=args.api_key,
            model=args.model,
            db_host=args.db_host,
            db_port=args.db_port,
            db_name=args.db_name,
            db_user=args.db_user,
            db_password=args.db_password,
        )
    except psycopg2.OperationalError as db_err:
        db_host = args.db_host or os.environ.get("DB_HOST", "localhost")
        db_port = args.db_port or os.environ.get("DB_PORT", "5432")
        print(
            f"\n[!] Не удалось подключиться к PostgreSQL ({db_host}:{db_port}): {db_err}\n"
            "[*] Убедитесь, что Docker Desktop запущен и поднят стек контейнеров:\n"
            "    scripts\\docker_setup.bat\n"
            "    или: docker compose --env-file config/.env -f docker/docker-compose.yml up -d",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
