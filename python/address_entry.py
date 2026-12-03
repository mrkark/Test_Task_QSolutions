#!/usr/bin/env python3
"""
Deterministic Checkout Address-Entry Scenario & QWFV Suggestion Detector (Task 5).

Kept separate from browser/DB/upload orchestration so the matching, normalization,
house-number appending, and suggestion-list detection logic can be unit tested
independently.
"""

from __future__ import annotations

import random
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from playwright.sync_api import Locator, Page

# Default QWFV Chrome extension suggestion DOM selectors (inspected from content.bundle.js)
QWFV_SUGGESTION_CONTAINER_SELECTOR = ".q-autocomplete-suggestions"
QWFV_SUGGESTION_ITEM_SELECTOR = ".q-autocomplete-suggestion"

# Generic fallback selectors for non-QWFV or custom shop suggestion dropdowns
GENERIC_SUGGESTION_SELECTORS: Tuple[str, ...] = (
    '[role="option"]',
    '[role="listbox"] li',
    'ul.ui-autocomplete li',
    '.pac-container .pac-item',
)

# Timing constants (ms) required by Task 5 specification
LETTER_PAUSE_MIN_MS = 500
LETTER_PAUSE_MAX_MS = 700
AUTOFILL_POLL_TIMEOUT_MS = 2500
AUTOFILL_POLL_INTERVAL_MS = 150


@dataclass
class AddressFormLocators:
    """Playwright locators for the checkout shipping/delivery address form."""

    country: Locator
    postcode: Locator
    city: Locator
    street: Locator
    house_no: Optional[Locator] = None


