"""
Magento Cart Agent (Internship Task 4)
--------------------------------------
An autonomous AI browser agent built with Browser-Use (1.0.6) and Playwright Chromium over CDP.
It navigates e-commerce storefronts, detects shop platform and anti-bot protection, handles cookie
overlays, finds and adds products to cart, verifies Magento cart state in localStorage, and navigates
to checkout to capture the delivery/shipping address form screenshot.

Architecture:
1. Launcher: Launches Playwright Chromium with persistent context over CDP (remote debugging port).
2. CDP Bridge: Attaches Browser-Use to the running browser session over CDP.
3. Custom Tool: `verify_magento_cart` reads `mage-cache-storage` from page localStorage over CDP.
4. Agent & LLM: Orchestrates DeepSeek (via pydantic-ai deepseek provider) with autonomous task prompt.
5. Loop & Independent Verification: Iterates URLs, checks ground truth cart state independently,
   detects Cloudflare/platforms, and captures checkout screenshots.
"""

import argparse
import asyncio
import json
import logging
import os
import re
import shutil
import tempfile
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

import httpx
from dotenv import load_dotenv
from playwright.async_api import BrowserContext, Playwright, async_playwright

from browser_use import Agent, Browser, Tools

# Configure logger
logger = logging.getLogger("magento_cart_agent")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)

# Module-level variables for custom tool scoping & CDP communication
CURRENT_TARGET_URL: str = ""
CURRENT_CDP_PORT: int = 9222


# ---------------------------------------------------------------------------
# 1. URL Normalization and Input Reading
# ---------------------------------------------------------------------------

def normalize_url(url: str) -> str:
    """
    Normalize raw URL string:
    - strip leading/trailing whitespace
    - ignore blank lines and comments starting with '#'
    - prepend 'https://' if no protocol scheme is specified
    """
    cleaned = url.strip()
    if not cleaned or cleaned.startswith("#"):
        return ""
    return cleaned if "://" in cleaned else "https://" + cleaned


def read_urls(filepath: str) -> List[str]:
    """Read and normalize URLs from a text file (one URL per line)."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"URLs file not found: {filepath}")

    urls = []
    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            norm = normalize_url(line)
            if norm:
                urls.append(norm)
    return urls


def extract_host(url: str) -> str:
    """Extract lowercase hostname without leading www."""
    try:
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def hosts_match(url1: str, url2: str) -> bool:
    """
    Check if two URLs belong to the same host/domain,
    handling subdomains and www.
    """
    h1 = extract_host(url1)
    h2 = extract_host(url2)
    if not h1 or not h2:
        return False
    return h1 == h2 or h1.endswith("." + h2) or h2.endswith("." + h1)


# ---------------------------------------------------------------------------
# 2. CDP Port Readiness & Browser Launcher
# ---------------------------------------------------------------------------

async def poll_cdp_ready(port: int, timeout_sec: float = 15.0) -> bool:
    """Poll http://127.0.0.1:<port>/json/version until CDP WebSocket endpoint answers."""
    endpoint = f"http://127.0.0.1:{port}/json/version"
    start_time = time.time()
    while time.time() - start_time < timeout_sec:
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(endpoint, timeout=1.0)
                if resp.status_code == 200:
                    return True
        except Exception:
            pass
        await asyncio.sleep(0.2)
    return False


