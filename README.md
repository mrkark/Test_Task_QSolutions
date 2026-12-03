# QSolutions: Docker Web Service & Company Impressum Extraction with DeepSeek

Веб-сервис и программный комплекс для:
1. **Задание 1 & 2**: автоматической записи, хранения, зумирования (Camtasia-style zoom effect) и предпросмотра видео в Docker (`web`: Apache 2.4 + `mod_wsgi` + Flask + FFmpeg, `db`: PostgreSQL 16).
2. **Задание 3**: импорта реестра компаний из CSV, веб-интерфейса загрузки, поиска страниц Impressum/Imprint, оптимизации токенов и структурированного извлечения юридических реквизитов через DeepSeek API.
3. **Задание 4**: автономного AI-агента добавления товара Magento в корзину и захвата чекаута.
4. **Задание 5**: записи видео ввода почтового адреса на чекауте Magento с расширением QWFV и подсветкой курсора/кликов.

### 📁 Структура проекта
* `python/` — весь Python-код проекта:
  * `web_service.py`, `apply_zoom.py`, `video_client.py` — веб-сервис (Flask + PostgreSQL + FFmpeg zoom) и клиент загрузки.
  * `impressum.py`, `enrich_companies.py`, `view_companies.py` — извлечение и просмотр реквизитов Impressum (Задание 3).
  * `magento_cart_agent.py` — AI-агент корзины и чекаута Magento (Задание 4).
  * `capture_address_video.py`, `address_entry.py` — запись ввода адреса с расширением QWFV (Задание 5).
  * `qscript.py`, `capture_video.py`, `record_interactive.py`, `sync_videos.py`, `set_deepseek_key.py` — утилиты записи и синхронизации.
* `docker/` — `Dockerfile`, `docker-compose.yml`, `apache.conf`, `app.wsgi`, `entrypoint.sh`, `schema.sql` — инфраструктура Docker, Apache и PostgreSQL.
* `config/` — конфигурация окружения (`config/.env.example` и локальный `config/.env`).
* `docs/` — проектная документация (`TEST_TASK_v2.pdf`).
* `data/` — входные и выходные файлы данных (`companies.csv`, `input.csv`, `urls.txt`, `sample_zoom.json`, `sample_address_video_results.json`, `results.json`).
* `tests/` — все автотесты (`test_address_entry.py`, `test_magento_cart_agent.py`, `test_service.py`, `test_task3.py`, `test_zoom.py`).
* `scripts/` — `.bat` и `.sh` скрипты быстрого запуска для Windows и Linux/macOS.
* `video/`, `uploads/`, `checkout_screenshots/`, `extensions/` — записанные видео, медиа-загрузки Docker, скриншоты чекаута и Chrome-расширение QWFV.

---

## 🌐 Развертывание и сетевая конфигурация (любой хост / IP / домен)

Сервис полностью готов к работе **как локально, так и на удаленном сервере / VPS / в локальной сети** (не привязан к `localhost`):
* **Apache**: настроен с директивой `ServerAlias *` — корректно принимает запросы по любому IP-адресу, хостнейму или доменному имени.
* **Flask эндпоинты**: генерируют внешние ссылки динамически через `request.host_url` — все ссылки на медиа и страницы адаптируются к адресу, по которому обратился клиент (например, `http://192.168.1.100:8000` или `http://my-server.com:8000`).
* **Docker Compose**: пробрасывает порты `0.0.0.0:8000:80` (веб) и `0.0.0.0:5432:5432` (PostgreSQL), делая их доступными извне.
* **CLI-скрипты**: скрипты `python/enrich_companies.py`, `python/view_companies.py` и клиенты поддерживают подключение к любой внешней базе данных через аргументы `--db-host <IP>` (или переменную окружения `DB_HOST`).

### Быстрый запуск Docker-стека:

```bash
# Клонирование и переход в репозиторий
cd Test_Task_QSolutions

# Сборка и запуск контейнеров в фоне
docker compose --env-file config/.env -f docker/docker-compose.yml up --build -d

# Проверка статуса (web и db должны быть healthy / running)
docker compose -f docker/docker-compose.yml ps
```