def normalize_text(value: Optional[str]) -> str:
    """Trim, collapse internal whitespace, and lowercase a string."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip().lower()


def normalize_street_for_fuzzy(value: Optional[str]) -> str:
    """
    Normalize German street names for fallback matching (e.g. 'Str.' vs 'Straße').
    Used only when an exact trimmed case-insensitive match is not present.
    """
    text = normalize_text(value)
    if not text:
        return ""
    text = re.sub(r"straße\b", "str", text)
    text = re.sub(r"strasse\b", "str", text)
    text = re.sub(r"str\.", "str", text)
    text = re.sub(r"platz\b", "pl", text)
    text = re.sub(r"pl\.", "pl", text)
    return re.sub(r"[^a-z0-9äöüß]+", "", text)


def match_suggestion_index(
    candidates: Sequence[Any],
    target_value: str,
    allow_street_normalization: bool = False,
) -> Optional[int]:
    """
    Match `target_value` against a sequence of suggestion candidates.

    Each candidate may be a string or a dict with optional `'val'` and `'text'` keys
    (QWFV stores the clean City/Street value in the `val` attribute and a formatted
    label like `'Am Mittelhafen, Münster'` in `text`).

    Matching order:
    1. Exact trimmed case-insensitive match against `val` or full `text`.
    2. Exact trimmed case-insensitive match against the primary segment before `','`
       when `val` is absent (for generic autocomplete lists).
    3. Optional German street abbreviation normalization (`str.` / `straße` / `strasse`).
    """
    target_norm = normalize_text(target_value)
    if not target_norm or not candidates:
        return None

    parsed: List[Tuple[str, str]] = []
    for item in candidates:
        if isinstance(item, dict):
            val_norm = normalize_text(item.get("val"))
            txt_norm = normalize_text(item.get("text"))
        else:
            val_norm = ""
            txt_norm = normalize_text(str(item))
        parsed.append((val_norm, txt_norm))

    # Pass 1: exact trimmed case-insensitive match
    for idx, (val_norm, txt_norm) in enumerate(parsed):
        if val_norm == target_norm or txt_norm == target_norm:
            return idx

    # Pass 2: primary segment before comma (e.g. "Musterstraße, 80331 München")
    for idx, (val_norm, txt_norm) in enumerate(parsed):
        if not val_norm and "," in txt_norm:
            head = txt_norm.split(",", 1)[0].strip()
            if head == target_norm:
                return idx

    # Pass 3: German street abbreviation normalization fallback
    if allow_street_normalization:
        target_fuzzy = normalize_street_for_fuzzy(target_value)
        if target_fuzzy:
            for idx, (val_norm, txt_norm) in enumerate(parsed):
                cand_str = val_norm or (txt_norm.split(",", 1)[0].strip() if "," in txt_norm else txt_norm)
                if normalize_street_for_fuzzy(cand_str) == target_fuzzy:
                    return idx

    return None


def compute_street_with_house_no(current_street: str, house_no: str) -> Tuple[str, str]:
    """
    Compute the suffix to type when appending `house_no` after a selected street name.
    Returns `(text_to_append, expected_full_value)`.
    """
    street_clean = (current_street or "").rstrip()
    house_clean = (house_no or "").strip()
    if not house_clean:
        return "", current_street or ""

    # Avoid duplicating house number if the suggestion already included it
    if street_clean and re.search(rf"(?:^|\s){re.escape(house_clean)}$", street_clean, re.IGNORECASE):
        return "", street_clean

    if not street_clean:
        return house_clean, house_clean

    if (current_street or "").endswith(" "):
        return house_clean, f"{street_clean} {house_clean}"
    return f" {house_clean}", f"{street_clean} {house_clean}"


def _first_visible(page: Page, selectors: Sequence[str], timeout_ms: int = 0) -> Optional[Locator]:
    """Return the first visible locator matching any selector in `selectors`."""
    deadline = time.time() + (timeout_ms / 1000.0)
    while True:
        for sel in selectors:
            loc = page.locator(sel)
            try:
                count = loc.count()
            except Exception:
                count = 0
            for i in range(count):
                cand = loc.nth(i)
                try:
                    if cand.is_visible():
                        return cand
                except Exception:
                    continue
        if time.time() >= deadline:
            return None
        time.sleep(0.15)


def find_address_form_fields(page: Page) -> AddressFormLocators:
    """
    Locate visible shipping/delivery address form controls on Magento 2 or generic checkouts.
    Raises RuntimeError if any mandatory field (country, postcode, city, street) is missing.
    """
    country_loc = _first_visible(
        page,
        [
            'form.form-shipping-address select[name="country_id"]',
            '.shipping-new-address-form select[name="country_id"]',
            'form.form-address-edit select[name="country_id"]',
            'select[name="country_id"]',
            'select[name*="country" i]',
            'input[name*="country" i]',
        ],
    )
    postcode_loc = _first_visible(
        page,
        [
            'form.form-shipping-address input[name="postcode"]',
            '.shipping-new-address-form input[name="postcode"]',
            'form.form-address-edit input[name="postcode"]',
            'input[name="postcode"]',
            'input[name*="postcode" i]',
            'input[name*="zip" i]',
            'input[name*="plz" i]',
        ],
    )
    city_loc = _first_visible(
        page,
        [
            'form.form-shipping-address input[name="city"]',
            '.shipping-new-address-form input[name="city"]',
            'form.form-address-edit input[name="city"]',
            'input[name="city"]',
            'input[name*="city" i]',
            'input[name*="ort" i]',
        ],
    )
    street_loc = _first_visible(
        page,
        [
            'form.form-shipping-address input[name="street[0]"]',
            '.shipping-new-address-form input[name="street[0]"]',
            'form.form-address-edit input[name="street[]"]',
            'input[name="street[0]"]',
            'input[name="street[]"]',
            'input[name="street"]',
            'input[name*="street" i]',
            'input[name*="strasse" i]',
        ],
    )
    # Dedicated house-number field only (do NOT treat Magento street[1] as house_no)
    house_no_loc = _first_visible(
        page,
        [
            'form.form-shipping-address input[name*="house" i]',
            'form.form-shipping-address input[name*="hausnummer" i]',
            'input[name="house_no"]',
            'input[name="house_number"]',
            'input[name="housenumber"]',
            'input[name="hausnummer"]',
            'input[name="hnr"]',
        ],
    )

    missing = []
    if country_loc is None:
        missing.append("country")
    if postcode_loc is None:
        missing.append("postcode")
    if city_loc is None:
        missing.append("city")
    if street_loc is None:
        missing.append("street")

    if missing:
        raise RuntimeError(f"Checkout address form fields not visible: {', '.join(missing)}")

    return AddressFormLocators(
        country=country_loc,
        postcode=postcode_loc,
        city=city_loc,
        street=street_loc,
        house_no=house_no_loc,
    )


def wait_for_address_form(page: Page, timeout_ms: int = 25000) -> AddressFormLocators:
    """
    Wait until the checkout shipping/delivery address form is visible, scroll it
    into view, and return its AddressFormLocators.
    """
    deadline = time.time() + (timeout_ms / 1000.0)
    last_err: Optional[Exception] = None
    while time.time() < deadline:
        try:
            fields = find_address_form_fields(page)
            fields.country.scroll_into_view_if_needed()
            return fields
        except Exception as exc:
            last_err = exc
            time.sleep(0.3)
    raise RuntimeError(f"Timed out waiting for checkout address form: {last_err}")


def wait_for_qwfv_hooks(
    fields: AddressFormLocators,
    timeout_ms: int = 6000,
) -> bool:
    """
    Wait briefly until the QWFV extension finishes binding (`qautocomplete="on"`)
    to the checkout address inputs so typing triggers autofill/autocomplete reliably.
    """
    deadline = time.time() + (timeout_ms / 1000.0)
    while time.time() < deadline:
        try:
            for loc in (fields.postcode, fields.city, fields.street):
                if loc.get_attribute("qautocomplete") == "on":
                    return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


def _click_locator_with_mouse(page: Page, locator: Locator) -> None:
    """Scroll locator into view and click it with a real mouse movement + click."""
    locator.scroll_into_view_if_needed()
    box = locator.bounding_box()
    if box and box["width"] > 0 and box["height"] > 0:
        cx = box["x"] + box["width"] / 2.0
        cy = box["y"] + box["height"] / 2.0
        page.mouse.move(cx, cy, steps=12)
        time.sleep(0.1)
    locator.click()


def set_country_deutschland(
    page: Page,
    country_locator: Locator,
    target_country: str = "Deutschland",
) -> str:
    """
    Set the checkout country field to Deutschland (Germany) and confirm its value.
    Supports native `<select>` (selecting DE / Deutschland / Germany) and text inputs.
    """
    country_locator.scroll_into_view_if_needed()
    tag_name = (country_locator.evaluate("el => el.tagName") or "").upper()

    if tag_name == "SELECT":
        options = country_locator.evaluate(
            """el => Array.from(el.options).map(o => ({
                value: o.value,
                text: (o.textContent || '').trim(),
                selected: o.selected
            }))"""
        )
        chosen_value = None
        chosen_label = None
        target_lower = target_country.strip().lower()
        preferred_names = [target_lower, "deutschland", "germany"]

        for opt in options:
            val_l = (opt.get("value") or "").strip().lower()
            txt_l = (opt.get("text") or "").strip().lower()
            if val_l in ("de", "deu") or txt_l in preferred_names:
                chosen_value = opt["value"]
                chosen_label = opt["text"]
                break

        if chosen_value is None:
            for opt in options:
                txt_l = (opt.get("text") or "").strip().lower()
                if "deutschland" in txt_l or "germany" in txt_l:
                    chosen_value = opt["value"]
                    chosen_label = opt["text"]
                    break

        if chosen_value is None:
            raise RuntimeError("Could not find 'Deutschland' / 'DE' option in country <select>.")

        # Move mouse over control so screencast pointer tracks the interaction
        box = country_locator.bounding_box()
        if box and box["width"] > 0 and box["height"] > 0:
            page.mouse.move(box["x"] + box["width"] / 2.0, box["y"] + box["height"] / 2.0, steps=10)

        current_val = country_locator.input_value()
        if current_val != chosen_value:
            country_locator.select_option(value=chosen_value)
            country_locator.dispatch_event("change")
            time.sleep(0.3)

        confirmed_val = country_locator.input_value()
        if confirmed_val != chosen_value:
            raise RuntimeError(
                f"Failed to confirm country selection: expected '{chosen_value}', got '{confirmed_val}'"
            )
        return chosen_label or confirmed_val

    # Non-select country input fallback
    _click_locator_with_mouse(page, country_locator)
    country_locator.fill("")
    page.keyboard.type(target_country, delay=60)
    time.sleep(0.3)
    return country_locator.input_value().strip()


def find_visible_suggestion_locator(
    page: Page,
    target_value: str,
    container_selector: str = QWFV_SUGGESTION_CONTAINER_SELECTOR,
    item_selector: str = QWFV_SUGGESTION_ITEM_SELECTOR,
    fallback_selectors: Sequence[str] = GENERIC_SUGGESTION_SELECTORS,
    allow_street_normalization: bool = False,
) -> Optional[Locator]:
    """
    Search visible suggestion dropdowns for an option matching `target_value`.
    Inspects the configured QWFV selector first, then falls back to generic selectors.
    """
    # 1. Primary QWFV suggestion container(s)
    containers = page.locator(container_selector)
    try:
        container_count = containers.count()
    except Exception:
        container_count = 0

    for c_idx in range(container_count):
        container = containers.nth(c_idx)
        try:
            if not container.is_visible():
                continue
        except Exception:
            continue

        items = container.locator(item_selector)
        try:
            item_count = items.count()
        except Exception:
            item_count = 0
        if item_count == 0:
            continue

        candidates: List[Dict[str, Optional[str]]] = []
        visible_indices: List[int] = []
        for i in range(item_count):
            item = items.nth(i)
            try:
                if not item.is_visible():
                    continue
                val_attr = item.get_attribute("val")
                txt = item.inner_text()
                candidates.append({"val": val_attr, "text": txt})
                visible_indices.append(i)
            except Exception:
                continue

        matched_pos = match_suggestion_index(
            candidates,
            target_value,
            allow_street_normalization=allow_street_normalization,
        )
        if matched_pos is not None:
            return items.nth(visible_indices[matched_pos])

    # 2. Generic fallback selectors
    for sel in fallback_selectors:
        items = page.locator(sel)
        try:
            item_count = items.count()
        except Exception:
            item_count = 0
        if item_count == 0:
            continue

        candidates = []
        visible_indices = []
        for i in range(item_count):
            item = items.nth(i)
            try:
                if not item.is_visible():
                    continue
                val_attr = item.get_attribute("val") or item.get_attribute("data-value")
                txt = item.inner_text()
                candidates.append({"val": val_attr, "text": txt})
                visible_indices.append(i)
            except Exception:
                continue

        matched_pos = match_suggestion_index(
            candidates,
            target_value,
            allow_street_normalization=allow_street_normalization,
        )
        if matched_pos is not None:
            return items.nth(visible_indices[matched_pos])

    return None


def _clear_input_if_needed(page: Page, input_locator: Locator) -> None:
    """Clear an input field cleanly without leaving stale text."""
    try:
        if input_locator.input_value():
            input_locator.click()
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
            time.sleep(0.1)
    except Exception:
        pass


def type_letter_by_letter_and_select(
    page: Page,
    input_locator: Locator,
    target_value: str,
    pause_min_ms: int = LETTER_PAUSE_MIN_MS,
    pause_max_ms: int = LETTER_PAUSE_MAX_MS,
    container_selector: str = QWFV_SUGGESTION_CONTAINER_SELECTOR,
    item_selector: str = QWFV_SUGGESTION_ITEM_SELECTOR,
    allow_street_normalization: bool = False,
    log_fn: Optional[Callable[[str], None]] = None,
) -> bool:
    """
    Click `input_locator`, type `target_value` one character at a time with a
    500-700 ms pause after every letter, check the suggestion list after each
    letter, and select the matching suggestion with a real mouse click.
    Returns True if a suggestion was selected from the dropdown.
    """
    _click_locator_with_mouse(page, input_locator)
    _clear_input_if_needed(page, input_locator)

    for idx, ch in enumerate(target_value):
        page.keyboard.type(ch)
        pause_sec = random.randint(pause_min_ms, pause_max_ms) / 1000.0
        time.sleep(pause_sec)

        match_loc = find_visible_suggestion_locator(
            page,
            target_value,
            container_selector=container_selector,
            item_selector=item_selector,
            allow_street_normalization=allow_street_normalization,
        )
        if match_loc is not None:
            if log_fn:
                log_fn(f"    [+] Suggestion matched '{target_value}' after {idx + 1} char(s); clicking option.")
            _click_locator_with_mouse(page, match_loc)
            time.sleep(0.4)
            return True

    # One final check after a brief settle in case the network response arrived right after the last letter
    time.sleep(0.4)
    match_loc = find_visible_suggestion_locator(
        page,
        target_value,
        container_selector=container_selector,
        item_selector=item_selector,
        allow_street_normalization=allow_street_normalization,
    )
    if match_loc is not None:
        if log_fn:
            log_fn(f"    [+] Suggestion matched '{target_value}' after full input; clicking option.")
        _click_locator_with_mouse(page, match_loc)
        time.sleep(0.4)
        return True

    if log_fn:
        log_fn(f"    [!] No suggestion matched '{target_value}' in dropdown; keeping typed value.")
    return False


def run_address_entry_scenario(
    page: Page,
    postcode: str,
    city: str,
    street: str,
    house_no: str,
    country: str = "Deutschland",
    container_selector: str = QWFV_SUGGESTION_CONTAINER_SELECTOR,
    item_selector: str = QWFV_SUGGESTION_ITEM_SELECTOR,
    pause_min_ms: int = LETTER_PAUSE_MIN_MS,
    pause_max_ms: int = LETTER_PAUSE_MAX_MS,
    autofill_timeout_ms: int = AUTOFILL_POLL_TIMEOUT_MS,
    log_fn: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """
    Execute the Task 5 §6 address-entry scenario in strict order:
    1. Set country = Deutschland and confirm.
    2. Move mouse to postcode input, click it, and type postcode.
    3. Poll city input briefly; if autofilled, skip step 4.
    4. If not autofilled, type city letter-by-letter (500-700 ms pause/letter) and click suggestion.
    5. Type street letter-by-letter (500-700 ms pause/letter) and click suggestion.
    6. Append ' ' + house_no to street (or fill dedicated house-number field).
    7. Leave unrelated fields untouched and never submit the order.
    """
    fields = wait_for_address_form(page)

    # 1. Country = Deutschland
    confirmed_country = set_country_deutschland(page, fields.country, target_country=country)
    if log_fn:
        log_fn(f"    [+] Country confirmed: {confirmed_country}")
    time.sleep(0.3)

    # 2. Enter postcode (mouse move + click + type)
    _click_locator_with_mouse(page, fields.postcode)
    _clear_input_if_needed(page, fields.postcode)
    for ch in postcode.strip():
        page.keyboard.type(ch)
        time.sleep(random.uniform(0.08, 0.14))
    if log_fn:
        log_fn(f"    [+] Typed postcode: {postcode.strip()}")

    # 3. Check city autofill (poll asynchronously)
    city_autofilled = False
    city_suggested = False
    poll_deadline = time.time() + (autofill_timeout_ms / 1000.0)
    while time.time() < poll_deadline:
        try:
            current_city = fields.city.input_value().strip()
        except Exception:
            current_city = ""
        if current_city:
            city_autofilled = True
            if log_fn:
                log_fn(f"    [+] City autofilled by extension: '{current_city}'")
            break
        time.sleep(AUTOFILL_POLL_INTERVAL_MS / 1000.0)

    # 4. City by letters (only if not autofilled)
    if not city_autofilled:
        if log_fn:
            log_fn(f"    [~] City not autofilled; typing '{city}' letter by letter...")
        city_suggested = type_letter_by_letter_and_select(
            page,
            fields.city,
            city.strip(),
            pause_min_ms=pause_min_ms,
            pause_max_ms=pause_max_ms,
            container_selector=container_selector,
            item_selector=item_selector,
            allow_street_normalization=False,
            log_fn=log_fn,
        )

    # 5. Street by letters
    if log_fn:
        log_fn(f"    [~] Typing street '{street}' letter by letter...")
    street_suggested = type_letter_by_letter_and_select(
        page,
        fields.street,
        street.strip(),
        pause_min_ms=pause_min_ms,
        pause_max_ms=pause_max_ms,
        container_selector=container_selector,
        item_selector=item_selector,
        allow_street_normalization=True,
        log_fn=log_fn,
    )

    # 6. House number
    house_clean = house_no.strip()
    if house_clean:
        if fields.house_no is not None:
            if log_fn:
                log_fn(f"    [+] Filling dedicated house-number field: '{house_clean}'")
            _click_locator_with_mouse(page, fields.house_no)
            _clear_input_if_needed(page, fields.house_no)
            for ch in house_clean:
                page.keyboard.type(ch)
                time.sleep(random.uniform(0.08, 0.14))
        else:
            try:
                current_street = fields.street.input_value()
            except Exception:
                current_street = ""
            suffix, _ = compute_street_with_house_no(current_street, house_clean)
            if suffix:
                if log_fn:
                    log_fn(f"    [+] Appending house number '{suffix}' to street '{current_street}'")
                _click_locator_with_mouse(page, fields.street)
                page.keyboard.press("End")
                time.sleep(0.1)
                for ch in suffix:
                    page.keyboard.type(ch)
                    time.sleep(random.uniform(0.08, 0.14))

    time.sleep(1.0)

    final_values = {
        "country": confirmed_country,
        "postcode": fields.postcode.input_value() if fields.postcode else "",
        "city": fields.city.input_value() if fields.city else "",
        "street": fields.street.input_value() if fields.street else "",
        "house_no": fields.house_no.input_value() if fields.house_no else house_clean,
    }

    return {
        "country": confirmed_country,
        "city_autofilled": city_autofilled,
        "city_suggested": city_suggested,
        "street_suggested": street_suggested,
        "final_values": final_values,
    }