async def launch_cdp_browser(
    playwright: Playwright,
    port: int,
    user_data_dir: Optional[str] = None,
    channel: Optional[str] = None,
    executable_path: Optional[str] = None,
    headless: bool = False,
    proxy_url: Optional[str] = None,
    user_agent: Optional[str] = None,
    stealth_js_path: Optional[str] = None,
    cookies_path: Optional[str] = None,
) -> Tuple[BrowserContext, Optional[str]]:
    """
    Launch persistent Chromium context exposing remote debugging port for CDP.
    Returns (BrowserContext, temp_profile_dir_to_cleanup).
    """
    temp_dir_to_cleanup = None
    if not user_data_dir:
        temp_dir_to_cleanup = tempfile.mkdtemp(prefix="playwright_profile_")
        effective_profile_dir = temp_dir_to_cleanup
    else:
        effective_profile_dir = user_data_dir

    chromium_args = [
        f"--remote-debugging-port={port}",
        "--remote-allow-origins=*",
        "--disable-blink-features=AutomationControlled",
        "--no-first-run",
        "--no-default-browser-check",
    ]

    launch_kwargs: Dict[str, Any] = {
        "args": chromium_args,
        "headless": headless,
        "viewport": {"width": 1280, "height": 800},
    }

    if channel:
        launch_kwargs["channel"] = channel
    if executable_path:
        launch_kwargs["executable_path"] = executable_path
    if user_agent:
        launch_kwargs["user_agent"] = user_agent
    else:
        launch_kwargs["user_agent"] = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )

    if proxy_url:
        parsed_proxy = urllib.parse.urlparse(proxy_url)
        proxy_config: Dict[str, str] = {
            "server": f"{parsed_proxy.scheme}://{parsed_proxy.hostname}:{parsed_proxy.port or 80}"
        }
        if parsed_proxy.username:
            proxy_config["username"] = parsed_proxy.username
        if parsed_proxy.password:
            proxy_config["password"] = parsed_proxy.password
        launch_kwargs["proxy"] = proxy_config

    logger.info(
        f"Launching persistent Chromium context on CDP port {port} "
        f"(profile: {effective_profile_dir}, channel: {channel or 'default'}, headless: {headless})"
    )
    context = await playwright.chromium.launch_persistent_context(
        effective_profile_dir,
        **launch_kwargs,
    )

    # Apply stealth scripts to hide automation markers
    stealth_script = """
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
    Object.defineProperty(navigator, 'languages', { get: () => ['de-DE', 'de', 'en-US', 'en'] });
    Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
    """
    await context.add_init_script(stealth_script)

    if stealth_js_path and os.path.exists(stealth_js_path):
        with open(stealth_js_path, "r", encoding="utf-8") as sf:
            custom_stealth = sf.read()
            await context.add_init_script(custom_stealth)

    # Optional cookies injection
    if cookies_path and os.path.exists(cookies_path):
        try:
            with open(cookies_path, "r", encoding="utf-8") as cf:
                cookies = json.load(cf)
                if isinstance(cookies, list):
                    await context.add_cookies(cookies)
                    logger.info(f"Injected {len(cookies)} cookies from {cookies_path}")
        except Exception as e:
            logger.warning(f"Could not load cookies from {cookies_path}: {e}")

    # Ensure CDP port is answering before returning
    logger.info(f"Waiting for CDP endpoint on 127.0.0.1:{port}...")
    if not await poll_cdp_ready(port):
        raise RuntimeError(f"CDP endpoint http://127.0.0.1:{port}/json/version did not answer in time.")
    logger.info(f"CDP endpoint http://127.0.0.1:{port} is ready!")

    return context, temp_dir_to_cleanup


# ---------------------------------------------------------------------------
# 3. Custom Tool: verify_magento_cart
# ---------------------------------------------------------------------------

def normalize_magento_cart_json(eval_result: Optional[Dict[str, Any]]) -> str:
    """Normalize raw JavaScript localStorage query result into a clean JSON string."""
    if not eval_result or not eval_result.get("found"):
        return json.dumps({
            "in_cart": False,
            "summary_count": 0,
            "items_count": 0,
            "subtotal": 0,
            "skus": [],
            "message": "mage-cache-storage key not found or empty in localStorage",
        })

    cart = eval_result.get("cart") or {}
    summary_count = int(cart.get("summary_count") or 0)
    items = cart.get("items") or []
    items_count = int(cart.get("items_count") or len(items))

    skus: List[str] = []
    for item in items:
        sku = item.get("product_sku") or item.get("sku")
        if sku:
            skus.append(str(sku))

    subtotal = cart.get("subtotalAmount")
    if subtotal is None:
        subtotal = cart.get("subtotal") or 0
    if isinstance(subtotal, str):
        cleaned_num = re.sub(r"[^\d.,]", "", subtotal).replace(",", ".")
        try:
            subtotal = float(cleaned_num)
        except ValueError:
            pass

    in_cart = (summary_count > 0) or (len(items) > 0) or (items_count > 0)

    normalized = {
        "in_cart": in_cart,
        "summary_count": summary_count,
        "items_count": items_count,
        "subtotal": subtotal,
        "skus": skus,
    }
    return json.dumps(normalized)


