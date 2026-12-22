# QSolutions — Платформа автоматизации браузера, записи видео и извлечения данных компаний

Программный комплекс на базе Python, Playwright, Flask, Apache (`mod_wsgi`), FFmpeg, PostgreSQL 16 и DeepSeek API.

## Оглавление

1. [Структура проекта](#структура-проекта)
2. [Быстрый старт](#быстрый-старт)
3. [Сводка по заданиям](#сводка-по-заданиям)
4. [Задание 1 — Видеосервис и CSV-запись (`qscript.py`, `web_service.py`)](#задание-1--видеосервис-и-csv-запись)
5. [Задание 2 — Интерактивный зум (`F5`) и FFmpeg-обработка](#задание-2--интерактивный-зум-f5-и-ffmpeg-обработка)
6. [Задание 3 — Импорт компаний и извлечение Impressum через DeepSeek](#задание-3--импорт-компаний-и-извлечение-impressum-через-deepseek)
7. [Задание 4 — AI-агент корзины и чекаута Magento](#задание-4--ai-агент-корзины-и-чекаута-magento)
8. [Задание 5 — Запись ввода адреса на чекауте с расширением QWFV](#задание-5--запись-ввода-адреса-на-чекауте-с-расширением-qwfv)
9. [Задание 6 — Shareable HTML5-плеер с обфусцированными ссылками](#задание-6--shareable-html5-плеер-с-обфусцированными-ссылками)
10. [Управление БД и удаление видео компаний](#управление-бд-и-удаление-видео-компаний)
11. [Автотесты](#автотесты)

---

## Структура проекта

```text
Test_Task_QSolutions/
├── python/                  # Весь Python-код: веб-сервис, CLI-утилиты, AI-агенты
│   ├── web_service.py       # Flask-сервис + PostgreSQL + дашборд + REST API
│   ├── qscript.py           # Playwright-автоматизация (SVG-курсор, ripple, callout, F5 zoom)
│   ├── capture_video.py     # Пакетная запись видео по CSV
│   ├── record_interactive.py# Интерактивная запись браузера оператором
│   ├── apply_zoom.py        # Постобработка видео через FFmpeg zoompan
│   ├── video_client.py      # HTTP-клиент для /upload, /sync, /process, /videos
│   ├── sync_videos.py       # Синхронизация локальной папки video/ с Docker-БД
│   ├── delete_videos.py     # Частичное и полное удаление видео компаний из БД
│   ├── impressum.py         # Поиск Impressum, очистка HTML (sandwich cut), DeepSeek API
│   ├── enrich_companies.py  # Пакетное обогащение таблицы companies в PostgreSQL
│   ├── view_companies.py    # CLI-просмотр таблицы companies
│   ├── set_deepseek_key.py  # Сохранение DEEPSEEK_API_KEY в config/.env
│   ├── magento_cart_agent.py# AI-агент добавления товара в корзину Magento (Browser-Use)
│   ├── capture_address_video.py # Оркестратор записи ввода адреса с QWFV
│   ├── address_entry.py     # Детерминированный ввод адреса на чекауте Magento
│   ├── video_links.py       # Task 6: HMAC-токены ссылок, MIME-типы, валидация времени просмотра
│   ├── make_video_links.py  # Task 6: генерация/сохранение/печать ссылок /watch?id=<token>
│   └── ui_templates.py      # HTML/CSS/vanilla-JS шаблоны дашборда, импорта CSV и плеера /watch
├── docker/                  # Инфраструктура Docker, Apache и PostgreSQL
│   ├── Dockerfile
│   ├── docker-compose.yml
│   ├── apache.conf
│   ├── app.wsgi
│   ├── entrypoint.sh
│   └── schema.sql
├── config/                  # Переменные окружения
│   ├── .env.example         # Шаблон конфигурации
│   └── .env                 # Локальные секреты (в .gitignore)
├── data/                    # Входные и выходные данные
│   ├── input.csv            # Входной CSV для Задания 1
│   ├── companies.csv        # Входной CSV компаний для Задания 3
│   ├── urls.txt             # Список магазинов Magento для Задания 4
│   ├── sample_zoom.json     # Пример sidecar-файла зума
│   ├── sample_address_video_results.json
│   └── results.json         # Результаты прогона Задания 4 (в .gitignore)
├── scripts/                 # Быстрые .bat и .sh скрипты для Windows и Linux/macOS
├── tests/                   # Автотесты (pytest и unittest)
├── docs/                    # Техническое задание (TEST_TASK_v2.pdf)
├── video/                   # Локально записанные .webm видео и .zoom.json sidecar-файлы
├── uploads/                 # Медиафайлы веб-сервиса
├── checkout_screenshots/    # Скриншоты чекаута (Задание 4)
├── extensions/              # Распакованное Chrome-расширение QWFV (Задание 5)
├── .dockerignore            # Исключает секреты (config/.env) и тяжёлые локальные артефакты из образа
├── pyproject.toml           # Настройки пакета и pytest
└── requirements.txt         # Зависимости Python
```

---

## Быстрый старт

### 1. Зависимости Python и браузеры

```bash
pip install -r requirements.txt
python -m playwright install chromium
```

### 2. Конфигурация окружения (`config/.env`)

Создайте `config/.env` на основе `config/.env.example`, задайте ключ DeepSeek API командой и сгенерируйте секрет для ссылок Task 6:

```bash
# Windows: scripts\set_deepseek_key.bat
python python/set_deepseek_key.py <ВАШ_DEEPSEEK_API_KEY>

# Task 6: длинный случайный секрет HMAC для /watch?id=<token>
python -c "import secrets; print('VIDEO_LINK_SECRET=' + secrets.token_hex(32))"
# добавьте выведенную строку в config/.env (и при необходимости VIDEO_BASE_URL=http://localhost:8000)
```

Файл `config/.env` добавлен в `.gitignore` и не попадает в Git.

### 3. Запуск Docker-стека (Apache + Flask + PostgreSQL)

```bash
# Вариант 1: скрипт для Windows / Linux
scripts\docker_setup.bat
# или ./scripts/docker_setup.sh

# Вариант 2: вручную из корня проекта
docker compose --env-file config/.env -f docker/docker-compose.yml up -d --build
docker compose -f docker/docker-compose.yml ps
```

После запуска:
- Веб-дашборд (3 вкладки: **Ссылки**, **Видео**, **Инструменты и API**): `http://localhost:8000` (или `http://<IP_СЕРВЕРА>:8000`)
- Менеджер ссылок `/watch` (редирект на вкладку): `http://localhost:8000/links`
- Загрузка CSV компаний: `http://localhost:8000/upload_companies`
- PostgreSQL 16: `localhost:5432`, база `videos`, пользователь `video_user`

---

## Сводка по заданиям

| Задание | Назначение | Основные файлы |
|---|---|---|
| **1** | CSV-запись действий браузера + веб-сервис хранения и просмотра видео | `python/qscript.py`, `python/capture_video.py`, `python/web_service.py`, `python/video_client.py` |
| **2** | Camtasia-зум по `F5` и постобработка FFmpeg `zoompan` | `python/apply_zoom.py`, `python/record_interactive.py`, `python/sync_videos.py` |
| **3** | Импорт компаний из CSV, поиск Impressum и извлечение реквизитов DeepSeek | `python/impressum.py`, `python/enrich_companies.py`, `python/view_companies.py` |
| **4** | Автономный AI-агент корзины и чекаута Magento + скриншоты | `python/magento_cart_agent.py` |
| **5** | Запись ввода почтового адреса на чекауте Magento с расширением QWFV | `python/capture_address_video.py`, `python/address_entry.py` |
| **6** | Shareable HTML5-плеер `/watch?id=<token>` с HMAC-токенами, учётом просмотров и end screen | `python/web_service.py`, `python/video_links.py`, `python/make_video_links.py`, `docker/schema.sql` |

---

## Задание 1 — Видеосервис и CSV-запись

### Запись видео по CSV

Скрипт `python/capture_video.py` читает CSV с разделителем `;` (по умолчанию `data/input.csv`) и вызывает `qscript.CaptureVideo_Magento(...)`:
- отображает SVG-курсор с жёлтой подсветкой, click-ripple и `ShowCallout(...)`;
- плавно перемещает курсор, вводит запрос посимвольно и открывает первый результат DuckDuckGo;
- сохраняет `.webm` в `./video` и при наличии активного сервера загружает видео в Docker.

```bash
# Базовый запуск (читает data/input.csv)
python python/capture_video.py

# Только локальная запись без загрузки на сервер
python python/capture_video.py data/input.csv --no-server

# Скрипт быстрого запуска (Windows / Linux)
scripts\run.bat
```

### Веб-сервис и сетевая конфигурация

Сервис готов к работе как локально, так и на внешнем сервере:
- **Apache** настроен с `ServerAlias *` (`docker/apache.conf`);
- **Flask** формирует ссылки динамически через `request.host_url`;
- **Порты** `8000:80` (веб) и `5432:5432` (PostgreSQL) проброшены наружу в `docker/docker-compose.yml`.

Основные эндпоинты видеосервиса:
- `GET /` — удобный дашборд с вкладками **Ссылки**, **Видео**, **Инструменты и API** (поддерживается `?tab=links|videos|tools`, `GET /links` редиректит на `/?tab=links`);
- `GET /api/share_links` — сводка компаний и видео (`FULL OUTER JOIN`), готовые ссылки `/watch?id=<token>`, колонка `video_opened` и статус `secret_configured` (сам секрет и `companies.id` не возвращаются);
- `POST /api/video_links/generate` — веб-аналог `make_video_links.py` (параметры JSON: `company_name`, `force`, `base_url`);
- `GET /watch?id=<token>` — публичный нативный HTML5-плеер с учётом просмотров и end screen;
- `POST /watch_progress` — запись максимального времени просмотра (`> 5` с) в `companies.video_opened`;
- `POST /upload` — загрузка видео (`file`, `company_name`, опционально `sidecar`, `processed_file`);
- `POST /sync` — сканирование `uploads/` и регистрация файлов в PostgreSQL;
- `GET /videos` — JSON-список всех записей из таблицы `videos`;
- `GET /get_video_url?company_name=...` — ссылки на оригинал и обработанное видео;
- `POST /jobs/<id>/process`, `POST /process` — запуск FFmpeg-обработки зума;
- `DELETE /videos`, `DELETE /videos/<id>` — частичное или полное удаление видео (подробности ниже).

---

## Задание 2 — Интерактивный зум (`F5`) и FFmpeg-обработка

- **Горячая клавиша `F5`** (или экранная кнопка `Zoom (F5)`): 1-е нажатие — Zoom-In к курсору, 2-е нажатие — Zoom-Out.
- **Интерактивная запись оператором**:
  ```bash
  scripts\record_interactive.bat
  # или напрямую:
  python python/record_interactive.py --name "Test_Company" --url "https://duckduckgo.com"
  ```
- **Постобработка FFmpeg**:
  ```bash
  python python/apply_zoom.py --video video/Alpha_Magento_Solutions.webm
  ```
- **Пакетная синхронизация локальных видео в Docker**:
  ```bash
  scripts\sync_videos.bat
  # или:
  python python/sync_videos.py
  ```

---

## Задание 3 — Импорт компаний и извлечение Impressum через DeepSeek

### 1. Импорт CSV (`companies`)

- Веб-форма: `http://<HOST>:8000/upload_companies`
- Программный импорт:
  ```bash
  curl -F "file=@data/companies.csv" http://localhost:8000/upload_companies
  ```
- Формат CSV: UTF-8, разделитель `;`, кавычки `"`, колонки `URL;Company Name;Language;Country;Postcode;City;Street;HouseNo;Web`.
- Повторный импорт идемпотентен (`ON CONFLICT (company_name) DO UPDATE`) и не затирает уже извлечённые реквизиты, `status`, `impressum_url` и `raw_json`.
- Фильтрация API: `GET /companies`, `GET /companies?status=0`, `GET /companies?status=pending`, `GET /companies/<company_name>`.

### 2. Обогащение через DeepSeek (`python/enrich_companies.py`)

Скрипт проходит по записям в порядке `id`, находит ссылку на Impressum/Imprint, очищает HTML, сокращает шум стратегией **двусторонней обрезки («Sandwich cut»)** в `python/impressum.py` (`MAX_TEXT_CHARS = 8000`), вызывает DeepSeek API (`json_object`) и сохраняет как полный адрес (`postal_address`), так и распарсенные колонки `postcode`, `city`, `street`, `house_no`.

Коды статусов:
- `0` — `OK` (реквизиты и полный адрес извлечены);
- `1` — `NO_IMPRESSUM_LINK_FOUND`;
- `2` — `PARSING_FAILED`;
- `3` — `ADDRESS_INCOMPLETE`;
- `4` — `ERROR` (ошибка сети / HTTP / API);
- `5` — `NO_WEBSITE`.

```bash
# Обработка всех ожидающих компаний
python python/enrich_companies.py

# Обработка конкретной компании или удалённой БД
python python/enrich_companies.py --company "Barolo & Champagne GbR"
python python/enrich_companies.py --db-host 192.168.1.100 --dry-run
```

---

## Задание 4 — AI-агент корзины и чекаута Magento

Автономный агент на базе `browser-use==1.0.6` и Playwright Chromium (через CDP-мост):
- нормализует список URL из файла (`data/urls.txt`);
- закрывает cookie-баннеры, выбирает товар и обязательные опции, добавляет в корзину;
- проверяет корзину независимо через чтение `mage-cache-storage` из `localStorage` (`verify_magento_cart`);
- детектирует Cloudflare (`blocked`) и не-Magento платформы (`platform_mismatch`);
- переходит на чекаут и сохраняет скриншот в `checkout_screenshots/<NN>_<domain>.png`, а отчёт — в `data/results.json`.

```bash
# Базовый запуск
python python/magento_cart_agent.py

# Остановка после первого успешного чекаута / headless / системный браузер
python python/magento_cart_agent.py --stop-on-success
python python/magento_cart_agent.py --headless --channel chrome
```

Основные флаги: `--urls` (`data/urls.txt`), `--llm`, `--model`, `--api-key`, `--cdp-port`, `--channel`, `--headless`, `--max-steps`, `--timeout`, `--stop-on-success`, `--screenshot-dir` (`checkout_screenshots`), `--output` (`data/results.json`), `--env-file` (`config/.env`).

---

## Задание 5 — Запись ввода адреса на чекауте с расширением QWFV

1. Скачайте и распакуйте расширение QWFV так, чтобы `manifest.json` лежал в `./extensions/qwfv-integration-chrome-extension-1.0.0/`:
   ```bash
   mkdir -p extensions/qwfv-integration-chrome-extension-1.0.0
   curl -L -o qwfv.zip https://download.qaddress.com/test/qwfv-integration-chrome-extension-1.0.0.zip
   unzip qwfv.zip -d extensions/qwfv-integration-chrome-extension-1.0.0
   ```
   *(PowerShell: `Invoke-WebRequest https://download.qaddress.com/test/qwfv-integration-chrome-extension-1.0.0.zip -OutFile qwfv.zip; Expand-Archive qwfv.zip -DestinationPath extensions/qwfv-integration-chrome-extension-1.0.0`)*

2. Сценарий `python/capture_address_video.py` + `python/address_entry.py`:
   - выбирает компании из `companies`, у которых нет записи в `videos` (или пустой `video_url`);
   - при нехватке полей адреса запускает фолбэк Impressum (Задание 3);
   - открывает встроенный Chromium через `launch_persistent_context` (headless запрещён, т.к. иначе не загружается распакованное расширение);
   - добавляет товар в корзину, переходит к форме адреса доставки и запускает `page.screencast` с подсветкой курсора/кликов;
   - выбирает `Deutschland`, вводит `postcode`, проверяет автозаполнение города (иначе вводит посимвольно и кликает `.q-autocomplete-suggestion`), вводит улицу и номер дома;
   - загружает видео на сервер (`POST /upload`) и сохраняет отчёт в `data/address_video_results.json`.

```bash
# Единый .bat-лаунчер записи видео (Windows: меню для Заданий 1, 2 и 5)
scripts\record_video.bat

# Или прямой запуск CLI:
python python/capture_address_video.py
python python/capture_address_video.py --company "nutrimmun GmbH" --stop-on-first
python python/capture_address_video.py --limit 3 --output data/sample_address_video_results.json
```

---

## Задание 6 — Shareable HTML5-плеер с обфусцированными ссылками

Публичная страница плеера открывается по непрозрачному токену: `http://<host>:8000/watch?id=<token>`. Сырой последовательный `companies.id` в URL и HTML не попадает.

- **Токен ссылки**: `HMAC-SHA256(key=VIDEO_LINK_SECRET, message=str(company_id))` (64 hex-символа); генерация и проверка — `python/video_links.py` + `python/web_service.py`. Секрет читается только из переменной окружения `VIDEO_LINK_SECRET` (`.env`/Docker), в коде и Git его нет.
- **Схема БД** (`docker/schema.sql`, идемпотентная миграция в `web_service.init_db()` и `enrich_companies.ensure_table_exists()`):
  - `companies.link_token TEXT UNIQUE` — `NULL`, пока ссылка не сгенерирована; уникальный индекс ускоряет поиск токена;
  - `companies.video_opened INTEGER NOT NULL DEFAULT 0` — колонка «VideoOpened»: максимальное учитываемое время просмотра в секундах.
- **`GET /watch?id=<token>`**:
  - нет/пустой `id` → стилизованная страница `400` с коротким сообщением;
  - неизвестный токен или отсутствие видео → стилизованная страница `404` («Link invalid or unknown.»), без раскрытия причины и без эха токена;
  - успех → адаптивная HTML-страница с нативным `<video id="player" width="640" height="360" controls playsinline preload="metadata">`, `<source src="<videos.video_url>" type="video/webm|video/mp4|...">` (MIME по расширению), именем компании, баннером ошибки загрузки с кнопкой Retry и скрытым `#endscreen`.
- **`POST /watch_progress`** (`{"token": "...", "seconds": 12.5}`):
  - валидирует `seconds` (конечное неотрицательное число, ограничение 24 ч) и `token`;
  - `seconds <= 5` → `200`, в БД ничего не пишется;
  - `seconds > 5` → `UPDATE companies SET video_opened = GREATEST(video_opened, %s), updated_at = NOW() WHERE link_token = %s RETURNING video_opened;` — сохраняется самый долгий просмотр, а не последний/сумма; в ответе возвращается фактическое значение `video_opened`; неизвестный токен → `404`.
- **Клиентский JS (vanilla, без фреймворков)**:
  - накапливает только фактическое время воспроизведения (`play`/`playing`; таймер останавливается на `pause`, `seeking`, `waiting`, `stalled`, `ended`, а возобновляется после `seeked` только при готовом воспроизведении);
  - отправляет прогресс на `ended`, `pagehide`, `beforeunload` и `visibilitychange` (`hidden`) через `navigator.sendBeacon(...)` с fallback на `fetch(..., { keepalive: true })` и дедупликацией повторных значений; таймер не сбрасывается при скрытии вкладки/bfcache;
  - на `ended` показывает статический end screen `#endscreen` со ссылкой **Try our Demo Shop** → `https://demo.magento.qaddress.com` (`target="_blank" rel="noopener"`), без автоперехода и автозапуска.
- **Удобный веб-интерфейс (вкладка «Ссылки» на `/` и `/links`)**:
  - 4 живые метрики: количество видео, компаний, активных ссылок `/watch` и просмотров `> 5` с;
  - поиск по компании/сайту и фильтры (`Все`, `С видео`, `Есть ссылка`, `Нужна ссылка`, `Просмотрены (> 5 с)`, `Только видео (нет в companies)`);
  - генерация ссылок в один клик (для одной компании, всех недостающих или принудительная перегенерация всех токенов с диалогом подтверждения);
  - копирование ссылки `/watch?id=…` (с fallback для HTTP), быстрый предпросмотр оригинала/Zoomed, открытие публичного плеера `/watch` и отображение `VideoOpened`;
  - на мобильных экранах таблицы автоматически складываются в карточки (container queries), все подтверждения работают через нативный `<dialog>`, загрузка CSV на `/upload_companies` поддерживает drag-and-drop и показывает результат импорта прямо на странице;
  - `.dockerignore` исключает `config/.env`, `.chrome-profile/`, `video/` и архивы из Docker-образа.
- **Ссылки и секрет**:
  - добавьте `VIDEO_LINK_SECRET=<длинная случайная строка>` в локальный `config/.env` (не коммитится; образец — `config/.env.example`);
  - `VIDEO_BASE_URL` (по умолчанию `http://localhost:8000`) используется `make_video_links.py` при печати ссылок;
  - оба переданы в `docker/docker-compose.yml` и `docker/apache.conf` (`PassEnv`).
  - В CLI `python python/view_companies.py` также отображаются колонки `VideoOpened` и наличие `Link`.

```bash
# Сгенерировать секрет (вписать в config/.env как VIDEO_LINK_SECRET=...)
python -c "import secrets; print(secrets.token_hex(32))"

# Пересобрать и запустить стек Task 1 (Apache + mod_wsgi + Flask + PostgreSQL)
docker compose --env-file config/.env -f docker/docker-compose.yml up -d --build

# Сгенерировать, сохранить и напечатать ссылки /watch?id=... для компаний с видео
python python/make_video_links.py
python python/make_video_links.py --company "nutrimmun GmbH" --base-url http://localhost:8000
python python/make_video_links.py --base-url http://<HOST>:8000

# Принудительно перегенерировать все токены (например, после ротации VIDEO_LINK_SECRET)
python python/make_video_links.py --force
```

Повторный запуск `make_video_links.py` идемпотентен: компании с уже сохранённым `link_token` пропускаются (ссылка печатается), а с `--force` токены пересчитываются и перезаписываются. `GET /media/<filename>` и Apache `Alias /media /app/uploads` поддерживают Range-запросы, поэтому перемотка в плеере работает.

---

## Управление БД и удаление видео компаний

### Просмотр компаний (`companies`)

```bash
scripts\view_companies.bat
# или:
python python/view_companies.py
python python/view_companies.py --detail --company "nutrimmun"
```

### Частичное и полное удаление видео (`videos`)

Скрипт `python/delete_videos.py` (и обёртки `scripts/delete_videos.bat` / `scripts/delete_videos.sh`) позволяет безопасно просматривать, частично удалять или полностью очищать записи из таблицы `videos` в PostgreSQL (а при `--delete-files` — также удалять связанные медиафайлы).

```bash
# Интерактивное меню (Windows / Linux)
scripts\delete_videos.bat
./scripts/delete_videos.sh

# Показать текущие записи в таблице videos
python python/delete_videos.py --list

# Предпросмотр без изменений (--dry-run)
python python/delete_videos.py --pattern "Test" --dry-run

# Частичное удаление по названию компании или ID
python python/delete_videos.py --company "nutrimmun GmbH" --yes
python python/delete_videos.py --id 1 --id 2 --delete-files --yes

# Частичное удаление только обработанных (zoomed) версий — оригинал сохраняется
python python/delete_videos.py --company "Alpha_Magento_Solutions" --only-processed --yes

# Полное удаление всех видео компаний из БД (и файлов с диска при --delete-files)
python python/delete_videos.py --all --yes
python python/delete_videos.py --all --delete-files --yes

# Удаление через HTTP API работающего веб-сервиса
python python/delete_videos.py --server http://127.0.0.1:8000 --company "ClientCorp" --delete-files --yes
```

Эквивалентные HTTP-эндпоинты в `web_service.py`:
- `DELETE /videos/<id>?only_processed=0&delete_files=1` — удалить одну запись по ID;
- `DELETE /videos?company_name=...` / `?ids=1,2` / `?pattern=...` — частичное удаление;
- `DELETE /videos?all=1&delete_files=1` — полное удаление всех записей.

---

## Автотесты

```bash
# Полный прогон скриптом (Windows / Linux)
scripts\run_tests.bat
./scripts/run_tests.sh

# Юнит-тесты и Playwright/FFmpeg-тесты (pytest)
python -m pytest tests/test_zoom.py tests/test_magento_cart_agent.py tests/test_address_entry.py tests/test_delete_videos.py tests/test_watch.py -v

# Тесты Задания 3 (unittest + PostgreSQL)
python -m unittest tests/test_task3.py -v
# или scripts\test_task3.bat

# Интеграционные тесты API работающего веб-сервиса
python tests/test_service.py -v
```