Доступ к веб-интерфейсу:
* Локально: **`http://localhost:8000`**
* На удаленном сервере / в локальной сети: **`http://<IP_ИЛИ_ДОМЕН_СЕРВЕРА>:8000`**

---

## 🏢 Задание 3: Импорт компаний и извлечение данных Impressum через DeepSeek

### 1. Настройка DeepSeek API ключа

Ключ API хранится в файле `config/.env` (добавлен в `.gitignore` и защищен от коммитов):
* **Быстрая настройка в 1 клик (Windows)**: запустите `scripts\set_deepseek_key.bat` или выполните:
  ```bash
  python python/set_deepseek_key.py <ВАШ_DEEPSEEK_API_KEY>
  ```
* Ключ автоматически считывается скриптом `python/enrich_companies.py` и пробрасывается в контейнер веб-сервиса через `docker/docker-compose.yml` (`DEEPSEEK_API_KEY: ${DEEPSEEK_API_KEY:-}`).

---

### 2. Импорт CSV и веб-интерфейс (§1, §3)

* **`GET /upload_companies`** — минималистичный HTML-интерфейс для загрузки CSV через браузер:
  * Откройте `http://<HOST>:8000/upload_companies`
  * Выберите CSV-файл (например, `data/companies.csv`) и нажмите **Upload & Import**.
* **`POST /upload_companies`** — программный эндпоинт загрузки CSV (`multipart/form-data`, поле `file`):
  ```bash
  curl -F "file=@data/companies.csv" http://<HOST>:8000/upload_companies
  # Ответ: {"imported": 0, "total_rows": 2, "updated": 2}
  ```
  * Формат CSV: кодировка UTF-8, разделитель `;`, квалификатор `"`, колонки: `URL;Company Name;Language;Country;Postcode;City;Street;HouseNo;Web`.
  * **Идемпотентность**: при повторном импорте обновляются только исходные поля CSV (`ON CONFLICT (company_name) DO UPDATE`). Статус обработки (`status`), найденный `impressum_url` и извлеченные юридические данные **не затираются**.
* **`GET /companies`** — получение всех записей в JSON. Поддерживает фильтрацию по статусу:
  * `GET /companies?status=0` — только успешно распознанные компании с полным адресом;
  * `GET /companies?status=pending` (или `?status=null`) — только ожидающие обработки.
* **`GET /companies/<company_name>`** — детальные данные одной компании в JSON (возвращает 404, если компания не найдена).

---

### 3. Скрипт обогащения данных `enrich_companies.py` (§4)

Автономный скрипт подключается к PostgreSQL, обрабатывает компании в порядке возрастания `id`:
1. Нормализует адрес сайта (`web`): при пустом значении ставит `status = 5` (`NO_WEBSITE`), при отсутствии схемы добавляет `https://`.
2. Загружает главную страницу и находит ссылку на Impressum/Imprint (сначала по точному тексту, затем по `href`, с резолвом относительных URL). Если ссылка не найдена — ставит `status = 1` (`NO_IMPRESSUM_LINK_FOUND`).
3. Загружает страницу Impressum, очищает невидимый/служебный HTML (`script`, `style`, `nav`, `header`, `footer`, `form` и т.д.) и оптимизирует текст по бюджету токенов.
4. Отправляет очищенный текст в DeepSeek API (режим `json_object`, системный промпт с эталонной схемой).
5. Проверяет полноту реквизитов и выставляет статус:
   * `0 (OK)`: поля извлечены и адрес полный (`postcode`, `city`, `street`, `house_no`);
   * `2 (PARSING_FAILED)`: пустой ответ или нет распознанных полей;
   * `3 (ADDRESS_INCOMPLETE)`: реквизиты есть, но адрес неполный;
   * `4 (ERROR)`: ошибка сети / HTTP 4xx/5xx / ошибка API (обработка остальных компаний продолжается без падения).
