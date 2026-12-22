"""HTML templates for the Flask web service (Tasks 1-6).

All templates use plain HTML, CSS and minimal vanilla JavaScript with zero
external dependencies or frameworks.

- ``WATCH_PLAYER_TEMPLATE`` and ``WATCH_ERROR_TEMPLATE`` power the public
  ``GET /watch?id=<token>`` player page (Internship Task 6) in English,
  strictly using a native HTML5 ``<video controls>`` element.
- ``DASHBOARD_TEMPLATE`` and ``UPLOAD_COMPANIES_TEMPLATE`` power the operator
  dashboard (Russian UI) matching the existing dark palette.
"""
from __future__ import annotations

WATCH_PLAYER_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark">
  <meta name="referrer" content="no-referrer">
  <title>{{ company_name|e }} — video</title>
  <style>
    :root {
      --bg: #0d1117;
      --surface: #161b22;
      --border: #30363d;
      --border-strong: #484f58;
      --text: #f0f6fc;
      --text-muted: #9da7b3;
      --link: #58a6ff;
      --link-hover: #79c0ff;
      --cta-bg: #238636;
      --cta-hover: #2ea043;
      --danger-border: rgba(248, 81, 73, 0.5);
      --danger-bg: rgba(248, 81, 73, 0.12);
      --danger-text: #ff7b72;
      color-scheme: dark;
    }

    * { box-sizing: border-box; }

    body {
      margin: 0;
      padding: 24px 16px;
      min-height: 100vh;
      min-height: 100dvh;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      line-height: 1.5;
    }

    main {
      width: 100%;
      max-width: 720px;
      display: flex;
      flex-direction: column;
      gap: 16px;
    }

    .player-header {
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
    }

    h1 {
      margin: 0;
      font-size: clamp(18px, 3vw, 22px);
      font-weight: 600;
      letter-spacing: -0.01em;
      word-break: break-word;
    }

    .eyebrow {
      font-size: 13px;
      color: var(--text-muted);
      white-space: nowrap;
    }

    .player-frame {
      background: #000;
      border: 1px solid var(--border);
      border-radius: 10px;
      overflow: hidden;
    }

    #player {
      width: 100%;
      height: auto;
      aspect-ratio: 16 / 9;
      display: block;
      background: #000;
    }

    #playerError {
      padding: 16px;
      background: var(--danger-bg);
      border: 1px solid var(--danger-border);
      border-radius: 8px;
      color: var(--danger-text);
      font-size: 14px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
    }

    #playerError[hidden] {
      display: none !important;
    }

    .retry-btn {
      appearance: none;
      cursor: pointer;
      padding: 6px 14px;
      border-radius: 6px;
      border: 1px solid var(--border-strong);
      background: var(--surface);
      color: var(--text);
      font: inherit;
      font-size: 13px;
      font-weight: 500;
    }

    .retry-btn:hover {
      border-color: var(--text-muted);
    }

    #endscreen {
      width: 100%;
      padding: 24px 20px;
      text-align: center;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
    }

    #endscreen[hidden] {
      display: none !important;
    }

    .endscreen-note {
      margin: 0 0 12px 0;
      font-size: 14px;
      color: var(--text-muted);
    }

    #endscreen a {
      display: inline-block;
      padding: 10px 20px;
      border-radius: 6px;
      background: var(--cta-bg);
      border: 1px solid rgba(240, 246, 252, 0.14);
      color: #ffffff;
      font-size: 16px;
      font-weight: 600;
      text-decoration: none;
      transition: background-color 0.15s ease;
    }

    #endscreen a:hover {
      background: var(--cta-hover);
      text-decoration: none;
    }

    :focus-visible {
      outline: 2px solid var(--link);
      outline-offset: 2px;
    }

    .player-hint {
      margin: 0;
      font-size: 13px;
      color: var(--text-muted);
      text-align: center;
    }

    @media (max-width: 480px) {
      body { padding: 16px 12px; }
      #endscreen { padding: 20px 14px; }
    }

    @media (prefers-reduced-motion: reduce) {
      #endscreen a { transition: none; }
    }

    @media (forced-colors: active) {
      .player-frame, #endscreen, #endscreen a, .retry-btn {
        border: 1px solid CanvasText;
      }
    }
  </style>
</head>
<body>
  <main>
    <header class="player-header">
      <h1>{{ company_name|e }}</h1>
      <span class="eyebrow">Personalized video demo</span>
    </header>

    <div class="player-frame">
      <video id="player" width="640" height="360" controls playsinline preload="metadata">
        <source src="{{ video_url|e }}" type="{{ mime_type|e }}">
        Your browser does not support HTML5 video.
      </video>
    </div>

    <div id="playerError" role="alert" hidden>
      <span>Could not load this video right now. Check your connection and try again.</span>
      <button type="button" class="retry-btn" id="retryBtn">Retry</button>
    </div>

    <div id="endscreen" hidden>
      <p class="endscreen-note">Thanks for watching.</p>
      <a href="https://demo.magento.qaddress.com" target="_blank" rel="noopener">Try our Demo Shop</a>
    </div>

    <p class="player-hint">Use the player controls to play, pause, seek, or open fullscreen.</p>
  </main>

  <script>
  (function () {
    "use strict";

    var TOKEN = {{ token|tojson }};
    var video = document.getElementById("player");
    var sourceEl = video.querySelector("source");
    var endscreen = document.getElementById("endscreen");
    var errorBanner = document.getElementById("playerError");
    var retryBtn = document.getElementById("retryBtn");
    var watched = 0;
    var lastTs = null;
    var lastReported = 0;

    function startTimer() {
      if (lastTs === null && !video.paused && !video.ended && !video.seeking) {
        lastTs = Date.now();
      }
    }

    function stopTimer() {
      if (lastTs !== null) {
        watched += (Date.now() - lastTs) / 1000;
        lastTs = null;
      }
    }

    function currentWatchedSeconds() {
      var total = watched;
      if (lastTs !== null) {
        total += (Date.now() - lastTs) / 1000;
      }
      return Math.round(total * 10) / 10;
    }

    function report(stopActiveTimer) {
      if (stopActiveTimer) {
        stopTimer();
      }
      var seconds = currentWatchedSeconds();
      if (seconds <= 0 || seconds === lastReported) {
        return;
      }
      lastReported = seconds;
      var payload = JSON.stringify({ token: TOKEN, seconds: seconds });
      try {
        if (navigator.sendBeacon) {
          var blob = new Blob([payload], { type: "application/json" });
          if (navigator.sendBeacon("/watch_progress", blob)) {
            return;
          }
        }
      } catch (err) {
        /* fall through to fetch keepalive */
      }
      try {
        fetch("/watch_progress", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: payload,
          keepalive: true
        }).catch(function () {});
      } catch (err) {
        /* ignore */
      }
    }

    function showEndScreen() {
      endscreen.hidden = false;
    }

    function showLoadError() {
      stopTimer();
      errorBanner.hidden = false;
    }

    /* Count only actual playing time: stop while paused/seeking/buffering/ended. */
    video.addEventListener("play", function () {
      errorBanner.hidden = true;
      startTimer();
    });
    video.addEventListener("playing", function () {
      errorBanner.hidden = true;
      startTimer();
    });
    video.addEventListener("pause", stopTimer);
    video.addEventListener("seeking", stopTimer);
    video.addEventListener("waiting", stopTimer);
    video.addEventListener("stalled", stopTimer);
    video.addEventListener("seeked", function () {
      if (!video.paused && !video.ended && !video.seeking && video.readyState >= 3) {
        startTimer();
      }
    });
    video.addEventListener("ended", function () {
      report(true);
      showEndScreen();
    });
    video.addEventListener("error", showLoadError);
    if (sourceEl) {
      sourceEl.addEventListener("error", showLoadError);
    }

    retryBtn.addEventListener("click", function () {
      errorBanner.hidden = true;
      video.load();
    });

    /* Report reliably if the tab is closed or hidden before the video ends. */
    window.addEventListener("pagehide", function () { report(false); });
    window.addEventListener("beforeunload", function () { report(false); });
    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "hidden") {
        report(false);
      }
    });
  })();
  </script>
</body>
</html>
"""

WATCH_ERROR_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark">
  <meta name="referrer" content="no-referrer">
  <title>{{ title|e }}</title>
  <style>
    :root {
      --bg: #0d1117;
      --surface: #161b22;
      --border: #30363d;
      --text: #f0f6fc;
      --text-muted: #9da7b3;
      --link: #58a6ff;
      color-scheme: dark;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 24px 16px;
      min-height: 100vh;
      min-height: 100dvh;
      display: grid;
      place-items: center;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      line-height: 1.5;
    }
    main {
      width: 100%;
      max-width: 460px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 28px 24px;
    }
    .code {
      display: inline-block;
      margin-bottom: 10px;
      padding: 2px 8px;
      border-radius: 999px;
      border: 1px solid var(--border);
      color: var(--text-muted);
      font-size: 12px;
      font-weight: 600;
      font-variant-numeric: tabular-nums;
    }
    h1 {
      margin: 0 0 8px 0;
      font-size: 20px;
      font-weight: 600;
    }
    p {
      margin: 0;
      font-size: 14px;
      color: var(--text-muted);
    }
  </style>
</head>
<body>
  <main>
    <span class="code">HTTP {{ status_code }}</span>
    <h1>{{ message|e }}</h1>
    <p>{{ hint|e }}</p>
  </main>
</body>
</html>
"""