async def inspect_magento_cart_over_cdp(cdp_port: int, current_target_url: str) -> str:
    """
    Connects to the shared browser over CDP, scopes to pages matching
    current_target_url, evaluates `localStorage.getItem('mage-cache-storage')`,
    and returns a normalized JSON string.
    """
    async with async_playwright() as p:
        cdp_browser = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
        try:
            pages = [pg for ctx in cdp_browser.contexts for pg in ctx.pages]
            # Match host allowing subdomains/www
            matching_pages = [pg for pg in pages if hosts_match(pg.url, current_target_url)]

            if not matching_pages:
                matching_pages = [pg for pg in pages if pg.url and not pg.url.startswith("about:")]

            if not matching_pages:
                return json.dumps({
                    "in_cart": False,
                    "summary_count": 0,
                    "items_count": 0,
                    "subtotal": 0,
                    "skus": [],
                    "message": "No matching browser page found for host.",
                })

            js_code = """(() => {
                const raw = localStorage.getItem('mage-cache-storage');
                if (raw == null) return { found: false };
                try {
                    const data = JSON.parse(raw);
                    return { found: true, cart: (data && data.cart) ? data.cart : null };
                } catch(e) {
                    return { found: false, error: e.toString() };
                }
            })()"""

            best_result: Optional[Dict[str, Any]] = None
            for pg in reversed(matching_pages):
                try:
                    res = await pg.evaluate(js_code)
                    if res and res.get("found") and res.get("cart"):
                        best_result = res
                        break
                    elif res and res.get("found"):
                        best_result = res
                except Exception:
                    continue

            return normalize_magento_cart_json(best_result)
        finally:
            await cdp_browser.close()


def register_magento_cart_tool(tools: Tools) -> None:
    """Register the verify_magento_cart custom action with Browser-Use Tools."""
    @tools.action(
        "Verify the Magento shopping cart. Reads the 'mage-cache-storage' key from the "
        "page's localStorage and reports whether an item is actually in the cart. Call this "
        "after clicking 'Add to Cart' to confirm the item landed in the cart. Returns JSON "
        "with 'in_cart', 'summary_count', 'items_count', 'subtotal' and 'skus'."
    )
    async def verify_magento_cart() -> str:
        logger.info(f"Custom tool verify_magento_cart called for host: {CURRENT_TARGET_URL}")
        return await inspect_magento_cart_over_cdp(CURRENT_CDP_PORT, CURRENT_TARGET_URL)


# ---------------------------------------------------------------------------
# 4. Independent Platform, Cloudflare & Checkout Inspections
# ---------------------------------------------------------------------------