6. **Декомпозиция адреса**: извлеченный адрес сохраняется как в виде единой строки `postal_address`, так и распарсенным по отдельным колонкам PostgreSQL: `postcode` (PostalCode), `city` (City), `street` (Street), `house_no` (HouseNo) и `country` для дальнейших задач.

#### Примеры запуска:
```bash
# Обработка всех ожидающих компаний (status IS NULL или status <> 0)
python python/enrich_companies.py

# Подключение к внешней/удаленной базе данных:
python python/enrich_companies.py --db-host 192.168.1.100 --db-port 5432

# Обработка конкретной компании:
python python/enrich_companies.py --company "Barolo & Champagne GbR"

# Тестовый прогон без списания токенов DeepSeek:
python python/enrich_companies.py --dry-run
```

---

### 4. Оптимизация бюджета токенов `impressum.py` (§5 — The Core Challenge)

Отправка всей страницы Impressum целиком неэффективна из-за информационного шума (куки-баннеры, навигация, списки категорий, футеры и дисклеймеры). 

Реализована стратегия **двусторонней обрезки («Sandwich cut»)**:
1. **Порог**: `MAX_TEXT_CHARS = 8000` (~2000 токенов). Если текст меньше порога — отправляется без изменений.
2. **Фильтрация шума**: удаление строк boilerplate (баннеры согласия с куки, меню, ссылки категорий).
3. **Head Anchor**: поиск открывающего заголовка юридического блока (`Impressum`, `Angaben gemäß § 5 TMG / DDG`, `Anbieterkennzeichnung`) с оценкой плотности юридических терминов.
4. **Tail Anchors**: поиск последнего вхождения юридических маркеров (телефон с кодом `+49`, номер плательщика НДС `DE\d{9}`, e-mail, `HRB/HRA/Amtsgericht`, ответственные лица `Geschäftsführer/Vorstand`).
5. **Срез**: сохраняется блок `[head_start - margin : last_tail_match + 400 chars]`.
6. **Верификация**: проверка сохранения смысловых якорей и логирование экономии.

> **Результат на реальных данных**: на компании `Barolo & Champagne GbR` объем текста сократился с **8 992** до **3 444** символов — **экономия 61.7% токенов** с сохранением 100% необходимых реквизитов.

---

### 5. Просмотр данных в PostgreSQL (`python/view_companies.py` / `scripts/view_companies.bat`)

Утилита для наглядного отображения состояния таблицы `companies`:
```bash
# Сводная таблица (ID, компания, статус, Street & HouseNo, Postcode & City, VAT, реестр)
python python/view_companies.py
# (или scripts\view_companies.bat)

# Полная карточка всех реквизитов (включая распарсенные поля адреса) и raw_json:
python python/view_companies.py --detail

# Поиск конкретной компании:
python python/view_companies.py --company "nutrimmun"

# Подключение к удаленному серверу:
python python/view_companies.py --db-host 192.168.1.100
```

---

### 6. Автоматическое тестирование

Для запуска тестов **только Задания 3**:
* **Windows (1 клик)**: `scripts\test_task3.bat`
* **Командная строка**:
  ```bash
  python -m unittest tests/test_task3.py -v
  ```

Набор включает 23 автотеста:
* Нормализация URL и регистронезависимый поиск Impressum/Imprint с фолбэком по `href`;
* Очистка тегов HTML и алгоритм sandwich cut оптимизации токенов;
* Логика выставления статусов `0 (OK)`, `1 (NO_IMPRESSUM)`, `2 (PARSING_FAILED)`, `3 (ADDRESS_INCOMPLETE)`, `4 (ERROR)`, `5 (NO_WEBSITE)`;
* Тест JSON-модели DeepSeek с моком;
* Интеграционные тесты веб-эндпоинтов `GET/POST /upload_companies`, `GET /companies`, `GET /companies/<name>`;
* **Сквозные тесты на компаниях из `companies.csv`**:
  * `test_21_companies_csv_end_to_end` — загрузка `companies.csv`, проверка сохранения в БД, резолв ссылок и извлечение реквизитов;
  * `test_22_companies_csv_reimport_preserves_enrichment` — проверка идемпотентности и сохранения результатов обогащения при повторном импорте;
  * `test_23_parsed_address_fields_stored_in_postgres` — прямая проверка сохранения и корректности отдельных колонок `postcode`, `city`, `street`, `house_no` в PostgreSQL.