UPLOAD_COMPANIES_TEMPLATE = """<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark">
  <title>Импорт компаний CSV — QSolutions</title>
  <style>
    :root {
      --bg: #0d1117;
      --surface: #161b22;
      --surface-raised: #1c2128;
      --border: #30363d;
      --border-strong: #484f58;
      --text: #f0f6fc;
      --text-muted: #9da7b3;
      --link: #58a6ff;
      --accent: #238636;
      --accent-hover: #2ea043;
      --ok-bg: rgba(35, 134, 54, 0.16);
      --ok-border: rgba(63, 185, 80, 0.45);
      --ok-text: #56d364;
      --err-bg: rgba(248, 81, 73, 0.12);
      --err-border: rgba(248, 81, 73, 0.45);
      --err-text: #ff7b72;
      color-scheme: dark;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 32px 16px;
      min-height: 100vh;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      font-size: 14px;
      line-height: 1.5;
    }
    .container {
      max-width: 640px;
      margin: 0 auto;
    }
    .back-link {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      margin-bottom: 16px;
      color: var(--text-muted);
      text-decoration: none;
      font-size: 13px;
    }
    .back-link:hover { color: var(--text); }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 24px;
    }
    h1 {
      margin: 0 0 8px 0;
      font-size: 20px;
      font-weight: 600;
    }
    .desc {
      margin: 0 0 20px 0;
      color: var(--text-muted);
    }
    code {
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      background: var(--surface-raised);
      border: 1px solid var(--border);
      padding: 2px 6px;
      border-radius: 4px;
      word-break: break-word;
    }
    label {
      display: block;
      margin-bottom: 8px;
      font-weight: 500;
      font-size: 13px;
    }
    .dropzone {
      display: block;
      padding: 20px;
      background: var(--bg);
      border: 1px dashed var(--border-strong);
      border-radius: 8px;
      text-align: center;
      cursor: pointer;
      transition: border-color 0.15s ease, background-color 0.15s ease;
    }
    .dropzone.dragover {
      border-color: var(--link);
      background: rgba(56, 139, 253, 0.08);
    }
    input[type="file"] {
      width: 100%;
      margin-top: 8px;
      color: var(--text);
      font-size: 13px;
    }
    .hint {
      margin: 8px 0 0 0;
      font-size: 12px;
      color: var(--text-muted);
    }
    .actions {
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      margin-top: 20px;
    }
    .btn {
      appearance: none;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-height: 38px;
      padding: 8px 16px;
      border-radius: 6px;
      border: 1px solid var(--border-strong);
      background: var(--surface-raised);
      color: var(--text);
      font: inherit;
      font-weight: 500;
      text-decoration: none;
    }
    .btn:hover { border-color: var(--text-muted); }
    .btn-primary {
      background: var(--accent);
      border-color: rgba(240, 246, 252, 0.14);
      color: #fff;
    }
    .btn-primary:hover { background: var(--accent-hover); }
    .btn:disabled { opacity: 0.65; cursor: progress; }
    .result {
      margin-top: 18px;
      padding: 14px 16px;
      border-radius: 8px;
      font-size: 13px;
    }
    .result[hidden] { display: none; }
    .result.ok {
      background: var(--ok-bg);
      border: 1px solid var(--ok-border);
      color: var(--ok-text);
    }
    .result.err {
      background: var(--err-bg);
      border: 1px solid var(--err-border);
      color: var(--err-text);
    }
    .result-stats {
      margin-top: 6px;
      color: var(--text);
      font-variant-numeric: tabular-nums;
    }
    .footer-links {
      margin-top: 20px;
      padding-top: 16px;
      border-top: 1px solid var(--border);
      display: flex;
      gap: 16px;
      flex-wrap: wrap;
      font-size: 13px;
    }
    .footer-links a { color: var(--link); text-decoration: none; }
    .footer-links a:hover { text-decoration: underline; }
    :focus-visible { outline: 2px solid var(--link); outline-offset: 2px; }
    @media (pointer: coarse) {
      .btn { min-height: 44px; }
    }
  </style>
</head>
<body>
  <div class="container">
    <a class="back-link" href="/?tab=links">&larr; Назад к дашборду</a>
    <main class="card">
      <h1>Импорт компаний из CSV</h1>
      <p class="desc">
        Загрузите файл с разделителем <code>;</code> и колонками
        <code>URL;Company Name;Language;Country;Postcode;City;Street;HouseNo;Web</code>.
        Повторный импорт безопасен: извлечённые реквизиты, <code>link_token</code> и <code>video_opened</code> сохраняются.
      </p>

      <form id="csvForm" method="POST" action="/upload_companies" enctype="multipart/form-data">
        <label for="file">CSV-файл со списком компаний</label>
        <div class="dropzone" id="dropzone">
          <div>Перетащите файл сюда или выберите вручную</div>
          <input type="file" id="file" name="file" accept=".csv,text/csv" required>
          <p class="hint">Кодировка UTF-8 (поддерживается BOM)</p>
        </div>

        <div class="actions">
          <button type="submit" id="submitBtn" class="btn btn-primary">Загрузить и импортировать</button>
          <a href="/?tab=links" class="btn">Перейти к ссылкам</a>
        </div>
      </form>

      <div id="resultBox" class="result" role="status" aria-live="polite" hidden></div>

      <div class="footer-links">
        <a href="/companies" target="_blank" rel="noopener">JSON компаний (/companies)</a>
        <a href="/?tab=videos">Видео и загрузка</a>
      </div>
    </main>
  </div>

  <script>
  (function () {
    "use strict";
    var form = document.getElementById("csvForm");
    var fileInput = document.getElementById("file");
    var dropzone = document.getElementById("dropzone");
    var submitBtn = document.getElementById("submitBtn");
    var resultBox = document.getElementById("resultBox");

    function showResult(ok, title, detail) {
      resultBox.hidden = false;
      resultBox.className = "result " + (ok ? "ok" : "err");
      resultBox.textContent = "";
      var strong = document.createElement("strong");
      strong.textContent = title;
      resultBox.appendChild(strong);
      if (detail) {
        var line = document.createElement("div");
        line.className = "result-stats";
        line.textContent = detail;
        resultBox.appendChild(line);
      }
    }

    ["dragenter", "dragover"].forEach(function (ev) {
      dropzone.addEventListener(ev, function (e) {
        e.preventDefault();
        dropzone.classList.add("dragover");
      });
    });
    ["dragleave", "drop"].forEach(function (ev) {
      dropzone.addEventListener(ev, function (e) {
        e.preventDefault();
        dropzone.classList.remove("dragover");
      });
    });
    dropzone.addEventListener("drop", function (e) {
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length > 0) {
        fileInput.files = e.dataTransfer.files;
      }
    });

    form.addEventListener("submit", async function (e) {
      e.preventDefault();
      if (!fileInput.files || fileInput.files.length === 0) {
        showResult(false, "Выберите CSV-файл", "Укажите файл с расширением .csv перед отправкой.");
        return;
      }
      submitBtn.disabled = true;
      submitBtn.textContent = "Импорт...";
      resultBox.hidden = true;
      try {
        var fd = new FormData(form);
        var res = await fetch("/upload_companies", { method: "POST", body: fd });
        var data = await res.json();
        if (!res.ok) {
          showResult(false, "Не удалось импортировать CSV", data.error || ("HTTP " + res.status));
        } else {
          showResult(
            true,
            "Импорт завершён",
            "Добавлено: " + data.imported + " · Обновлено: " + data.updated + " · Всего строк: " + data.total_rows
          );
        }
      } catch (err) {
        showResult(false, "Ошибка сети", "Проверьте доступность сервера и повторите попытку.");
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Загрузить и импортировать";
      }
    });
  })();
  </script>
</body>
</html>
"""

