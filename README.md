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
9. [Управление БД и удаление видео компаний](#управление-бд-и-удаление-видео-компаний)
10. [Автотесты](#автотесты)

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
│   └── address_entry.py     # Детерминированный ввод адреса на чекауте Magento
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

Создайте `config/.env` на основе `config/.env.example` или задайте ключ DeepSeek API командой:

```bash
# Windows: scripts\set_deepseek_key.bat
python python/set_deepseek_key.py <ВАШ_DEEPSEEK_API_KEY>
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
- Веб-дашборд: `http://localhost:8000` (или `http://<IP_СЕРВЕРА>:8000`)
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
- `GET /` — дашборд с плеером, загрузкой, синхронизацией и удалением видео;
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
python -m pytest tests/test_zoom.py tests/test_magento_cart_agent.py tests/test_address_entry.py tests/test_delete_videos.py -v

# Тесты Задания 3 (unittest + PostgreSQL)
python -m unittest tests/test_task3.py -v
# или scripts\test_task3.bat

# Интеграционные тесты API работающего веб-сервиса
python tests/test_service.py -v
```
