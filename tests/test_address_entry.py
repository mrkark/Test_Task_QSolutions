"""
Unit and Playwright DOM tests for Task 5 (address_entry.py & capture_address_video.py).
"""

from unittest.mock import MagicMock, patch

import pytest
from playwright.sync_api import sync_playwright

import address_entry
import capture_address_video
from impressum import CompanyStatus


# ---------------------------------------------------------------------------
# 1. Pure matching and street formatting tests
# ---------------------------------------------------------------------------


def test_match_suggestion_index_exact_val_and_text():
    candidates = [
        {"val": "Albersloher Weg", "text": "Albersloher Weg, Münster"},
        {"val": "Am Mittelhafen", "text": "Am Mittelhafen, Münster"},
    ]
    assert address_entry.match_suggestion_index(candidates, "  am mittelhafen  ") == 1
    assert address_entry.match_suggestion_index(candidates, "Albersloher Weg") == 0
    assert address_entry.match_suggestion_index(candidates, "Nonexistent") is None


def test_match_suggestion_index_generic_comma_and_street_normalization():
    generic = [
        {"val": None, "text": "Diegelsberger Straße, 73061 Ebersbach"},
        {"val": None, "text": "Hauptstraße, 73061 Ebersbach"},
    ]
    assert address_entry.match_suggestion_index(generic, "hauptstraße") == 1
    # Strict mode rejects abbreviation mismatch
    assert (
        address_entry.match_suggestion_index(generic, "Diegelsbergerstr.", allow_street_normalization=False)
        is None
    )
    # Street normalization matches Str. <-> Straße
    assert (
        address_entry.match_suggestion_index(generic, "Diegelsbergerstr.", allow_street_normalization=True)
        == 0
    )


def test_compute_street_with_house_no():
    assert address_entry.compute_street_with_house_no("Am Mittelhafen", "56") == (" 56", "Am Mittelhafen 56")
    assert address_entry.compute_street_with_house_no("Am Mittelhafen ", "56") == ("56", "Am Mittelhafen 56")
    assert address_entry.compute_street_with_house_no("Am Mittelhafen 56", "56") == ("", "Am Mittelhafen 56")
    assert address_entry.compute_street_with_house_no("Hauptstraße", "12a") == (" 12a", "Hauptstraße 12a")


# ---------------------------------------------------------------------------
# 2. DB query, address merge, and Impressum fallback tests
# ---------------------------------------------------------------------------


def test_merge_non_empty_address_preserves_existing():
    existing = {
        "postcode": "48155",
        "city": "Münster",
        "street": None,
        "house_no": "",
        "country": "Deutschland",
    }
    extracted = {
        "postcode": "99999",
        "city": "OtherCity",
        "street": "Am Mittelhafen",
        "house_no": "56",
        "country": "Germany",
    }
    merged = capture_address_video._merge_non_empty_address(existing, extracted)
    assert merged["postcode"] == "48155"
    assert merged["city"] == "Münster"
    assert merged["street"] == "Am Mittelhafen"
    assert merged["house_no"] == "56"
    assert merged["country"] == "Deutschland"


def test_fetch_companies_needing_video_uses_parameterized_sql():
    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur
    cur.fetchall.return_value = [{"id": 1, "company_name": "ACME GmbH"}]

    rows = capture_address_video.fetch_companies_needing_video(
        conn, company_filter="ACME GmbH", limit=5
    )
    assert len(rows) == 1
    assert rows[0]["company_name"] == "ACME GmbH"

    executed_sql, executed_params = cur.execute.call_args[0]
    assert "LEFT JOIN videos" in executed_sql
    assert "c.company_name = %s" in executed_sql
    assert "LIMIT %s" in executed_sql
    assert executed_params == ("ACME GmbH", 5)


def test_ensure_company_address_from_db_skips_impressum():
    conn = MagicMock()
    row = {
        "id": 1,
        "company_name": "DB Ready GmbH",
        "postcode": "48155",
        "city": "Münster",
        "street": "Am Mittelhafen",
        "house_no": "56",
        "country": "Deutschland",
        "web": "https://example.de",
    }
    addr, source, err = capture_address_video.ensure_company_address(conn, row)
    assert source == "DB"
    assert err is None
    assert addr["postcode"] == "48155"
    assert addr["house_no"] == "56"