DASHBOARD_TEMPLATE = """<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark">
  <title>QSolutions — Видеосервис и ссылки</title>
  <style>
    :root {
      --bg: #0d1117;
      --surface: #161b22;
      --surface-raised: #1c2128;
      --surface-hover: #22272e;
      --border: #30363d;
      --border-strong: #484f58;
      --text: #f0f6fc;
      --text-muted: #9da7b3;
      --accent: #2f81f7;
      --accent-hover: #58a6ff;
      --green: #238636;
      --green-hover: #2ea043;
      --green-bg: rgba(35, 134, 54, 0.18);
      --green-border: rgba(63, 185, 80, 0.45);
      --green-text: #56d364;
      --amber-bg: rgba(187, 128, 9, 0.16);
      --amber-border: rgba(210, 153, 34, 0.45);
      --amber-text: #e3b341;
      --danger-bg: rgba(248, 81, 73, 0.12);
      --danger-border: rgba(248, 81, 73, 0.45);
      --danger-text: #ff7b72;
      --mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace;
      color-scheme: dark;
    }

    * { box-sizing: border-box; }

    body {
      margin: 0;
      padding: 20px 16px 48px;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
      font-size: 14px;
      line-height: 1.5;
    }

    .container {
      max-width: 1180px;
      margin: 0 auto;
    }

    .skip-link:where(:not(:focus-within, :active)) {
      position: absolute !important;
      clip-path: inset(50%) !important;
      overflow: hidden !important;
      width: 1px !important;
      height: 1px !important;
      margin: -1px !important;
      padding: 0 !important;
      border: 0 !important;
      white-space: nowrap !important;
    }

    .skip-link:focus-visible {
      position: fixed;
      inset-block-start: 12px;
      inset-inline-start: 12px;
      z-index: 50;
      padding: 8px 14px;
      background: var(--surface-raised);
      border: 2px solid var(--accent-hover);
      border-radius: 6px;
      color: var(--text);
      text-decoration: none;
    }

    /* Header */
    .topbar {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 16px;
      flex-wrap: wrap;
      padding-bottom: 18px;
      border-bottom: 1px solid var(--border);
      margin-bottom: 18px;
    }

    .brand h1 {
      margin: 0;
      font-size: 20px;
      font-weight: 600;
      letter-spacing: -0.015em;
      display: flex;
      align-items: center;
      gap: 10px;
    }

    .status-dot {
      width: 9px;
      height: 9px;
      border-radius: 50%;
      background: var(--green-text);
      flex: none;
    }

    .brand p {
      margin: 4px 0 0 0;
      font-size: 13px;
      color: var(--text-muted);
    }

    .topbar-actions {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }

    /* Secret warning banner */
    .banner {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      padding: 12px 14px;
      border-radius: 8px;
      margin-bottom: 16px;
      font-size: 13px;
    }

    .banner-warning {
      background: var(--amber-bg);
      border: 1px solid var(--amber-border);
      color: var(--amber-text);
    }

    .banner-danger {
      background: var(--danger-bg);
      border: 1px solid var(--danger-border);
      color: var(--danger-text);
    }

    .banner strong { display: block; margin-bottom: 2px; }
    .banner p { margin: 0; color: var(--text); }

    /* Stats strip */
    .stats-grid {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 18px;
    }

    .stat-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 14px 16px;
    }

    .stat-label {
      font-size: 12px;
      color: var(--text-muted);
      margin-bottom: 4px;
    }

    .stat-value {
      font-size: 24px;
      font-weight: 600;
      line-height: 1.2;
      font-variant-numeric: tabular-nums;
    }

    .stat-sub {
      font-size: 12px;
      color: var(--text-muted);
      margin-top: 3px;
    }

    /* Toast status */
    #toastRegion {
      margin-bottom: 14px;
    }

    .toast {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 10px 14px;
      border-radius: 8px;
      font-size: 13px;
      background: var(--surface-raised);
      border: 1px solid var(--border-strong);
      color: var(--text);
    }

    .toast.ok {
      background: var(--green-bg);
      border-color: var(--green-border);
      color: var(--green-text);
    }

    .toast.err {
      background: var(--danger-bg);
      border-color: var(--danger-border);
      color: var(--danger-text);
    }

    .toast-close {
      appearance: none;
      border: none;
      background: transparent;
      color: inherit;
      cursor: pointer;
      font-size: 16px;
      line-height: 1;
      padding: 2px 6px;
      border-radius: 4px;
    }

    /* Inline player preview */
    .panel {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 16px;
      margin-bottom: 16px;
    }

    #playerSection {
      border-color: var(--accent);
    }

    .panel-header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }

    .panel-title {
      margin: 0;
      font-size: 15px;
      font-weight: 600;
    }

    .player-stage {
      display: flex;
      flex-direction: column;
      gap: 10px;
    }

    #playerVideo {
      width: 100%;
      max-width: 820px;
      max-height: 460px;
      margin: 0 auto;
      display: block;
      aspect-ratio: 16 / 9;
      background: #000;
      border: 1px solid var(--border);
      border-radius: 8px;
    }

    .player-meta {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
      font-size: 12px;
      color: var(--text-muted);
    }

    /* Tabs */
    .tablist {
      display: flex;
      gap: 4px;
      overflow-x: auto;
      border-bottom: 1px solid var(--border);
      margin-bottom: 16px;
      scrollbar-width: thin;
    }

    .tab-btn {
      appearance: none;
      position: relative;
      flex: none;
      cursor: pointer;
      background: transparent;
      border: none;
      color: var(--text-muted);
      font: inherit;
      font-size: 14px;
      font-weight: 500;
      padding: 10px 14px 12px;
      display: inline-flex;
      align-items: center;
      gap: 8px;
      white-space: nowrap;
    }

    .tab-btn:hover { color: var(--text); }

    .tab-btn[aria-selected="true"] {
      color: var(--text);
    }

    .tab-btn[aria-selected="true"]::after {
      content: "";
      position: absolute;
      inset: auto 0 0;
      border-block-end: 2px solid var(--accent-hover);
    }

    .tab-count {
      padding: 1px 7px;
      border-radius: 999px;
      font-size: 11px;
      font-variant-numeric: tabular-nums;
      background: var(--surface-raised);
      border: 1px solid var(--border);
      color: var(--text-muted);
    }

    /* Buttons & inputs */
    .btn {
      appearance: none;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      min-height: 34px;
      padding: 5px 12px;
      border-radius: 6px;
      border: 1px solid var(--border-strong);
      background: var(--surface-raised);
      color: var(--text);
      font: inherit;
      font-size: 13px;
      font-weight: 500;
      text-decoration: none;
      white-space: nowrap;
      transition: background-color 0.15s ease, border-color 0.15s ease;
    }

    .btn:hover {
      background: var(--surface-hover);
      border-color: var(--text-muted);
    }

    .btn:disabled {
      opacity: 0.6;
      cursor: not-allowed;
    }

    .btn-primary {
      background: var(--green);
      border-color: rgba(240, 246, 252, 0.14);
      color: #fff;
    }

    .btn-primary:hover {
      background: var(--green-hover);
      border-color: rgba(240, 246, 252, 0.24);
    }

    .btn-accent {
      background: var(--accent);
      border-color: rgba(240, 246, 252, 0.14);
      color: #fff;
    }

    .btn-accent:hover {
      background: var(--accent-hover);
    }

    .btn-danger {
      background: transparent;
      border-color: var(--danger-border);
      color: var(--danger-text);
    }

    .btn-danger:hover {
      background: var(--danger-bg);
      border-color: var(--danger-text);
    }

    .btn-sm {
      min-height: 30px;
      padding: 3px 9px;
      font-size: 12px;
    }

    input[type="text"],
    input[type="search"],
    input[type="file"] {
      width: 100%;
      min-height: 34px;
      padding: 5px 10px;
      border-radius: 6px;
      border: 1px solid var(--border-strong);
      background: var(--bg);
      color: var(--text);
      font: inherit;
      font-size: 13px;
    }

    input::placeholder {
      color: var(--text-muted);
      opacity: 0.85;
    }

    label.field-label {
      display: block;
      margin-bottom: 5px;
      font-size: 12px;
      font-weight: 500;
      color: var(--text-muted);
    }

    .visually-hidden {
      position: absolute !important;
      clip-path: inset(50%) !important;
      overflow: hidden !important;
      width: 1px !important;
      height: 1px !important;
      margin: -1px !important;
      padding: 0 !important;
      border: 0 !important;
      white-space: nowrap !important;
    }

    /* Filter toolbar */
    .toolbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }

    .toolbar-left {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      flex: 1;
      min-width: 240px;
    }

    .search-box {
      flex: 1;
      min-width: 200px;
      max-width: 340px;
    }

    .filter-row {
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
      margin-bottom: 14px;
    }

    .chip {
      appearance: none;
      cursor: pointer;
      padding: 4px 11px;
      min-height: 28px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: transparent;
      color: var(--text-muted);
      font: inherit;
      font-size: 12px;
      font-weight: 500;
    }

    .chip:hover {
      border-color: var(--text-muted);
      color: var(--text);
    }

    .chip[aria-pressed="true"] {
      background: rgba(47, 129, 247, 0.16);
      border-color: var(--accent-hover);
      color: var(--text);
    }

    /* Badges */
    .badge {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
      border: 1px solid var(--border);
      background: var(--surface-raised);
      color: var(--text-muted);
      white-space: nowrap;
    }

    .badge-ok {
      background: var(--green-bg);
      border-color: var(--green-border);
      color: var(--green-text);
    }

    .badge-warn {
      background: var(--amber-bg);
      border-color: var(--amber-border);
      color: var(--amber-text);
    }

    .badge-info {
      background: rgba(47, 129, 247, 0.16);
      border-color: rgba(88, 166, 255, 0.45);
      color: #79c0ff;
    }

    code, .mono {
      font-family: var(--mono);
      font-size: 12px;
    }

    /* Responsive table */
    .table-wrapper {
      overflow-x: auto;
      max-inline-size: 100%;
      container-type: inline-size;
      border: 1px solid var(--border);
      border-radius: 8px;
      background: var(--bg);
    }

    table {
      width: 100%;
      border-collapse: separate;
      border-spacing: 0;
    }

    thead {
      position: sticky;
      inset-block-start: 0;
      z-index: 1;
    }

    th {
      text-align: left;
      padding: 10px 12px;
      font-size: 12px;
      font-weight: 600;
      color: var(--text-muted);
      background: var(--surface-raised);
      border-bottom: 1px solid var(--border);
      white-space: nowrap;
    }

    td, tbody th {
      padding: 10px 12px;
      border-bottom: 1px solid var(--border);
      font-size: 13px;
      vertical-align: middle;
      background: transparent;
      font-weight: 400;
      color: var(--text);
    }

    tbody tr:last-child td,
    tbody tr:last-child th {
      border-bottom: none;
    }

    tbody tr:hover {
      background: rgba(255, 255, 255, 0.025);
    }

    .company-cell-name {
      font-weight: 600;
      color: var(--text);
      word-break: break-word;
    }

    .company-cell-meta {
      display: flex;
      gap: 8px;
      align-items: center;
      flex-wrap: wrap;
      margin-top: 2px;
      font-size: 12px;
      color: var(--text-muted);
    }

    .company-cell-meta a {
      color: var(--accent-hover);
      text-decoration: none;
      max-width: 220px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .company-cell-meta a:hover { text-decoration: underline; }

    .token-box {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      max-width: 100%;
    }

    .token-preview {
      font-family: var(--mono);
      font-size: 12px;
      color: var(--accent-hover);
      background: var(--surface);
      border: 1px solid var(--border);
      padding: 3px 8px;
      border-radius: 5px;
      max-width: 185px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      text-decoration: none;
    }

    .token-preview:hover {
      border-color: var(--accent-hover);
      text-decoration: none;
    }

    .copy-wrap {
      position: relative;
      display: inline-flex;
      align-items: center;
    }

    .copy-tip {
      position: absolute;
      inset-block-end: calc(100% + 6px);
      inset-inline-start: 50%;
      transform: translateX(-50%);
      padding: 3px 8px;
      border-radius: 5px;
      font-size: 11px;
      white-space: nowrap;
      background: var(--text);
      color: var(--bg);
      font-weight: 600;
      opacity: 0;
      pointer-events: none;
      transition: opacity 0.15s ease;
    }

    .copy-btn[data-copied] + .copy-tip,
    .copy-btn[data-failed] + .copy-tip {
      opacity: 1;
    }

    .copy-btn[data-copied] {
      border-color: var(--green-border);
      color: var(--green-text);
    }

    .copy-btn[data-failed] {
      border-color: var(--danger-border);
      color: var(--danger-text);
    }

    .num {
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
    }

    .row-actions {
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }

    .empty-state {
      padding: 32px 20px;
      text-align: center;
      color: var(--text-muted);
    }

    .empty-state h3 {
      margin: 0 0 6px 0;
      font-size: 15px;
      color: var(--text);
    }

    .empty-state p {
      margin: 0 0 14px 0;
      font-size: 13px;
    }

    /* Forms inside tabs */
    .form-row {
      display: grid;
      grid-template-columns: 1fr auto;
      gap: 8px;
      align-items: end;
    }

    .upload-grid {
      display: grid;
      grid-template-columns: minmax(160px, 1.1fr) minmax(180px, 1fr) minmax(180px, 1fr) auto;
      gap: 10px;
      align-items: end;
    }

    .quick-tags {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
      margin-bottom: 10px;
    }

    .response-panel {
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 12px;
      font-family: var(--mono);
      font-size: 12px;
      color: #c9d1d9;
      white-space: pre-wrap;
      word-break: break-word;
      max-height: 280px;
      overflow-y: auto;
      margin: 0;
    }

    .cli-list {
      display: grid;
      gap: 10px;
    }

    .cli-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 10px 12px;
      background: var(--bg);
      border: 1px solid var(--border);
      border-radius: 6px;
      flex-wrap: wrap;
    }

    .cli-item-main {
      min-width: 0;
      flex: 1;
    }

    .cli-item-label {
      font-size: 12px;
      color: var(--text-muted);
      margin-bottom: 3px;
    }

    .cli-item code {
      display: block;
      color: #c9d1d9;
      overflow-x: auto;
      white-space: nowrap;
    }

    .steps-list {
      margin: 0 0 14px 0;
      padding-left: 20px;
      color: var(--text-muted);
      font-size: 13px;
      line-height: 1.7;
    }

    .steps-list b { color: var(--text); }

    /* Native confirmation dialog */
    dialog {
      width: min(440px, calc(100% - 24px));
      padding: 0;
      border-radius: 10px;
      border: 1px solid var(--border-strong);
      background: var(--surface);
      color: var(--text);
    }

    dialog::backdrop {
      background: rgba(1, 4, 9, 0.72);
    }

    .dialog-body {
      padding: 20px;
    }

    .dialog-body h2 {
      margin: 0 0 8px 0;
      font-size: 17px;
      font-weight: 600;
    }

    .dialog-body p {
      margin: 0;
      font-size: 13px;
      color: var(--text-muted);
    }

    .dialog-actions {
      display: flex;
      justify-content: flex-end;
      gap: 8px;
      padding: 14px 20px;
      border-top: 1px solid var(--border);
      background: var(--surface-raised);
    }

    :focus-visible {
      outline: 2px solid var(--accent-hover);
      outline-offset: 2px;
    }

    .muted { color: var(--text-muted); font-size: 12px; }

    /* Container-query stacked table for narrow widths */
    @container (width < 720px) {
      table, thead, tbody, tr, th, td { display: block; }
      thead { display: none; }
      tbody tr {
        padding: 12px;
        border-bottom: 1px solid var(--border);
      }
      tbody tr:last-child { border-bottom: none; }
      tbody th, tbody td {
        border: none;
        padding: 5px 0;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
        flex-wrap: wrap;
      }
      tbody th {
        display: block;
        padding-bottom: 8px;
        margin-bottom: 4px;
        border-bottom: 1px solid var(--border);
      }
      .links-table td:nth-child(2)::before { content: "Видео: "; color: var(--text-muted); font-size: 12px; }
      .links-table td:nth-child(3)::before { content: "Ссылка: "; color: var(--text-muted); font-size: 12px; }
      .links-table td:nth-child(4)::before { content: "VideoOpened: "; color: var(--text-muted); font-size: 12px; }
      .links-table td:nth-child(5)::before { content: "Действия: "; color: var(--text-muted); font-size: 12px; }
      .videos-table td:nth-child(2)::before { content: "Статус: "; color: var(--text-muted); font-size: 12px; }
      .videos-table td:nth-child(3)::before { content: "Обновлено: "; color: var(--text-muted); font-size: 12px; }
      .videos-table td:nth-child(4)::before { content: "Действия: "; color: var(--text-muted); font-size: 12px; }
      .token-preview { max-width: 170px; }
    }

    @media (max-width: 860px) {
      .stats-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .upload-grid { grid-template-columns: 1fr; }
    }

    @media (max-width: 480px) {
      body { padding: 14px 12px 36px; }
      .stats-grid { grid-template-columns: 1fr 1fr; gap: 8px; }
      .stat-card { padding: 12px; }
      .stat-value { font-size: 20px; }
      .form-row { grid-template-columns: 1fr; }
      .tab-btn { font-size: 13px; padding: 9px 10px 11px; gap: 6px; }
    }

    @media (pointer: coarse) {
      .btn, .chip, input[type="text"], input[type="search"] { min-height: 44px; }
      .btn-sm { min-height: 38px; padding: 6px 11px; }
    }

    @media (prefers-reduced-motion: reduce) {
      .btn, .copy-tip { transition: none; }
    }

    @media (forced-colors: active) {
      .panel, .stat-card, .btn, .badge, .chip, dialog, .table-wrapper {
        border: 1px solid CanvasText;
      }
      .tab-btn[aria-selected="true"]::after {
        border-block-end-color: Highlight;
      }
    }
  </style>
</head>
<body>
  <a href="#main-heading" class="skip-link">Перейти к содержимому</a>

  <div class="container">
    <header class="topbar">
      <div class="brand">
        <h1 id="main-heading" tabindex="-1">
          <span class="status-dot" aria-hidden="true"></span>
          QSolutions — Видеосервис
        </h1>
        <p>Apache + mod_wsgi + Flask + PostgreSQL 16 · Управление видео, компаниями и ссылками <code>/watch</code></p>
      </div>
      <nav class="topbar-actions" aria-label="Быстрые действия">
        <a class="btn" href="/upload_companies">Импорт CSV</a>
        <a class="btn" href="/companies" target="_blank" rel="noopener">Компании JSON</a>
        <button type="button" class="btn" id="refreshAllBtn">Обновить</button>
      </nav>
    </header>

    {% if not secret_configured %}
    <div class="banner banner-warning" role="alert">
      <div>
        <strong>VIDEO_LINK_SECRET не задан в окружении сервера</strong>
        <p>Генерация новых HMAC-ссылок <code>/watch?id=…</code> недоступна. Добавьте случайный ключ в <code>config/.env</code> и перезапустите контейнеры Docker.</p>
      </div>
      <button type="button" class="btn btn-sm" id="goToToolsSecretBtn">Показать команду</button>
    </div>
    {% endif %}

    <section class="stats-grid" aria-label="Сводка сервиса">
      <div class="stat-card">
        <div class="stat-label">Видео в базе</div>
        <div class="stat-value" id="statVideos">{{ stats.total_videos }}</div>
        <div class="stat-sub">таблица <code>videos</code></div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Компаний в базе</div>
        <div class="stat-value" id="statCompanies">{{ stats.total_companies }}</div>
        <div class="stat-sub">таблица <code>companies</code></div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Активных ссылок</div>
        <div class="stat-value" id="statLinks">{{ stats.active_links }}</div>
        <div class="stat-sub" id="statMissingLinks">
          {% if stats.missing_links > 0 %}без ссылки: {{ stats.missing_links }}{% else %}все видео со ссылками{% endif %}
        </div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Просмотрено &gt; 5 с</div>
        <div class="stat-value" id="statWatched">{{ stats.watched_count }}</div>
        <div class="stat-sub"><code>video_opened &gt; 0</code></div>
      </div>
    </section>

    <div id="toastRegion" role="status" aria-live="polite"></div>

    <!-- Inline Video Preview Player (preserved IDs for test_service.py) -->
    <section class="panel" id="playerSection" style="display: none;" aria-label="Предпросмотр видео">
      <div class="panel-header">
        <h2 class="panel-title" id="playerTitle">Предпросмотр видео</h2>
        <div class="row-actions">
          <button type="button" id="toggleZoomBtn" class="btn btn-sm" style="display: none;">Показать оригинал</button>
          <a id="playerWatchLink" class="btn btn-sm btn-primary" href="#" target="_blank" rel="noopener" style="display: none;">Открыть /watch</a>
          <a id="playerDirectLink" class="btn btn-sm" href="#" target="_blank" rel="noopener">Открыть файл</a>
          <button type="button" class="btn btn-sm" id="closePlayerBtn">Закрыть</button>
        </div>
      </div>
      <div class="player-stage">
        <video id="playerVideo" controls playsinline preload="metadata">
          Ваш браузер не поддерживает HTML5 video.
        </video>
        <div class="player-meta">
          <span id="playerMetaCompany">Компания: <code></code></span>
          <span id="playerMetaUrl">URL: <code id="playerMetaUrlCode"></code></span>
        </div>
      </div>
    </section>

    <!-- Primary Tabs -->
    <div class="tablist" role="tablist" aria-label="Разделы панели управления">
      <button type="button" role="tab" class="tab-btn" id="tab-links" aria-selected="true" data-tab="links">
        Ссылки <span class="tab-count" id="tabCountLinks">{{ stats.active_links }}</span>
      </button>
      <button type="button" role="tab" class="tab-btn" id="tab-videos" aria-selected="false" data-tab="videos">
        Видео <span class="tab-count" id="tabCountVideos">{{ stats.total_videos }}</span>
      </button>
      <button type="button" role="tab" class="tab-btn" id="tab-tools" aria-selected="false" data-tab="tools">
        Инструменты и API
      </button>
    </div>

    <!-- TAB 1: Shareable links & VideoOpened tracking (Task 6) -->
    <section role="tabpanel" id="panel-links" aria-labelledby="tab-links" class="panel">
      <div class="toolbar">
        <div class="toolbar-left">
          <div class="search-box">
            <label for="linksSearchInput" class="visually-hidden">Поиск компании</label>
            <input type="search" id="linksSearchInput" placeholder="Поиск по компании или сайту…">
          </div>
        </div>
        <div class="row-actions">
          <button type="button" class="btn btn-primary" id="generateMissingBtn"{% if not secret_configured %} disabled{% endif %}>
            Создать недостающие ссылки
          </button>
          <button type="button" class="btn" id="regenerateAllBtn"{% if not secret_configured %} disabled{% endif %}>
            Перегенерировать все
          </button>
        </div>
      </div>

      <div class="filter-row" role="group" aria-label="Фильтр компаний">
        <button type="button" class="chip" data-filter="all" aria-pressed="true">Все</button>
        <button type="button" class="chip" data-filter="with_video" aria-pressed="false">С видео</button>
        <button type="button" class="chip" data-filter="has_link" aria-pressed="false">Есть ссылка</button>
        <button type="button" class="chip" data-filter="needs_link" aria-pressed="false">Нужна ссылка</button>
        <button type="button" class="chip" data-filter="watched" aria-pressed="false">Просмотрены (&gt; 5 с)</button>
        <button type="button" class="chip" data-filter="no_company" aria-pressed="false">Только видео (нет в companies)</button>
      </div>

      <div class="table-wrapper" tabindex="0" role="region" aria-labelledby="linksTableCaption">
        <table class="links-table">
          <caption id="linksTableCaption" class="visually-hidden">Компании, их персональные ссылки /watch и время просмотра VideoOpened</caption>
          <thead>
            <tr>
              <th scope="col">Компания</th>
              <th scope="col">Видео</th>
              <th scope="col">Персональная ссылка <code>/watch</code></th>
              <th scope="col">VideoOpened</th>
              <th scope="col">Действия</th>
            </tr>
          </thead>
          <tbody id="linksTableBody"></tbody>
        </table>
        <div id="linksEmptyState" class="empty-state" hidden></div>
      </div>
    </section>

    <!-- TAB 2: Videos registry & upload -->
    <section role="tabpanel" id="panel-videos" aria-labelledby="tab-videos" hidden>
      <div class="panel">
        <div class="panel-header">
          <h2 class="panel-title">Найти видео по имени компании</h2>
          <span class="muted"><code>GET /get_video_url</code></span>
        </div>
        <div class="quick-tags" id="quickCompanyTags"></div>
        <div class="form-row">
          <div>
            <label for="queryCompanyInput" class="field-label">Имя компании</label>
            <input type="text" id="queryCompanyInput" placeholder="Например: nutrimmun GmbH">
          </div>
          <button type="button" class="btn btn-accent" id="queryVideoBtn">Найти и воспроизвести</button>
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <h2 class="panel-title">Загрузить видео и sidecar</h2>
          <span class="muted"><code>POST /upload</code></span>
        </div>
        <form id="uploadForm" class="upload-grid">
          <div>
            <label for="uploadCompanyInput" class="field-label">Компания</label>
            <input type="text" id="uploadCompanyInput" placeholder="Имя компании" required>
          </div>
          <div>
            <label for="uploadFileInput" class="field-label">Видео (.webm / .mp4)</label>
            <input type="file" id="uploadFileInput" accept=".webm,.mp4,.m4v,.mov,.ogv,.ogg,.mkv" required>
          </div>
          <div>
            <label for="uploadSidecarInput" class="field-label">Sidecar (.zoom.json, необязательно)</label>
            <input type="file" id="uploadSidecarInput" accept=".json">
          </div>
          <button type="submit" id="uploadSubmitBtn" class="btn btn-primary">Загрузить</button>
        </form>
      </div>

      <div class="panel">
        <div class="panel-header">
          <h2 class="panel-title">Сохранённые видео</h2>
          <div class="row-actions">
            <button type="button" class="btn btn-sm btn-accent" id="syncVideosBtn">Синхронизировать (/sync)</button>
            <button type="button" class="btn btn-sm btn-danger" id="deleteAllVideosBtn">Удалить все</button>
          </div>
        </div>
        <div class="table-wrapper" tabindex="0" role="region" aria-labelledby="videosTableCaption">
          <table class="videos-table">
            <caption id="videosTableCaption" class="visually-hidden">Записи загруженных видео из таблицы videos</caption>
            <thead>
              <tr>
                <th scope="col">Компания</th>
                <th scope="col">Статус</th>
                <th scope="col">Обновлено</th>
                <th scope="col">Действия</th>
              </tr>
            </thead>
            <tbody id="videosTableBody"></tbody>
          </table>
          <div id="videosEmptyState" class="empty-state" hidden></div>
        </div>
      </div>
    </section>

    <!-- TAB 3: Tools, API inspector & CLI cheat sheet -->
    <section role="tabpanel" id="panel-tools" aria-labelledby="tab-tools" hidden>
      <div class="panel">
        <div class="panel-header">
          <h2 class="panel-title">Команды CLI для Task 6 и БД</h2>
          <span class="muted">Копируются в один клик</span>
        </div>
        <div class="cli-list">
          <div class="cli-item">
            <div class="cli-item-main">
              <div class="cli-item-label">Сгенерировать секрет для <code>config/.env</code> (никогда не коммитить)</div>
              <code id="cli-secret">python -c "import secrets; print('VIDEO_LINK_SECRET=' + secrets.token_hex(32))"</code>
            </div>
            <span class="copy-wrap">
              <button type="button" class="btn btn-sm copy-btn" data-copy-target="cli-secret" aria-label="Копировать команду генерации секрета">Копировать</button>
              <span class="copy-tip" role="status"></span>
            </span>
          </div>
          <div class="cli-item">
            <div class="cli-item-main">
              <div class="cli-item-label">Сгенерировать и вывести ссылки <code>/watch?id=…</code></div>
              <code id="cli-links">python python/make_video_links.py</code>
            </div>
            <span class="copy-wrap">
              <button type="button" class="btn btn-sm copy-btn" data-copy-target="cli-links" aria-label="Копировать команду make_video_links.py">Копировать</button>
              <span class="copy-tip" role="status"></span>
            </span>
          </div>
          <div class="cli-item">
            <div class="cli-item-main">
              <div class="cli-item-label">Перегенерировать все токены после ротации секрета</div>
              <code id="cli-force">python python/make_video_links.py --force</code>
            </div>
            <span class="copy-wrap">
              <button type="button" class="btn btn-sm copy-btn" data-copy-target="cli-force" aria-label="Копировать команду перегенерации токенов">Копировать</button>
              <span class="copy-tip" role="status"></span>
            </span>
          </div>
          <div class="cli-item">
            <div class="cli-item-main">
              <div class="cli-item-label">Посмотреть таблицу компаний вместе с <code>VideoOpened</code></div>
              <code id="cli-view">python python/view_companies.py</code>
            </div>
            <span class="copy-wrap">
              <button type="button" class="btn btn-sm copy-btn" data-copy-target="cli-view" aria-label="Копировать команду просмотра компаний">Копировать</button>
              <span class="copy-tip" role="status"></span>
            </span>
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <h2 class="panel-title">Интерактивная запись с зумом (F5)</h2>
          <span class="muted"><code>POST /record/interactive</code></span>
        </div>
        <ol class="steps-list">
          <li>На Windows запустите <code>scripts\\record_interactive.bat</code> (или <code>python python/record_interactive.py</code>).</li>
          <li>В открывшемся Chromium нажимайте <b>F5</b> (или кнопку <b>Zoom (F5)</b>), чтобы зафиксировать точку зума.</li>
          <li>Закройте браузер — видео и sidecar сохранятся в <code>./video</code> и обработаются через FFmpeg.</li>
        </ol>
        <div class="toolbar" style="margin-bottom: 0;">
          <div class="toolbar-left">
            <div style="flex: 2; min-width: 220px;">
              <label for="interactiveUrlInput" class="field-label">URL сайта</label>
              <input type="text" id="interactiveUrlInput" value="https://duckduckgo.com" placeholder="https://duckduckgo.com">
            </div>
            <div style="flex: 1; min-width: 160px;">
              <label for="interactiveNameInput" class="field-label">Имя записи</label>
              <input type="text" id="interactiveNameInput" value="My_F5_Test" placeholder="My_F5_Test">
            </div>
          </div>
          <button type="button" class="btn btn-primary" id="launchRecordBtn" style="align-self: end;">Запустить запись</button>
        </div>
        <p class="muted" id="interactiveStatus" style="margin: 10px 0 0 0;"></p>
      </div>

      <div class="panel">
        <div class="panel-header">
          <h2 class="panel-title">Журнал последнего ответа API</h2>
          <div class="row-actions">
            <button type="button" class="btn btn-sm" id="fetchVideosJsonBtn">GET /videos</button>
            <button type="button" class="btn btn-sm" id="fetchLinksJsonBtn">GET /api/share_links</button>
            <span class="copy-wrap">
              <button type="button" class="btn btn-sm copy-btn" data-copy-target="terminalOutput" aria-label="Копировать ответ API">Копировать JSON</button>
              <span class="copy-tip" role="status"></span>
            </span>
          </div>
        </div>
        <pre class="response-panel" id="terminalOutput">Нажмите кнопку выше или выполните действие на вкладках, чтобы увидеть ответ сервера.</pre>
      </div>
    </section>
  </div>

  <!-- Confirmation Dialog (native <dialog>) -->
  <dialog id="confirmDialog" aria-labelledby="confirmTitle">
    <div class="dialog-body">
      <h2 id="confirmTitle">Подтвердите действие</h2>
      <p id="confirmMessage"></p>
    </div>
    <div class="dialog-actions">
      <button type="button" class="btn" id="confirmCancelBtn">Отмена</button>
      <button type="button" class="btn btn-danger" id="confirmAcceptBtn">Подтвердить</button>
    </div>
  </dialog>

  <script>
  (function () {
    "use strict";

    var state = {
      items: {{ share_items|tojson }},
      videos: {{ video_rows|tojson }},
      stats: {{ stats|tojson }},
      secretConfigured: {{ secret_configured|tojson }},
      filter: "all",
      search: "",
      activeTab: {{ initial_tab|tojson }},
      playerOrigUrl: "",
      playerZoomUrl: "",
      playerCompany: "",
      playerWatchUrl: "",
      playerShowingZoomed: false,
      pendingConfirm: null,
      lastCopyMsg: ""
    };

    var copyTimers = new WeakMap();

    function byId(id) { return document.getElementById(id); }

    function setLog(text) {
      byId("terminalOutput").textContent = text;
    }

    function showToast(message, kind) {
      var region = byId("toastRegion");
      region.textContent = "";
      var box = document.createElement("div");
      box.className = "toast" + (kind === "ok" ? " ok" : kind === "err" ? " err" : "");
      var text = document.createElement("span");
      text.textContent = message;
      var close = document.createElement("button");
      close.type = "button";
      close.className = "toast-close";
      close.setAttribute("aria-label", "Закрыть уведомление");
      close.textContent = "×";
      close.addEventListener("click", function () { region.textContent = ""; });
      box.appendChild(text);
      box.appendChild(close);
      region.appendChild(box);
    }

    function openConfirm(title, message, confirmLabel, onConfirm, isDanger) {
      var dialog = byId("confirmDialog");
      byId("confirmTitle").textContent = title;
      byId("confirmMessage").textContent = message;
      var acceptBtn = byId("confirmAcceptBtn");
      acceptBtn.textContent = confirmLabel;
      acceptBtn.className = "btn " + (isDanger ? "btn-danger" : "btn-accent");
      state.pendingConfirm = onConfirm;
      if (dialog.showModal) {
        dialog.showModal();
      } else if (window.confirm(message)) {
        onConfirm();
      }
    }

    byId("confirmCancelBtn").addEventListener("click", function () {
      state.pendingConfirm = null;
      byId("confirmDialog").close();
    });

    byId("confirmAcceptBtn").addEventListener("click", function () {
      var fn = state.pendingConfirm;
      state.pendingConfirm = null;
      byId("confirmDialog").close();
      if (fn) fn();
    });

    /* Copy helper with non-HTTPS fallback + live status bubble */
    function legacyCopy(text) {
      var prev = document.activeElement;
      var field = document.createElement("textarea");
      field.value = text;
      field.setAttribute("readonly", "");
      field.style.cssText = "position:fixed;inset-block-start:0;opacity:0";
      document.body.appendChild(field);
      field.select();
      try {
        return document.execCommand("copy");
      } finally {
        field.remove();
        if (prev && prev.focus) prev.focus({ preventScroll: true });
      }
    }

    function reportCopy(button, ok) {
      var tip = button.nextElementSibling;
      clearTimeout(copyTimers.get(button));
      button.removeAttribute("data-copied");
      button.removeAttribute("data-failed");
      var msg = ok ? "Скопировано" : "Не удалось";
      if (msg === state.lastCopyMsg) msg += "\\u00a0";
      state.lastCopyMsg = msg;
      if (tip) tip.textContent = "";
      void button.offsetWidth;
      button.setAttribute(ok ? "data-copied" : "data-failed", "");
      if (tip) {
        requestAnimationFrame(function () { tip.textContent = msg; });
      }
      copyTimers.set(button, setTimeout(function () {
        button.removeAttribute("data-copied");
        button.removeAttribute("data-failed");
        if (tip) tip.textContent = "";
      }, 2000));
    }

    async function copyText(button, text) {
      if (!text) return;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(text);
        } else if (!legacyCopy(text)) {
          throw new Error("Copy failed");
        }
        reportCopy(button, true);
      } catch (err) {
        if (legacyCopy(text)) {
          reportCopy(button, true);
        } else {
          reportCopy(button, false);
        }
      }
    }

    /* Delegated click handler for static [data-copy-target] buttons */
    document.addEventListener("click", function (event) {
      var btn = event.target.closest("button[data-copy-target]");
      if (!btn) return;
      var target = byId(btn.getAttribute("data-copy-target"));
      if (target) copyText(btn, target.textContent.trim());
    });

    /* Tabs */
    var tabButtons = Array.prototype.slice.call(document.querySelectorAll(".tab-btn"));
    function setActiveTab(tabName, moveFocus) {
      var valid = ["links", "videos", "tools"];
      if (valid.indexOf(tabName) === -1) tabName = "links";
      state.activeTab = tabName;
      tabButtons.forEach(function (btn) {
        var name = btn.getAttribute("data-tab");
        var selected = name === tabName;
        btn.setAttribute("aria-selected", selected ? "true" : "false");
        btn.setAttribute("tabindex", selected ? "0" : "-1");
        var panel = byId("panel-" + name);
        if (panel) panel.hidden = !selected;
        if (selected && moveFocus) btn.focus();
      });
      try {
        var url = new URL(window.location.href);
        url.searchParams.set("tab", tabName);
        window.history.replaceState({}, "", url.toString());
      } catch (err) { /* ignore */ }
    }

    tabButtons.forEach(function (btn, idx) {
      btn.addEventListener("click", function () {
        setActiveTab(btn.getAttribute("data-tab"), false);
      });
      btn.addEventListener("keydown", function (e) {
        var nextIdx = idx;
        if (e.key === "ArrowRight") nextIdx = (idx + 1) % tabButtons.length;
        else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + tabButtons.length) % tabButtons.length;
        else if (e.key === "Home") nextIdx = 0;
        else if (e.key === "End") nextIdx = tabButtons.length - 1;
        else return;
        e.preventDefault();
        setActiveTab(tabButtons[nextIdx].getAttribute("data-tab"), true);
      });
    });

    var secretHelpBtn = byId("goToToolsSecretBtn");
    if (secretHelpBtn) {
      secretHelpBtn.addEventListener("click", function () {
        setActiveTab("tools", true);
      });
    }

    /* Inline Player Preview (keeps closePlayer() global for test_service.py) */
    function updatePlayerView() {
      var playerSec = byId("playerSection");
      var playerVid = byId("playerVideo");
      var toggleBtn = byId("toggleZoomBtn");
      var watchLink = byId("playerWatchLink");
      var activeUrl = state.playerShowingZoomed ? state.playerZoomUrl : state.playerOrigUrl;

      byId("playerTitle").textContent = "Предпросмотр: " + state.playerCompany +
        (state.playerShowingZoomed ? " (Zoomed)" : " (Оригинал)");

      var metaCompany = byId("playerMetaCompany");
      metaCompany.textContent = "Компания: ";
      var codeEl = document.createElement("code");
      codeEl.textContent = state.playerCompany;
      metaCompany.appendChild(codeEl);

      byId("playerMetaUrlCode").textContent = activeUrl;
      byId("playerDirectLink").href = activeUrl;

      if (state.playerWatchUrl) {
        watchLink.href = state.playerWatchUrl;
        watchLink.style.display = "inline-flex";
      } else {
        watchLink.style.display = "none";
      }

      if (state.playerOrigUrl && state.playerZoomUrl) {
        toggleBtn.style.display = "inline-flex";
        toggleBtn.textContent = state.playerShowingZoomed ? "Показать оригинал" : "Показать Zoomed";
      } else {
        toggleBtn.style.display = "none";
      }

      playerVid.src = activeUrl;
      playerVid.load();
      playerSec.style.display = "block";
      playerVid.play().catch(function () {});
      playerSec.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }

    function playRecord(company, origUrl, zoomUrl, watchUrl) {
      state.playerCompany = company || "";
      state.playerOrigUrl = origUrl || "";
      state.playerZoomUrl = zoomUrl || "";
      state.playerWatchUrl = watchUrl || "";
      state.playerShowingZoomed = !!zoomUrl;
      updatePlayerView();
    }

    function closePlayer() {
      var playerVid = byId("playerVideo");
      playerVid.pause();
      playerVid.removeAttribute("src");
      playerVid.load();
      byId("playerSection").style.display = "none";
    }
    window.closePlayer = closePlayer;

    byId("closePlayerBtn").addEventListener("click", closePlayer);
    byId("toggleZoomBtn").addEventListener("click", function () {
      if (!state.playerOrigUrl || !state.playerZoomUrl) return;
      state.playerShowingZoomed = !state.playerShowingZoomed;
      updatePlayerView();
    });

    /* Rendering helpers */
    function renderStats() {
      var s = state.stats;
      byId("statVideos").textContent = s.total_videos;
      byId("statCompanies").textContent = s.total_companies;
      byId("statLinks").textContent = s.active_links;
      byId("statWatched").textContent = s.watched_count;
      byId("statMissingLinks").textContent = s.missing_links > 0
        ? "без ссылки: " + s.missing_links
        : "все со ссылками";
      byId("tabCountLinks").textContent = s.active_links;
      byId("tabCountVideos").textContent = s.total_videos;
    }

    function filteredItems() {
      var q = state.search.trim().toLowerCase();
      return state.items.filter(function (item) {
        if (state.filter === "with_video" && !item.has_video) return false;
        if (state.filter === "has_link" && !item.watch_url) return false;
        if (state.filter === "needs_link" && !(item.has_video && item.in_companies && !item.watch_url)) return false;
        if (state.filter === "watched" && !(item.video_opened > 0)) return false;
        if (state.filter === "no_company" && item.in_companies) return false;
        if (q) {
          var hay = ((item.company_name || "") + " " + (item.web || "")).toLowerCase();
          if (hay.indexOf(q) === -1) return false;
        }
        return true;
      });
    }

    function makeCopyButton(text, label, ariaLabel) {
      var wrap = document.createElement("span");
      wrap.className = "copy-wrap";
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-sm copy-btn";
      btn.textContent = label;
      btn.setAttribute("aria-label", ariaLabel);
      btn.addEventListener("click", function () { copyText(btn, text); });
      var tip = document.createElement("span");
      tip.className = "copy-tip";
      tip.setAttribute("role", "status");
      wrap.appendChild(btn);
      wrap.appendChild(tip);
      return wrap;
    }

    function shortTokenDisplay(url) {
      if (!url) return "";
      var parts = url.split("?id=");
      if (parts.length === 2 && parts[1].length > 14) {
        return "/watch?id=" + parts[1].slice(0, 12) + "…";
      }
      return url;
    }

    function renderLinksTable() {
      var tbody = byId("linksTableBody");
      var empty = byId("linksEmptyState");
      tbody.textContent = "";
      var rows = filteredItems();

      if (rows.length === 0) {
        empty.hidden = false;
        empty.textContent = "";
        var h3 = document.createElement("h3");
        var p = document.createElement("p");
        var actionWrap = document.createElement("div");
        actionWrap.className = "row-actions";
        actionWrap.style.justifyContent = "center";

        if (state.items.length === 0) {
          h3.textContent = "Пока нет компаний и видео";
          p.textContent = "Импортируйте CSV со списком компаний или загрузите первое видео.";
          var aCsv = document.createElement("a");
          aCsv.href = "/upload_companies";
          aCsv.className = "btn btn-primary";
          aCsv.textContent = "Импортировать CSV";
          var bVid = document.createElement("button");
          bVid.type = "button";
          bVid.className = "btn";
          bVid.textContent = "Загрузить видео";
          bVid.addEventListener("click", function () { setActiveTab("videos", true); });
          actionWrap.appendChild(aCsv);
          actionWrap.appendChild(bVid);
        } else {
          h3.textContent = "Ничего не найдено";
          p.textContent = "По текущему поиску или фильтру нет подходящих записей.";
          var resetBtn = document.createElement("button");
          resetBtn.type = "button";
          resetBtn.className = "btn";
          resetBtn.textContent = "Сбросить фильтры";
          resetBtn.addEventListener("click", function () {
            state.search = "";
            state.filter = "all";
            byId("linksSearchInput").value = "";
            syncFilterChips();
            renderLinksTable();
          });
          actionWrap.appendChild(resetBtn);
        }
        empty.appendChild(h3);
        empty.appendChild(p);
        empty.appendChild(actionWrap);
        return;
      }

      empty.hidden = true;

      rows.forEach(function (item) {
        var tr = document.createElement("tr");

        /* Column 1: Company (sticky/row header) */
        var th = document.createElement("th");
        th.setAttribute("scope", "row");
        var nameDiv = document.createElement("div");
        nameDiv.className = "company-cell-name";
        nameDiv.textContent = item.company_name;
        th.appendChild(nameDiv);

        var metaDiv = document.createElement("div");
        metaDiv.className = "company-cell-meta";
        if (item.web) {
          var webHref = new RegExp("^https?://", "i").test(item.web) ? item.web : ("https://" + item.web);
          var webA = document.createElement("a");
          webA.href = webHref;
          webA.target = "_blank";
          webA.rel = "noopener";
          webA.textContent = item.web;
          metaDiv.appendChild(webA);
        }
        if (!item.in_companies) {
          var noComp = document.createElement("span");
          noComp.className = "badge badge-warn";
          noComp.textContent = "Нет в companies";
          metaDiv.appendChild(noComp);
        }
        if (metaDiv.childNodes.length > 0) th.appendChild(metaDiv);
        tr.appendChild(th);

        /* Column 2: Video status */
        var tdVideo = document.createElement("td");
        var vidBadge = document.createElement("span");
        if (item.has_video && item.rel_processed_url) {
          vidBadge.className = "badge badge-info";
          vidBadge.textContent = "Zoomed";
        } else if (item.has_video) {
          vidBadge.className = "badge badge-ok";
          vidBadge.textContent = "Готово";
        } else {
          vidBadge.className = "badge";
          vidBadge.textContent = "Нет видео";
        }
        tdVideo.appendChild(vidBadge);
        tr.appendChild(tdVideo);

        /* Column 3: Shareable /watch link */
        var tdLink = document.createElement("td");
        if (item.watch_url) {
          var box = document.createElement("div");
          box.className = "token-box";
          var linkA = document.createElement("a");
          linkA.href = item.watch_url;
          linkA.target = "_blank";
          linkA.rel = "noopener";
          linkA.className = "token-preview";
          linkA.textContent = shortTokenDisplay(item.watch_url);
          linkA.title = item.watch_url;
          box.appendChild(linkA);
          box.appendChild(makeCopyButton(item.watch_url, "Копировать", "Копировать ссылку для " + item.company_name));
          tdLink.appendChild(box);
        } else if (item.has_video && item.in_companies) {
          var genOne = document.createElement("button");
          genOne.type = "button";
          genOne.className = "btn btn-sm btn-primary";
          genOne.textContent = "Создать ссылку";
          genOne.disabled = !state.secretConfigured;
          genOne.addEventListener("click", function () {
            generateLinks(item.company_name, false, genOne);
          });
          tdLink.appendChild(genOne);
        } else if (!item.in_companies) {
          var hint = document.createElement("span");
          hint.className = "muted";
          hint.textContent = "Добавьте компанию в CSV";
          tdLink.appendChild(hint);
        } else {
          var none = document.createElement("span");
          none.className = "muted";
          none.textContent = "—";
          tdLink.appendChild(none);
        }
        tr.appendChild(tdLink);

        /* Column 4: VideoOpened */
        var tdOpened = document.createElement("td");
        tdOpened.className = "num";
        var opened = Number(item.video_opened || 0);
        var openBadge = document.createElement("span");
        openBadge.className = opened > 0 ? "badge badge-ok" : "badge";
        openBadge.textContent = opened + " с";
        tdOpened.appendChild(openBadge);
        tr.appendChild(tdOpened);

        /* Column 5: Actions */
        var tdAct = document.createElement("td");
        var acts = document.createElement("div");
        acts.className = "row-actions";
        if (item.has_video) {
          var previewBtn = document.createElement("button");
          previewBtn.type = "button";
          previewBtn.className = "btn btn-sm";
          previewBtn.textContent = "Предпросмотр";
          previewBtn.addEventListener("click", function () {
            playRecord(item.company_name, item.rel_video_url, item.rel_processed_url, item.watch_url);
          });
          acts.appendChild(previewBtn);
        }
        if (item.watch_url) {
          var openA = document.createElement("a");
          openA.href = item.watch_url;
          openA.target = "_blank";
          openA.rel = "noopener";
          openA.className = "btn btn-sm btn-accent";
          openA.textContent = "Открыть плеер";
          acts.appendChild(openA);

          var regenBtn = document.createElement("button");
          regenBtn.type = "button";
          regenBtn.className = "btn btn-sm";
          regenBtn.textContent = "Обновить токен";
          regenBtn.disabled = !state.secretConfigured;
          regenBtn.addEventListener("click", function () {
            openConfirm(
              "Перегенерировать ссылку?",
              "Для «" + item.company_name + "» будет вычислен токен из текущего VIDEO_LINK_SECRET. Если секрет менялся, старая ссылка перестанет работать.",
              "Обновить",
              function () { generateLinks(item.company_name, true, regenBtn); },
              false
            );
          });
          acts.appendChild(regenBtn);
        }
        if (acts.childNodes.length === 0) {
          var dash = document.createElement("span");
          dash.className = "muted";
          dash.textContent = "—";
          acts.appendChild(dash);
        }
        tdAct.appendChild(acts);
        tr.appendChild(tdAct);

        tbody.appendChild(tr);
      });
    }

    function renderQuickTags() {
      var wrap = byId("quickCompanyTags");
      wrap.textContent = "";
      state.videos.slice(0, 6).forEach(function (v) {
        var chip = document.createElement("button");
        chip.type = "button";
        chip.className = "chip";
        chip.textContent = v.company_name;
        chip.addEventListener("click", function () {
          byId("queryCompanyInput").value = v.company_name;
          queryVideoURL();
        });
        wrap.appendChild(chip);
      });
    }

    function renderVideosTable() {
      var tbody = byId("videosTableBody");
      var empty = byId("videosEmptyState");
      tbody.textContent = "";
      byId("deleteAllVideosBtn").hidden = state.videos.length === 0;

      if (state.videos.length === 0) {
        empty.hidden = false;
        empty.textContent = "";
        var h3 = document.createElement("h3");
        h3.textContent = "Загруженных видео пока нет";
        var p = document.createElement("p");
        p.textContent = "Загрузите .webm/.mp4 выше или нажмите «Синхронизировать (/sync)».";
        empty.appendChild(h3);
        empty.appendChild(p);
        return;
      }

      empty.hidden = true;
      var watchByCompany = {};
      state.items.forEach(function (it) {
        if (it.watch_url) watchByCompany[it.company_name] = it.watch_url;
      });

      state.videos.forEach(function (row) {
        var tr = document.createElement("tr");

        var th = document.createElement("th");
        th.setAttribute("scope", "row");
        var nm = document.createElement("span");
        nm.className = "company-cell-name";
        nm.textContent = row.company_name;
        th.appendChild(nm);
        tr.appendChild(th);

        var tdSt = document.createElement("td");
        var st = document.createElement("span");
        if (row.processed_video_url) {
          st.className = "badge badge-ok";
          st.textContent = "Zoomed готов";
        } else {
          st.className = "badge";
          st.textContent = "Оригинал";
        }
        tdSt.appendChild(st);
        tr.appendChild(tdSt);

        var tdUpd = document.createElement("td");
        tdUpd.className = "muted num";
        tdUpd.textContent = row.updated_at || "—";
        tr.appendChild(tdUpd);

        var tdAct = document.createElement("td");
        var acts = document.createElement("div");
        acts.className = "row-actions";
        var wUrl = watchByCompany[row.company_name] || "";

        var playBtn = document.createElement("button");
        playBtn.type = "button";
        playBtn.className = "btn btn-sm btn-primary";
        playBtn.textContent = "Смотреть";
        playBtn.addEventListener("click", function () {
          playRecord(row.company_name, row.rel_video_url, row.rel_processed_url, wUrl);
        });
        acts.appendChild(playBtn);

        if (wUrl) {
          var wA = document.createElement("a");
          wA.href = wUrl;
          wA.target = "_blank";
          wA.rel = "noopener";
          wA.className = "btn btn-sm";
          wA.textContent = "/watch";
          acts.appendChild(wA);
        }

        if (!row.processed_video_url) {
          var zoomBtn = document.createElement("button");
          zoomBtn.type = "button";
          zoomBtn.className = "btn btn-sm";
          zoomBtn.textContent = "Обработать zoom";
          zoomBtn.addEventListener("click", function () { triggerProcess(row.id, zoomBtn); });
          acts.appendChild(zoomBtn);
        }

        var delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn btn-sm btn-danger";
        delBtn.textContent = "Удалить";
        delBtn.addEventListener("click", function () {
          openConfirm(
            "Удалить видео?",
            "Будет удалена запись для «" + row.company_name + "» и связанные файлы из uploads/.",
            "Удалить",
            function () { deleteRecord(row.id); },
            true
          );
        });
        acts.appendChild(delBtn);

        tdAct.appendChild(acts);
        tr.appendChild(tdAct);
        tbody.appendChild(tr);
      });
    }

    function syncFilterChips() {
      document.querySelectorAll("[data-filter]").forEach(function (chip) {
        chip.setAttribute("aria-pressed", chip.getAttribute("data-filter") === state.filter ? "true" : "false");
      });
    }

    /* Data refresh */
    async function refreshAll(silent) {
      try {
        var responses = await Promise.all([
          fetch("/api/share_links"),
          fetch("/videos")
        ]);
        var shareData = await responses[0].json();
        var videosData = await responses[1].json();
        if (!responses[0].ok) throw new Error(shareData.error || "Ошибка /api/share_links");
        if (!responses[1].ok) throw new Error(videosData.error || "Ошибка /videos");

        state.items = shareData.items || [];
        state.stats = shareData.stats || state.stats;
        state.secretConfigured = !!shareData.secret_configured;
        state.videos = (videosData || []).map(function (r) {
          var origFile = (r.video_url || "").split("/").pop() || "";
          var zoomFile = (r.processed_video_url || "").split("/").pop() || "";
          r.rel_video_url = origFile ? ("/media/" + origFile) : "";
          r.rel_processed_url = zoomFile ? ("/media/" + zoomFile) : "";
          return r;
        });

        renderStats();
        renderLinksTable();
        renderVideosTable();
        renderQuickTags();
        if (!silent) showToast("Данные обновлены.", "ok");
      } catch (err) {
        showToast("Не удалось обновить данные: " + err.message, "err");
      }
    }

    /* Actions */
    async function generateLinks(companyName, force, btn) {
      var origLabel = btn ? btn.textContent : "";
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Генерация…";
      }
      try {
        var payload = { force: !!force };
        if (companyName) payload.company_name = companyName;
        var res = await fetch("/api/video_links/generate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        var data = await res.json();
        setLog("<-- HTTP " + res.status + "\\n" + JSON.stringify(data, null, 2));
        if (!res.ok) {
          showToast(data.error || ("Ошибка HTTP " + res.status), "err");
          return;
        }
        showToast(
          "Готово: создано " + data.created + ", обновлено " + data.regenerated + ", пропущено " + data.skipped + ".",
          "ok"
        );
        await refreshAll(true);
      } catch (err) {
        showToast("Ошибка сети при генерации ссылок.", "err");
      } finally {
        if (btn) {
          btn.disabled = !state.secretConfigured;
          btn.textContent = origLabel;
        }
      }
    }

    async function queryVideoURL() {
      var name = byId("queryCompanyInput").value.trim();
      if (!name) return;
      try {
        var res = await fetch("/get_video_url?company_name=" + encodeURIComponent(name));
        var data = await res.json();
        setLog("<-- GET /get_video_url HTTP " + res.status + "\\n" + JSON.stringify(data, null, 2));
        if (res.ok && data.video_url) {
          var match = state.items.find(function (i) { return i.company_name === data.company_name; });
          playRecord(
            data.company_name,
            data.video_url,
            data.processed_video_url,
            match && match.watch_url ? match.watch_url : ""
          );
        } else {
          showToast(data.error || "Видео не найдено.", "err");
          closePlayer();
        }
      } catch (err) {
        showToast("Ошибка сети при запросе видео.", "err");
        closePlayer();
      }
    }

    async function triggerProcess(videoId, btn) {
      var orig = btn.textContent;
      btn.disabled = true;
      btn.textContent = "Обработка…";
      try {
        var res = await fetch("/jobs/" + videoId + "/process", { method: "POST" });
        var data = await res.json();
        setLog("<-- POST /jobs/" + videoId + "/process HTTP " + res.status + "\\n" + JSON.stringify(data, null, 2));
        if (!res.ok) {
          showToast(data.error || "Не удалось обработать видео.", "err");
        } else {
          showToast("Zoom-версия готова для «" + data.company_name + "».", "ok");
          await refreshAll(true);
        }
      } catch (err) {
        showToast("Ошибка при запуске обработки zoom.", "err");
      } finally {
        btn.disabled = false;
        btn.textContent = orig;
      }
    }

    async function deleteRecord(videoId) {
      try {
        var res = await fetch("/videos/" + videoId + "?delete_files=1", { method: "DELETE" });
        var data = await res.json();
        setLog("<-- DELETE /videos/" + videoId + " HTTP " + res.status + "\\n" + JSON.stringify(data, null, 2));
        if (!res.ok) {
          showToast(data.error || "Не удалось удалить запись.", "err");
        } else {
          showToast("Запись видео удалена.", "ok");
          await refreshAll(true);
        }
      } catch (err) {
        showToast("Ошибка сети при удалении.", "err");
      }
    }

    async function deleteAllVideos() {
      try {
        var res = await fetch("/videos?all=1&delete_files=1", { method: "DELETE" });
        var data = await res.json();
        setLog("<-- DELETE /videos?all=1 HTTP " + res.status + "\\n" + JSON.stringify(data, null, 2));
        if (!res.ok) {
          showToast(data.error || "Не удалось очистить таблицу.", "err");
        } else {
          closePlayer();
          showToast("Удалено записей: " + data.deleted_count + ".", "ok");
          await refreshAll(true);
        }
      } catch (err) {
        showToast("Ошибка сети при очистке видео.", "err");
      }
    }

    /* Wire static controls */
    byId("refreshAllBtn").addEventListener("click", function () { refreshAll(false); });
    byId("linksSearchInput").addEventListener("input", function (e) {
      state.search = e.target.value || "";
      renderLinksTable();
    });
    document.querySelectorAll("[data-filter]").forEach(function (chip) {
      chip.addEventListener("click", function () {
        state.filter = chip.getAttribute("data-filter");
        syncFilterChips();
        renderLinksTable();
      });
    });

    byId("generateMissingBtn").addEventListener("click", function () {
      generateLinks(null, false, byId("generateMissingBtn"));
    });

    byId("regenerateAllBtn").addEventListener("click", function () {
      openConfirm(
        "Перегенерировать все токены?",
        "Токены /watch?id=… для всех компаний с видео будут пересчитаны из VIDEO_LINK_SECRET. Если секрет менялся, старые отправленные ссылки перестанут работать.",
        "Перегенерировать все",
        function () { generateLinks(null, true, byId("regenerateAllBtn")); },
        false
      );
    });

    byId("queryVideoBtn").addEventListener("click", queryVideoURL);
    byId("queryCompanyInput").addEventListener("keydown", function (e) {
      if (e.key === "Enter") queryVideoURL();
    });

    byId("uploadForm").addEventListener("submit", async function (e) {
      e.preventDefault();
      var company = byId("uploadCompanyInput").value.trim();
      var fileInput = byId("uploadFileInput");
      var sidecarInput = byId("uploadSidecarInput");
      var btn = byId("uploadSubmitBtn");
      if (!company || !fileInput.files || fileInput.files.length === 0) return;

      var fd = new FormData();
      fd.append("company_name", company);
      fd.append("file", fileInput.files[0]);
      if (sidecarInput.files && sidecarInput.files.length > 0) {
        fd.append("sidecar", sidecarInput.files[0]);
      }

      btn.disabled = true;
      btn.textContent = "Загрузка…";
      try {
        var res = await fetch("/upload", { method: "POST", body: fd });
        var data = await res.json();
        setLog("<-- POST /upload HTTP " + res.status + "\\n" + JSON.stringify(data, null, 2));
        if (!res.ok) {
          showToast(data.error || "Ошибка загрузки.", "err");
        } else {
          byId("uploadForm").reset();
          showToast("Видео загружено для «" + data.company_name + "».", "ok");
          await refreshAll(true);
        }
      } catch (err) {
        showToast("Ошибка сети при загрузке файла.", "err");
      } finally {
        btn.disabled = false;
        btn.textContent = "Загрузить";
      }
    });

    byId("syncVideosBtn").addEventListener("click", async function () {
      var btn = byId("syncVideosBtn");
      btn.disabled = true;
      btn.textContent = "Синхронизация…";
      try {
        var res = await fetch("/sync", { method: "POST" });
        var data = await res.json();
        setLog("<-- POST /sync HTTP " + res.status + "\\n" + JSON.stringify(data, null, 2));
        if (!res.ok) {
          showToast(data.error || "Ошибка синхронизации.", "err");
        } else {
          showToast("Синхронизировано записей: " + data.count + ".", "ok");
          await refreshAll(true);
        }
      } catch (err) {
        showToast("Ошибка сети при синхронизации.", "err");
      } finally {
        btn.disabled = false;
        btn.textContent = "Синхронизировать (/sync)";
      }
    });

    byId("deleteAllVideosBtn").addEventListener("click", function () {
      openConfirm(
        "Удалить все видео?",
        "Все записи из таблицы videos и соответствующие файлы в uploads/ будут удалены без возможности восстановления.",
        "Удалить все",
        deleteAllVideos,
        true
      );
    });

    byId("launchRecordBtn").addEventListener("click", async function () {
      var statusEl = byId("interactiveStatus");
      var url = byId("interactiveUrlInput").value.trim() || "https://duckduckgo.com";
      var name = byId("interactiveNameInput").value.trim() || "My_F5_Test";
      statusEl.textContent = "Запуск…";
      try {
        var res = await fetch("/record/interactive", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url: url, company_name: name })
        });
        var data = await res.json();
        setLog("<-- POST /record/interactive HTTP " + res.status + "\\n" + JSON.stringify(data, null, 2));
        if (data.status === "host_launch_required") {
          statusEl.textContent = data.message;
        } else if (data.status === "completed") {
          statusEl.textContent = "Запись завершена и добавлена в список.";
          await refreshAll(true);
        } else {
          statusEl.textContent = data.error || "Не удалось запустить запись.";
        }
      } catch (err) {
        statusEl.textContent = "Сервер в контейнере Docker: для записи с окном браузера на Windows запустите scripts\\\\record_interactive.bat";
      }
    });

    byId("fetchVideosJsonBtn").addEventListener("click", async function () {
      var res = await fetch("/videos");
      var data = await res.json();
      setLog("<-- GET /videos HTTP " + res.status + "\\n" + JSON.stringify(data, null, 2));
    });

    byId("fetchLinksJsonBtn").addEventListener("click", async function () {
      var res = await fetch("/api/share_links");
      var data = await res.json();
      setLog("<-- GET /api/share_links HTTP " + res.status + "\\n" + JSON.stringify(data, null, 2));
    });

    /* Initial paint */
    renderStats();
    renderLinksTable();
    renderVideosTable();
    renderQuickTags();
    setActiveTab(state.activeTab, false);
  })();
  </script>
</body>
</html>
"""