async def inspect_shop_and_cloudflare_state(cdp_port: int, current_target_url: str) -> Dict[str, Any]:
    """
    Independently inspect active page over CDP for shop platform markers
    and Cloudflare interstitial / anti-bot challenges.
    """
    async with async_playwright() as p:
        cdp_browser = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
        try:
            pages = [pg for ctx in cdp_browser.contexts for pg in ctx.pages]
            matching_pages = [pg for pg in pages if hosts_match(pg.url, current_target_url)]
            if not matching_pages:
                matching_pages = [pg for pg in pages if pg.url and not pg.url.startswith("about:")]

            if not matching_pages:
                return {"platform": "Unknown", "cloudflare": False, "page_url": ""}

            page = matching_pages[-1]
            title = ""
            try:
                title = await page.title()
            except Exception:
                pass

            # Inspect cookies
            cookies = []
            try:
                cookies = await page.context.cookies()
            except Exception:
                pass

            has_cf_cookies = any(
                c.get("name") in ("__cf_bm", "cf_clearance") for c in cookies
            )

            # Evaluate DOM markers and HTTP/title markers
            eval_js = """(() => {
                const html = document.documentElement ? document.documentElement.outerHTML : '';
                const title = document.title || '';
                
                // Cloudflare challenge markers
                const hasCfChallenge = (
                    title.includes('Just a moment') ||
                    title.includes('Attention Required') ||
                    document.querySelector('#challenge-form') !== null ||
                    document.querySelector('#challenge-running') !== null ||
                    document.querySelector('.cf-browser-verification') !== null
                );
                
                // Shopify markers
                const isShopify = (
                    typeof window.Shopify !== 'undefined' ||
                    html.includes('cdn.shopify.com') ||
                    html.includes('Powered by Shopify') ||
                    Object.keys(localStorage).some(k => k.startsWith('shopify:'))
                );
                
                // WooCommerce markers
                const isWoo = (
                    html.includes('/wp-content/') ||
                    html.includes('woocommerce') ||
                    (document.body && document.body.classList.contains('woocommerce'))
                );
                
                // Shopware markers
                const isShopware = (
                    typeof window.shopware !== 'undefined' ||
                    html.includes('shopware') ||
                    document.querySelector('meta[name="generator"][content*="Shopware"]') !== null
                );
                
                // JTL markers
                const isJTL = (
                    html.includes('jtl-') ||
                    document.querySelector('meta[name="generator"][content*="JTL"]') !== null
                );
                
                // Magento markers
                const isMagento = (
                    localStorage.getItem('mage-cache-storage') !== null ||
                    html.includes('mage/cookies') ||
                    html.includes('Magento_') ||
                    typeof window.checkout !== 'undefined'
                );
                
                return {
                    cf_challenge: hasCfChallenge,
                    shopify: isShopify,
                    woo: isWoo,
                    shopware: isShopware,
                    jtl: isJTL,
                    magento: isMagento
                };
            })()"""

            dom_info = {"cf_challenge": False, "shopify": False, "woo": False, "shopware": False, "jtl": False, "magento": False}
            try:
                res = await page.evaluate(eval_js)
                if isinstance(res, dict):
                    dom_info.update(res)
            except Exception:
                pass

            is_cloudflare = dom_info.get("cf_challenge") or (
                "Just a moment" in title or "Attention Required" in title
            )

            detected_platform = "Unknown"
            if dom_info.get("magento"):
                detected_platform = "Magento"
            elif dom_info.get("shopify"):
                detected_platform = "Shopify"
            elif dom_info.get("woo"):
                detected_platform = "WooCommerce"
            elif dom_info.get("shopware"):
                detected_platform = "Shopware"
            elif dom_info.get("jtl"):
                detected_platform = "JTL"

            return {
                "platform": detected_platform,
                "cloudflare": is_cloudflare,
                "title": title,
                "page_url": page.url,
            }
        finally:
            await cdp_browser.close()


async def capture_checkout_screenshot(
    cdp_port: int,
    current_target_url: str,
    screenshot_dir: str,
    index: int,
) -> Optional[str]:
    """
    Finds the checkout page over CDP, takes a screenshot, and saves it
    to `checkout_screenshots/<NN>_<domain>.png`. Returns saved relative path.
    """
    os.makedirs(screenshot_dir, exist_ok=True)
    domain = extract_host(current_target_url) or "unknown_domain"
    safe_domain = re.sub(r"[^\w\-.]", "_", domain)
    filename = f"{index:02d}_{safe_domain}.png"
    filepath = os.path.join(screenshot_dir, filename)

    async with async_playwright() as p:
        cdp_browser = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
        try:
            pages = [pg for ctx in cdp_browser.contexts for pg in ctx.pages]
            matching_pages = [pg for pg in pages if hosts_match(pg.url, current_target_url)]
            if not matching_pages:
                matching_pages = [pg for pg in pages if pg.url and not pg.url.startswith("about:")]

            if not matching_pages:
                logger.warning("No page found to capture checkout screenshot.")
                return None

            # Prioritize pages whose URL contains checkout keywords
            checkout_keywords = ("checkout", "onepage", "kasse", "cassa", "order", "warenkorb", "cart")
            selected_page = None
            for pg in reversed(matching_pages):
                url_lower = pg.url.lower()
                if any(kw in url_lower for kw in checkout_keywords):
                    selected_page = pg
                    break

            if not selected_page:
                selected_page = matching_pages[-1]

            logger.info(f"Capturing checkout screenshot from page: {selected_page.url}")
            # Give page a short moment for address elements to render
            await asyncio.sleep(1.0)
            await selected_page.screenshot(path=filepath, full_page=False)
            logger.info(f"Saved checkout screenshot to: {filepath}")
            return filepath.replace("\\", "/")
        except Exception as e:
            logger.error(f"Failed to capture checkout screenshot: {e}")
            return None
        finally:
            await cdp_browser.close()