@patch("capture_address_video.enrich_companies._update_company")
@patch("capture_address_video.impressum.extract_with_deepseek")
@patch("capture_address_video.requests.get")
@patch("capture_address_video.impressum.find_impressum_link")
def test_ensure_company_address_impressum_fallback_and_incomplete(
    mock_find_link, mock_req_get, mock_deepseek, mock_update_company
):
    conn = MagicMock()
    mock_find_link.return_value = "https://example.de/impressum"
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.text = "<html><body><p>Impressum Example GmbH, Am Mittelhafen 56, 48155 Münster</p></body></html>"
    mock_req_get.return_value = mock_resp

    # Case A: Impressum completes missing street/house_no without overwriting postcode
    mock_deepseek.return_value = {
        "company_name": "Example GmbH",
        "postal_address": {
            "street": "Am Mittelhafen",
            "house_no": "56",
            "postcode": "00000",
            "city": "Münster",
            "country": "Deutschland",
        },
    }
    row_a = {
        "id": 2,
        "company_name": "Example GmbH",
        "postcode": "48155",
        "city": "Münster",
        "street": None,
        "house_no": None,
        "country": None,
        "web": "example.de",
    }
    addr, source, err = capture_address_video.ensure_company_address(conn, row_a, api_key="sk-test")
    assert source == "Impressum"
    assert err is None
    assert addr["postcode"] == "48155"  # existing non-empty preserved
    assert addr["street"] == "Am Mittelhafen"
    assert addr["house_no"] == "56"

    # Case B: Still missing house_no -> status = 3 (ADDRESS_INCOMPLETE)
    mock_deepseek.return_value = {
        "company_name": "Incomplete GmbH",
        "postal_address": {
            "street": "Hauptstr.",
            "house_no": None,
            "postcode": "10115",
            "city": "Berlin",
            "country": "Deutschland",
        },
    }
    row_b = {
        "id": 3,
        "company_name": "Incomplete GmbH",
        "postcode": None,
        "city": None,
        "street": None,
        "house_no": None,
        "country": None,
        "web": "incomplete.de",
    }
    addr_b, source_b, err_b = capture_address_video.ensure_company_address(conn, row_b, api_key="sk-test")
    assert addr_b is None
    assert source_b == "Impressum"
    assert err_b == "ADDRESS_INCOMPLETE"
    assert mock_update_company.call_args.kwargs["status"] == CompanyStatus.ADDRESS_INCOMPLETE.value


# ---------------------------------------------------------------------------
# 3. End-to-end Playwright DOM tests against synthetic Magento/QWFV HTML
# ---------------------------------------------------------------------------