---

## 📹 Задания 1 & 2: Видеосервис и Camtasia Zoom

* **Горячая клавиша F5**: 1-е нажатие — приближение к точке мыши (Zoom-In), 2-е нажатие — отдаление (Zoom-Out).
* **Скрипт интерактивной записи**: `scripts\record_interactive.bat` (или `python python/record_interactive.py --url https://duckduckgo.com`).
* **Постобработка FFmpeg**: `python python/apply_zoom.py --video <path_to_video>`.
* **Тесты видеосервиса**:
  ```bash
  # Тесты зума
  python -m pytest tests/test_zoom.py -v
  # Интеграционные тесты API сервиса
  python tests/test_service.py -v
  ```

---

## 🤖 Задание 4: AI Browser Agent — добавление товара Magento в корзину и захват чекаута

Автономный AI-агент на базе **Browser-Use 1.0.6** и **Playwright Chromium**, управляемый моделью **DeepSeek** (маршрутизация через провайдер `pydantic-ai` `deepseek:deepseek-flash` с поддержкой thinking mode). Агент самостоятельно анализирует структуру сайта, определяет тип страницы и платформу, закрывает всплывающие оверлеи/куки, находит и добавляет товар в корзину, валидирует состояние через кастомный инструмент чтения `localStorage`, переходит в чекаут и делает скриншот формы доставки.

### 🏛️ Архитектура решения

1. **Launcher**: Запускает Playwright Chromium с постоянным контекстом (`launch_persistent_context`) на выделенном порту отладки (`--remote-debugging-port=<port>` и `--remote-allow-origins=*`), применяет stealth-скрипты скрытия автоматизации (`navigator.webdriver`, спуфинг языков и плагинов) и опциональные куки/прокси.
2. **CDP Bridge**: Подключает библиотеку Browser-Use к запущенному браузеру через CDP (`Browser(cdp_url=..., keep_alive=True)`), позволяя агенту управлять той же сессией.
3. **Custom Tool (`verify_magento_cart`)**: Зарегистрирован через декоратор `@tools.action`. Так как в Browser-Use 1.0 кастомные инструменты не получают хэндл страницы из фреймворка, инструмент самостоятельно подключается к общему браузеру по CDP, фильтрует вкладки по текущему хосту (исключая утечки корзин с предыдущих доменов) и читает ключ `mage-cache-storage` из `localStorage`.
4. **Agent Prompt**: Высокоуровневый системный workflow без ветвлений `if/else` по типу URL в коде — агент сам классифицирует страницу (главная, категория, товар), отклоняет баннеры согласия (Usercentrics, CookieFirst, eRecht24), выбирает обязательные опции товара, вызывает инструмент верификации корзины и переходит к чекауту до формы адреса доставки.
5. **Orchestration Loop & Ground Truth**:
   * Итерация по списку URL из входного файла (нормализация доменов без схемы `shop.de` -> `https://shop.de`, пропуск комментариев `#` и пустых строк).
   * **Независимая верификация корзины**: скрипт не полагается на самоотчет агента, а напрямую перепроверяет `mage-cache-storage` в `localStorage` страницы.
   * **Детекция Cloudflare**: обнаружение капчи, экрана "Just a moment...", кук `__cf_bm` / `cf_clearance`, элемента `#challenge-form` и HTTP 403, фиксация статуса `blocked` без бесконечных попыток обхода.
   * **Детекция не-Magento платформ**: распознавание маркеров Shopify (`window.Shopify`, `/cart.js`), WooCommerce, Shopware, JTL с фиксацией статуса `platform_mismatch`.
   * **Checkout Screenshot**: скрипт по CDP находит страницу оформления заказа (`checkout`, `onepage`, `kasse`) и сохраняет снимок в `checkout_screenshots/<NN>_<domain>.png`.