# ---------------------------------------------------------------------------
# 5. Task Prompt Builder
# ---------------------------------------------------------------------------

def build_task_prompt(target_url: str) -> str:
    """
    Build the required autonomous instructions for the Browser-Use agent.
    No if/else on URL type in Python — the agent inspects and classifies the page itself.
    """
    return f"""Navigate to {target_url} and execute the shopping and checkout flow following these explicit instructions:

1. Detect & inspect:
   - First determine the shop platform (Magento vs Shopify / WooCommerce / Shopware / JTL / other) and whether Cloudflare is protecting the site ("Just a moment...", CAPTCHA interstitial, __cf_bm cookie, HTTP 403).
   - Determine what kind of page you landed on (homepage, category grid, product page, search/CMS/cart/error page). Look at the page, do not assume.
   - If Cloudflare blocks you or a CAPTCHA interstitial is displayed, report "blocked by Cloudflare" and finish immediately — do not retry endlessly or burn steps.

2. Overlays:
   - Dismiss cookie banners, consent managers (Usercentrics, CookieFirst, eRecht24, etc.), newsletter popups, age/region gates, and chat widgets.
   - Prefer "Accept all" / "Alle akzeptieren" / "Alles akzeptieren" / "Zustimmen". Any valid dismissal method is fine.
   - Re-check and dismiss overlays after every navigation.
   - A hard CAPTCHA or mandatory login wall is a reported blocker.

3. Add to cart:
   - If you landed on a category listing or homepage, open any available in-stock product first.
   - From the product page, select any required options (such as size, color, quantity if mandatory) and click "Add to Cart" ("In den Warenkorb", "In Cart", etc.).

4. Verify:
   - Call verify_magento_cart as a tool / function call (NOT as Python code).
   - Only consider add-to-cart successful after verify_magento_cart returns {{"in_cart": true, ...}}.
   - If the platform is NOT Magento (e.g., Shopify, WooCommerce, Shopware, JTL), verify_magento_cart will legitimately return in_cart: false (there is no mage-cache-storage) — report the detected platform (e.g. "Platform: Shopify") and finish instead of fabricating a Magento cart.

5. Checkout:
   - After a verified cart (or adding on non-Magento), open the cart and proceed to checkout ("Proceed to Checkout" / "Zur Kasse" / "Checkout" / "Kasse").
   - Reach the step that shows the delivery / shipping address form (with fields like email, name, street, ZIP/PLZ, city, country, phone).
   - DO NOT fill in the form fields.
   - Scroll the shipping address form clearly into view, leave the browser on that checkout page, and finish.
"""


# ---------------------------------------------------------------------------
# 6. LLM Model Resolution
# ---------------------------------------------------------------------------

def resolve_llm_model(llm_choice: str, model_arg: Optional[str], api_key: Optional[str]) -> str:
    """
    Resolve model string for Browser-Use Agent.
    Routes through pydantic-ai provider format: e.g. 'deepseek:deepseek-flash'.
    """
    if api_key:
        if llm_choice in ("deepseek", "auto") and not os.environ.get("DEEPSEEK_API_KEY"):
            os.environ["DEEPSEEK_API_KEY"] = api_key
        elif llm_choice == "openai" and not os.environ.get("OPENAI_API_KEY"):
            os.environ["OPENAI_API_KEY"] = api_key
        elif llm_choice == "anthropic" and not os.environ.get("ANTHROPIC_API_KEY"):
            os.environ["ANTHROPIC_API_KEY"] = api_key
        elif llm_choice == "google" and not os.environ.get("GEMINI_API_KEY"):
            os.environ["GEMINI_API_KEY"] = api_key

    chosen_llm = llm_choice.lower()
    if chosen_llm == "auto":
        if os.environ.get("DEEPSEEK_API_KEY"):
            chosen_llm = "deepseek"
        elif os.environ.get("OPENAI_API_KEY"):
            chosen_llm = "openai"
        elif os.environ.get("ANTHROPIC_API_KEY"):
            chosen_llm = "anthropic"
        elif os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
            chosen_llm = "google"
        else:
            chosen_llm = "deepseek"

    if chosen_llm == "deepseek":
        target_model = model_arg or os.environ.get("MAGENTO_MODEL") or "deepseek-flash"
        if not target_model.startswith("deepseek:"):
            return f"deepseek:{target_model}"
        return target_model
    elif chosen_llm == "openai":
        target_model = model_arg or os.environ.get("MAGENTO_MODEL") or "gpt-4o"
        return target_model if target_model.startswith("openai:") else f"openai:{target_model}"
    elif chosen_llm == "anthropic":
        target_model = model_arg or os.environ.get("MAGENTO_MODEL") or "claude-3-5-sonnet-latest"
        return target_model if target_model.startswith("anthropic:") else f"anthropic:{target_model}"
    elif chosen_llm == "google":
        target_model = model_arg or os.environ.get("MAGENTO_MODEL") or "gemini-2.0-flash"
        return target_model if target_model.startswith("google:") else f"google:{target_model}"
    else:
        return model_arg or "deepseek:deepseek-flash"


