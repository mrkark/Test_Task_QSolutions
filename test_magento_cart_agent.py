"""
Unit tests for magento_cart_agent.py
"""

import json
import os
import tempfile
import pytest

from magento_cart_agent import (
    normalize_url,
    read_urls,
    extract_host,
    hosts_match,
    normalize_magento_cart_json,
    build_task_prompt,
    resolve_llm_model,
)


def test_normalize_url():
    # Empty and comment lines
    assert normalize_url("") == ""
    assert normalize_url("   ") == ""
    assert normalize_url("# comment line") == ""
    assert normalize_url("   # indented comment") == ""

    # Bare domains
    assert normalize_url("rupp-onlineshop.de") == "https://rupp-onlineshop.de"
    assert normalize_url("  samenfest.de  ") == "https://samenfest.de"

    # Already formatted URLs
    assert normalize_url("http://schmuckshopping.de") == "http://schmuckshopping.de"
    assert normalize_url("https://senso-care.de/products") == "https://senso-care.de/products"


def test_read_urls():
    content = """# Header comment
rupp-onlineshop.de

samenfest.de
   # inline comment
https://schmuckshopping.de/test
"""
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as tf:
        tf.write(content)
        tf_name = tf.name

    try:
        urls = read_urls(tf_name)
        assert len(urls) == 3
        assert urls[0] == "https://rupp-onlineshop.de"
        assert urls[1] == "https://samenfest.de"
        assert urls[2] == "https://schmuckshopping.de/test"
    finally:
        os.remove(tf_name)


def test_hosts_match():
    assert hosts_match("https://rupp-onlineshop.de/checkout", "https://rupp-onlineshop.de")
    assert hosts_match("https://www.rupp-onlineshop.de/p/1", "https://rupp-onlineshop.de")
    assert hosts_match("https://sub.shop.de/cart", "https://shop.de")
    assert not hosts_match("https://rupp-onlineshop.de", "https://samenfest.de")
    assert not hosts_match("", "https://example.com")


def test_normalize_magento_cart_json():
    # Not found / empty
    empty_res = json.loads(normalize_magento_cart_json(None))
    assert empty_res["in_cart"] is False
    assert empty_res["summary_count"] == 0
    assert empty_res["skus"] == []

    not_found = json.loads(normalize_magento_cart_json({"found": False}))
    assert not_found["in_cart"] is False

    # Valid cart with items
    valid_data = {
        "found": True,
        "cart": {
            "summary_count": 2,
            "items_count": 2,
            "subtotalAmount": "29.90",
            "items": [
                {"product_sku": "SKU-001", "name": "Item 1"},
                {"sku": "SKU-002", "name": "Item 2"},
            ],
        },
    }
    valid_res = json.loads(normalize_magento_cart_json(valid_data))
    assert valid_res["in_cart"] is True
    assert valid_res["summary_count"] == 2
    assert valid_res["items_count"] == 2
    assert valid_res["subtotal"] == 29.90
    assert valid_res["skus"] == ["SKU-001", "SKU-002"]

    # Cart with summary_count 0 and no items
    empty_cart = {
        "found": True,
        "cart": {
            "summary_count": 0,
            "items_count": 0,
            "items": [],
        },
    }
    empty_cart_res = json.loads(normalize_magento_cart_json(empty_cart))
    assert empty_cart_res["in_cart"] is False


def test_build_task_prompt():
    prompt = build_task_prompt("https://rupp-onlineshop.de")
    assert "https://rupp-onlineshop.de" in prompt
    assert "verify_magento_cart" in prompt
    assert "Cloudflare" in prompt
    assert "Detect & inspect" in prompt
    assert "Overlays" in prompt
    assert "Add to cart" in prompt
    assert "Checkout" in prompt
    assert "shipping address form" in prompt


def test_resolve_llm_model():
    # DeepSeek auto detection or explicit
    os.environ["DEEPSEEK_API_KEY"] = "sk-test"
    model = resolve_llm_model("deepseek", None, None)
    assert model == "deepseek:deepseek-flash"

    custom_model = resolve_llm_model("deepseek", "deepseek-chat", None)
    assert custom_model == "deepseek:deepseek-chat"

    openai_model = resolve_llm_model("openai", "gpt-4o-mini", None)
    assert openai_model == "openai:gpt-4o-mini"