---

### 🚀 Быстрый запуск

#### 1. Установка зависимостей
```bash
pip install -r requirements.txt
```

> **Примечание**: При отсутствии установленного Chromium в Playwright скрипт поддерживает запуск системного Google Chrome или Microsoft Edge через флаг `--channel chrome` или `--channel msedge`.

#### 2. Настройка ключа API
Создайте файл `config/.env` (на основе `config/.env.example`) или установите переменную окружения:
```bash
DEEPSEEK_API_KEY=sk-your-key-here
```

#### 3. Запуск агента

* **Базовый запуск со списком сайтов по умолчанию (`data/urls.txt`)**:
  ```bash
  python python/magento_cart_agent.py
  ```

* **Остановка после первого успешного чекаута (`--stop-on-success`)**:
  ```bash
  python python/magento_cart_agent.py --stop-on-success
  ```

* **Запуск в фоновом (headless) режиме**:
  ```bash
  python python/magento_cart_agent.py --headless
  ```

* **Запуск с использованием установленного системного браузера Chrome / Edge**:
  ```bash
  python python/magento_cart_agent.py --channel chrome
  # или
  python python/magento_cart_agent.py --channel msedge
  ```

* **Параметры командной строки**:
  | Параметр | По умолчанию | Описание |
  |---|---|---|
  | `--urls` | `data/urls.txt` | Путь к файлу со списком URL (по одному на строку) |
  | `--llm` | `auto` | Провайдер LLM (`auto`, `deepseek`, `openai`, `anthropic`, `google`) |
  | `--model` | `deepseek:deepseek-flash` | Идентификатор модели (маршрутизируется через `pydantic-ai`) |
  | `--api-key` | `None` | Переопределение API ключа (по умолчанию из `config/.env`) |
  | `--cdp-port` | `9222` | Порт удаленной отладки Chrome DevTools Protocol |
  | `--channel` | `None` | Канал браузера (`chrome` или `msedge`) |
  | `--headless` | `False` | Флаг запуска без графического интерфейса браузера |
  | `--max-steps` | `25` | Максимальное количество шагов агента на один URL |
  | `--timeout` | `180.0` | Таймаут обработки одного URL в секундах |
  | `--stop-on-success` | `False` | Остановить цикл после первой подтвержденной корзины |
  | `--screenshot-dir`| `checkout_screenshots` | Каталог для сохранения скриншотов чекаута |
  | `--output` | `data/results.json` | Путь к результирующему JSON-файлу |
  | `--env-file` | `config/.env` | Путь к файлу переменных окружения |

---

### 🧪 Запуск автотестов Задания 4

Для проверки функций нормализации URL, сопоставления хостов, обработки структуры корзины Magento и генерации промптов:
```bash
python -m pytest tests/test_magento_cart_agent.py -v
```

---

## 🧩 Задание 5: Запись ввода почтового адреса на чекауте Magento с расширением QWFV

Инструмент (`capture_address_video.py` + `address_entry.py`) проходит по таблице `companies` в PostgreSQL, отбирает компании без записи в `videos` (или с пустым `video_url`) и записывает видеоролик ввода реального адреса компании на форме доставки (чекаута) Magento с активным Chrome-расширением **QWFV integration** (`autofill` и `autocomplete`) и визуализацией курсора/кликов через `page.screencast`.

### 1. Установка расширения QWFV и зависимости

1. Установите зависимости (требуется `playwright>=1.59.0` для `page.screencast` и встроенный Chromium):
   ```bash
   pip install -r requirements.txt
   playwright install chromium
   ```