# ---------------------------------------------------------------------------
# 7. Orchestration Loop
# ---------------------------------------------------------------------------

async def run_agent_loop(args: argparse.Namespace) -> List[Dict[str, Any]]:
    """Run the orchestration loop over all target URLs."""
    global CURRENT_TARGET_URL, CURRENT_CDP_PORT
    CURRENT_CDP_PORT = args.cdp_port

    urls = read_urls(args.urls)
    logger.info(f"Loaded {len(urls)} URLs to process from {args.urls}")
    if not urls:
        logger.warning("No valid URLs found in file.")
        return []

    model_string = resolve_llm_model(args.llm, args.model, args.api_key)
    logger.info(f"Resolved LLM model string: {model_string}")

    # Set up Browser-Use Tools and register custom verify_magento_cart tool
    tools = Tools()
    register_magento_cart_tool(tools)

    results: List[Dict[str, Any]] = []
    temp_dir_to_cleanup: Optional[str] = None
    browser_context: Optional[BrowserContext] = None
    bu_browser: Optional[Browser] = None

    async with async_playwright() as playwright:
        try:
            # Step 1: Launch Playwright Chromium persistent context over CDP
            browser_context, temp_dir_to_cleanup = await launch_cdp_browser(
                playwright=playwright,
                port=args.cdp_port,
                user_data_dir=args.profile_dir,
                channel=args.channel,
                executable_path=args.executable_path,
                headless=args.headless,
                proxy_url=args.proxy,
                user_agent=args.user_agent,
                stealth_js_path=args.stealth_js,
                cookies_path=args.cookies,
            )

            # Step 2: Attach Browser-Use over CDP with keep_alive=True
            bu_browser = Browser(
                cdp_url=f"http://127.0.0.1:{args.cdp_port}",
                keep_alive=True,
            )

            # Step 3: Iterate through URLs
            for idx, target_url in enumerate(urls, start=1):
                CURRENT_TARGET_URL = target_url
                logger.info(f"\n==========================================")
                logger.info(f"[{idx}/{len(urls)}] Processing URL: {target_url}")
                logger.info(f"==========================================")

                url_result: Dict[str, Any] = {
                    "url": target_url,
                    "platform": "Unknown",
                    "cloudflare": False,
                    "status": "pending",
                    "agent_success": False,
                    "error": None,
                    "final_result": None,
                    "cart": None,
                    "screenshot": None,
                }

                task_text = build_task_prompt(target_url)

                try:
                    agent = Agent(
                        task=task_text,
                        llm=model_string,
                        browser=bu_browser,
                        tools=tools,
                    )
                    run_result = await agent.run(
                        max_steps=args.max_steps,
                        timeout=args.timeout,
                    )

                    url_result["final_result"] = run_result.final_result()
                    url_result["agent_success"] = bool(
                        run_result.is_successful() if hasattr(run_result, "is_successful") else run_result.success
                    )
                    if hasattr(run_result, "errors") and run_result.errors():
                        url_result["error"] = str(run_result.errors())
                except Exception as ex:
                    logger.error(f"Error during agent run for {target_url}: {ex}")
                    url_result["error"] = str(ex)
                    url_result["status"] = "error"

                # Independent ground truth inspection over CDP
                logger.info(f"Performing independent ground truth verification for {target_url}...")
                ground_truth_cart_json = await inspect_magento_cart_over_cdp(args.cdp_port, target_url)
                try:
                    ground_truth_cart = json.loads(ground_truth_cart_json)
                except Exception:
                    ground_truth_cart = {"in_cart": False, "raw": ground_truth_cart_json}
                url_result["cart"] = ground_truth_cart

                # Independent platform and Cloudflare state inspection
                page_state = await inspect_shop_and_cloudflare_state(args.cdp_port, target_url)
                detected_platform = page_state.get("platform", "Unknown")
                is_cf = page_state.get("cloudflare", False)

                # Cross-check with agent final_result text
                res_text = (url_result["final_result"] or "").lower()
                cf_reported_by_agent = "blocked by cloudflare" in res_text or (
                    "cloudflare" in res_text and "blocked" in res_text
                    and "not blocked" not in res_text and "not blocking" not in res_text
                )
                is_cf = page_state.get("cloudflare", False) or cf_reported_by_agent

                # Platform detection from independent DOM check and agent text
                if detected_platform == "Unknown" and not is_cf:
                    for plat in ("Shopify", "WooCommerce", "Shopware", "JTL"):
                        if plat.lower() in res_text:
                            detected_platform = plat
                            break
                    if detected_platform == "Unknown":
                        # Only set Magento if explicitly identified as Magento platform, not just tool name
                        if re.search(r"\bplatform\b[^\n]*\bmagento\b", res_text) or "magento shop" in res_text:
                            detected_platform = "Magento"

                url_result["cloudflare"] = is_cf
                url_result["platform"] = detected_platform

                # Determine final run status
                if is_cf:
                    url_result["status"] = "blocked"
                    logger.warning(f"URL {target_url} is protected/blocked by Cloudflare.")
                elif detected_platform not in ("Magento", "Unknown"):
                    url_result["status"] = "platform_mismatch"
                    logger.info(f"URL {target_url} identified as non-Magento platform: {detected_platform} (platform mismatch)")
                elif ground_truth_cart.get("in_cart"):
                    url_result["status"] = "success"
                    logger.info(f"Verified Magento cart successfully for {target_url}!")
                else:
                    if url_result["status"] == "pending":
                        url_result["status"] = "failed"

                # Capture checkout screenshot only on successful cart / checkout
                if ground_truth_cart.get("in_cart") or url_result["status"] == "success":
                    screenshot_path = await capture_checkout_screenshot(
                        cdp_port=args.cdp_port,
                        current_target_url=target_url,
                        screenshot_dir=args.screenshot_dir,
                        index=idx,
                    )
                    url_result["screenshot"] = screenshot_path

                results.append(url_result)
                logger.info(f"Result for {target_url}: status={url_result['status']}, platform={url_result['platform']}, cart={ground_truth_cart.get('in_cart')}")

                # Check --stop-on-success flag
                if args.stop_on_success and url_result["status"] == "success":
                    logger.info("Stopping run after first verified success (--stop-on-success enabled).")
                    break

        finally:
            logger.info("Cleaning up browser instances and connections...")
            if bu_browser:
                try:
                    await bu_browser.stop()
                except Exception as e:
                    logger.debug(f"Error stopping bu_browser: {e}")

            if browser_context:
                try:
                    await browser_context.close()
                except Exception as e:
                    logger.debug(f"Error closing browser context: {e}")

            if temp_dir_to_cleanup and os.path.exists(temp_dir_to_cleanup):
                try:
                    shutil.rmtree(temp_dir_to_cleanup, ignore_errors=True)
                except Exception as e:
                    logger.debug(f"Error removing temp profile: {e}")

    # Write output JSON results
    if args.output:
        os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as out_file:
            json.dump(results, out_file, indent=2, ensure_ascii=False)
        logger.info(f"Results written to {args.output}")

    return results