MOCK_CHECKOUT_HTML = """<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>Mock Magento Checkout</title></head>
<body>
<form class="form-shipping-address">
  <select name="country_id">
    <option value="US">United States</option>
    <option value="DE">Deutschland</option>
  </select>
  <input name="postcode" id="postcode" />
  <input name="city" id="city" />
  <input name="street[0]" id="street0" />
</form>
<div id="city-sugs" class="q-autocomplete-suggestions" style="display:none; position:absolute; top:120px; left:20px;">
  <div class="q-autocomplete-container"></div>
</div>
<div id="street-sugs" class="q-autocomplete-suggestions" style="display:none; position:absolute; top:160px; left:20px;">
  <div class="q-autocomplete-container"></div>
</div>
<script>
const autofillEnabled = __AUTOFILL_ENABLED__;
const pc = document.getElementById('postcode');
const city = document.getElementById('city');
const street = document.getElementById('street0');
const cityBox = document.getElementById('city-sugs');
const streetBox = document.getElementById('street-sugs');

pc.addEventListener('keyup', () => {
  if (autofillEnabled && pc.value.trim() === '48155') {
    city.value = 'Münster';
  }
});

city.addEventListener('keyup', () => {
  const q = city.value.trim().toLowerCase();
  const cont = cityBox.querySelector('.q-autocomplete-container');
  cont.innerHTML = '';
  if (q.length >= 2 && 'ebersbach'.startsWith(q)) {
    const item = document.createElement('div');
    item.className = 'q-autocomplete-suggestion';
    item.setAttribute('val', 'Ebersbach');
    item.textContent = '73061 Ebersbach';
    item.addEventListener('mousedown', (e) => {
      e.preventDefault();
      city.value = 'Ebersbach';
      cityBox.style.display = 'none';
    });
    cont.appendChild(item);
    cityBox.style.display = 'block';
  } else {
    cityBox.style.display = 'none';
  }
});

street.addEventListener('keyup', () => {
  const q = street.value.trim().toLowerCase();
  const cont = streetBox.querySelector('.q-autocomplete-container');
  cont.innerHTML = '';
  if (q.length >= 2 && 'am mittelhafen'.startsWith(q)) {
    const item = document.createElement('div');
    item.className = 'q-autocomplete-suggestion';
    item.setAttribute('val', 'Am Mittelhafen');
    item.textContent = 'Am Mittelhafen, Münster';
    item.addEventListener('mousedown', (e) => {
      e.preventDefault();
      street.value = 'Am Mittelhafen';
      streetBox.style.display = 'none';
    });
    cont.appendChild(item);
    streetBox.style.display = 'block';
  } else {
    streetBox.style.display = 'none';
  }
});
</script>
</body>
</html>"""


@pytest.mark.parametrize("autofill_enabled,postcode,city,expected_autofilled,expected_city_sug", [
    (True, "48155", "Münster", True, False),
    (False, "73061", "Ebersbach", False, True),
])
def test_run_address_entry_scenario_mock_dom(
    autofill_enabled, postcode, city, expected_autofilled, expected_city_sug
):
    html = MOCK_CHECKOUT_HTML.replace("__AUTOFILL_ENABLED__", "true" if autofill_enabled else "false")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.set_content(html)

        res = address_entry.run_address_entry_scenario(
            page=page,
            postcode=postcode,
            city=city,
            street="Am Mittelhafen",
            house_no="56",
            country="Deutschland",
            pause_min_ms=50,
            pause_max_ms=60,
            autofill_timeout_ms=600,
        )
        browser.close()

    assert res["country"] == "Deutschland"
    assert res["city_autofilled"] is expected_autofilled
    assert res["city_suggested"] is expected_city_sug
    assert res["street_suggested"] is True
    assert res["final_values"]["postcode"] == postcode
    assert res["final_values"]["city"] == city
    assert res["final_values"]["street"] == "Am Mittelhafen 56"


@patch("capture_address_video.sync_playwright")
@patch("capture_address_video.enrich_companies.get_connection")
@patch("capture_address_video.validate_extension_dir", return_value="extensions/mock")
def test_process_companies_skips_failed_and_incomplete_before_launching_browser(
    mock_ext, mock_get_conn, mock_pw, tmp_path
):
    out_file = tmp_path / "results.json"
    out_file.write_text(
        '[{"company_name": "Failed Shop", "status": "failed", "error": "No product links"}]',
        encoding="utf-8",
    )

    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur
    # 1) ensure_tables_exist, 2) fetch_companies_needing_video
    cur.fetchall.return_value = [
        {"id": 1, "company_name": "Failed Shop", "web": "https://failed.de", "status": 0},
        {"id": 2, "company_name": "No Web Corp", "web": "", "status": 5},
    ]
    mock_get_conn.return_value = conn

    results = capture_address_video.process_companies(
        output_path=str(out_file),
        retry_failed=False,
    )

    mock_pw.assert_not_called()
    assert len(results) == 2
    assert results[0]["company_name"] == "Failed Shop"
    assert results[0]["status"] == "failed"
    assert results[1]["company_name"] == "No Web Corp"
    assert results[1]["status"] == "skipped_incomplete_address"