2. Скачайте и распакуйте расширение QWFV так, чтобы `manifest.json` находился внутри папки `./extensions/qwfv-integration-chrome-extension-1.0.0/`:
   ```bash
   mkdir -p extensions/qwfv-integration-chrome-extension-1.0.0
   curl -L -o qwfv.zip https://download.qaddress.com/test/qwfv-integration-chrome-extension-1.0.0.zip
   unzip qwfv.zip -d extensions/qwfv-integration-chrome-extension-1.0.0
   ```
   *(На Windows PowerShell: `Invoke-WebRequest https://download.qaddress.com/test/qwfv-integration-chrome-extension-1.0.0.zip -OutFile qwfv.zip; Expand-Archive qwfv.zip -DestinationPath extensions/qwfv-integration-chrome-extension-1.0.0`)*

### 2. Профиль Chrome (`launch_persistent_context`) и ограничения

* **Постоянный профиль обязателен**: Chromium загружает распакованные расширения только при запуске через `launch_persistent_context(user_data_dir=..., headless=False, args=["--disable-extensions-except=...", "--load-extension=..."])`. Каталог `.chrome-profile` сохраняет состояние расширения и сессию между шагами (корзина → чекаут → запись). Для сброса профиля передайте `--clean-profile`.
* **Встроенный Chromium Playwright**: не используйте `--channel chrome` или `--channel msedge`, так как современные версии Google Chrome и Edge отключили флаги боковой загрузки (`--load-extension`).
* **Headed-режим и Screencast**: браузер запускается только в видимом режиме (`headless=False`). Запись запускается через `page.screencast.show_actions(cursor="pointer", duration=600)` + `page.screencast.start(...)` **ровно в момент**, когда форма адреса доставки видна на экране (без `record_video_dir`).

### 3. Сценарий работы

1. Выбор компаний из `companies`, у которых отсутствует запись в `videos` (или `video_url` пуст).
2. Проверка наличия всех 4 полей адреса (`postcode`, `city`, `street`, `house_no`). Если какое-то поле отсутствует — запускается фолбэк-извлечение из Impressum (Задание 3, без перезаписи уже заполненных колонок). При неполном адресе после фолбэка выставляется `status = 3` (`ADDRESS_INCOMPLETE`) и компания пропускается.
3. Переход на сайт компании, добавление товара в корзину (с проверкой `mage-cache-storage`), переход к форме адреса доставки чекаута.
4. Старт `page.screencast` с указателем мыши и подсветкой кликов.
5. Детерминированный ввод адреса:
   * Выбор страны `Deutschland` и подтверждение значения;
   * Клик по полю индекса (`postcode`) и ввод индекса;
   * Проверка автозаполнения города (`city_autofilled`); если город не подставился автоматически — посимвольный ввод города с паузой 500–700 мс после каждой буквы и выбор из выпадающего списка `.q-autocomplete-suggestion` кликом мыши;
   * Посимвольный ввод улицы с паузой 500–700 мс после каждой буквы и выбор подсказки кликом мыши;
   * Дописывание `" " + house_no` в конец поля улицы (или в отдельное поле номера дома, если оно присутствует). Заказ никогда не отправляется.
6. Остановка записи, загрузка видео на сервер (`POST /upload`, Задание 1), обновление `companies` в PostgreSQL и сохранение отчета JSON (`data/sample_address_video_results.json`).

### 4. Запуск и параметры CLI

```bash
# Обработать все компании без видео (используя config/.env)
python python/capture_address_video.py

# Обработать конкретную компанию и остановиться после первой успешной записи
python python/capture_address_video.py --company "nutrimmun GmbH" --stop-on-first

# Ограничить пакет и указать кастомный путь к профилю/расширению
python python/capture_address_video.py --limit 3 --extension-dir ./extensions/qwfv-integration-chrome-extension-1.0.0 --profile-dir ./.chrome-profile --output data/sample_address_video_results.json
```

Основные флаги (дублируются через переменные окружения `QWFV_*` / `DB_*`):
`--company`, `--limit`, `--extension-dir`, `--profile-dir`, `--server`, `--video-dir`, `--width`, `--height`, `--stop-on-first`, `--env-file`, `--output`, `--no-upload`, `--clean-profile`.

### 5. Автотесты Задания 5

```bash
python -m pytest tests/test_address_entry.py -v
```