# ---------------------------------------------------------------------------
# 8. CLI Argument Parsing & Entrypoint
# ---------------------------------------------------------------------------

def parse_cli_args() -> argparse.Namespace:
    """Pre-parse .env file, load dotenv, and parse CLI arguments with env var defaults."""
    # Pre-parse --env-file before argparse sets defaults
    pre_parser = argparse.ArgumentParser(add_help=False)
    pre_parser.add_argument("--env-file", default=None, help="Path to .env file")
    pre_args, remaining_argv = pre_parser.parse_known_args()

    default_env = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", ".env")
    env_path = pre_args.env_file or os.environ.get("MAGENTO_ENV_FILE") or default_env
    if os.path.exists(env_path):
        load_dotenv(env_path)
    else:
        load_dotenv()

    parser = argparse.ArgumentParser(
        description="Magento AI Shopping Cart Agent with Browser-Use & CDP Bridge",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--urls",
        default=os.environ.get("MAGENTO_URLS_FILE", os.path.join("data", "urls.txt")),
        help="Path to URLs input file (one URL per line)",
    )
    parser.add_argument(
        "--llm",
        default=os.environ.get("MAGENTO_LLM", "auto"),
        choices=["auto", "deepseek", "openai", "anthropic", "google"],
        help="LLM provider",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("MAGENTO_MODEL", None),
        help="Model string (defaults to deepseek:deepseek-flash for DeepSeek)",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="API key override (defaults to environment DEEPSEEK_API_KEY, etc.)",
    )
    parser.add_argument(
        "--cdp-port",
        type=int,
        default=int(os.environ.get("MAGENTO_CDP_PORT", "9222")),
        help="Remote debugging CDP port",
    )
    parser.add_argument(
        "--profile-dir",
        default=os.environ.get("MAGENTO_PROFILE_DIR", None),
        help="Persistent Chromium profile directory (creates temp folder if omitted)",
    )
    parser.add_argument(
        "--channel",
        default=os.environ.get("MAGENTO_CHANNEL", None),
        choices=["chrome", "msedge"],
        help="Browser channel to use if Playwright Chromium is not installed",
    )
    parser.add_argument(
        "--executable-path",
        default=os.environ.get("MAGENTO_EXECUTABLE_PATH", None),
        help="Explicit path to browser executable",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        default=os.environ.get("MAGENTO_HEADLESS", "").lower() in ("true", "1", "yes"),
        help="Run browser in headless mode",
    )
    parser.add_argument(
        "--proxy",
        default=os.environ.get("MAGENTO_PROXY", None),
        help="Proxy URL (scheme://[user:pass@]host[:port])",
    )
    parser.add_argument(
        "--user-agent",
        default=os.environ.get("MAGENTO_USER_AGENT", None),
        help="Custom User-Agent header",
    )
    parser.add_argument(
        "--cookies",
        default=os.environ.get("MAGENTO_COOKIES", None),
        help="Path to JSON file with cookies to preload",
    )
    parser.add_argument(
        "--stealth-js",
        default=os.environ.get("MAGENTO_STEALTH_JS", None),
        help="Path to custom stealth JS file",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=int(os.environ.get("MAGENTO_MAX_STEPS", "25")),
        help="Maximum agent steps per URL",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=float(os.environ.get("MAGENTO_TIMEOUT", "180")),
        help="Agent timeout per URL in seconds",
    )
    parser.add_argument(
        "--stop-on-success",
        action="store_true",
        default=os.environ.get("MAGENTO_STOP_ON_SUCCESS", "").lower() in ("true", "1", "yes"),
        help="Stop loop immediately after the first verified cart",
    )
    parser.add_argument(
        "--screenshot-dir",
        default=os.environ.get("MAGENTO_SCREENSHOT_DIR", "checkout_screenshots"),
        help="Directory to save checkout screenshots",
    )
    parser.add_argument(
        "--output",
        default=os.environ.get("MAGENTO_OUTPUT", os.path.join("data", "results.json")),
        help="Path to save output JSON results",
    )
    parser.add_argument(
        "--env-file",
        default=env_path,
        help="Path to .env file",
    )

    return parser.parse_args(remaining_argv)


def main() -> None:
    """Entry point for CLI execution."""
    args = parse_cli_args()
    asyncio.run(run_agent_loop(args))


if __name__ == "__main__":
    main()
