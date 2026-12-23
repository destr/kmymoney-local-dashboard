# Локальный кабинет KMyMoney — план реализации

> **Для агентов-исполнителей:** ОБЯЗАТЕЛЬНЫЙ ПОД-НАВЫК: используйте superpowers:subagent-driven-development или superpowers:executing-plans, чтобы выполнять этот план задача за задачей. Шаги отмечаются чекбоксами (`- [ ]`).

**Цель:** Локальное браузерное приложение, которое читает `.kmy` без изменения исходника и показывает отчёты «Результат» и «Пассивный доход» по портфелю, вкладам и их объединению.

**Архитектура:** Приложение разрабатывается, тестируется и запускается в Docker. Runtime-образ на `python:3.12-slim-bookworm` содержит backend, собранный SPA и `gnupg`; dev-сервис монтирует исходники, но все зависимости установлены в образ. Backend принимает `.kmy` в память, разбирает XML KMyMoney и загружает нормализованные данные в SQLite `:memory:`. Расчёты — точные `Fraction` в базовой валюте файла; SPA на React/Vite получает JSON-срезы и drill-down. Docker Compose публикует только `127.0.0.1:8000`, а `config.json` с правами `0600` хранится в именованном томе `/data`.

**Стек:** Docker + Docker Compose; `python:3.12-slim-bookworm`, `node:22-bookworm-slim` (только сборка/разработка), `gnupg`, `pinentry-curses`; Python 3.12, FastAPI, Uvicorn, Pydantic, pytest, `fractions.Fraction`, `sqlite3`, `subprocess(gpg)`; React + TypeScript + Vite, Recharts, Vitest + Testing Library. Все npm-ассеты собираются локально в образе, CDN и телеметрия не используются; на хосте не нужны Python/Node.

**Спецификация:** `docs/superpowers/specs/2026-12-23-kmymoney-local-dashboard-design.md`

## Общие ограничения

- Всё разрабатывается и проверяется внутри Docker: на хосте достаточно Docker Engine/Compose. Runtime-сервис публикует порт только как `127.0.0.1:8000:8000`; внутри контейнера процесс слушает `0.0.0.0:8000` (иначе проброс порта не работает), но наружу контейнер не доступен.
- Все команды из шагов выполняются из корня репозитория через dev-контейнер и записаны уже в контейнерном виде: `docker compose run --rm dev pytest ...`, `docker compose run --rm dev npm --prefix frontend test -- --run ...`. После изменения зависимостей или Dockerfile — `docker compose build dev`; запуск приложения — `docker compose up --build app` (или `-d`).
- `Dockerfile` многостадийный: `dev` и `runtime`. Runtime-образ не содержит Node и dev-зависимостей; SPA собирается в `node:22-bookworm-slim` и копируется как статические файлы. В dev-образе есть Python-зависимости, Node/npm, `gnupg`, `pinentry-curses`, `git`; Python venv лежит вне bind-mount (`/opt/venv`), frontend `node_modules` — в именованном volume.
- На хосте не создаются `.venv`/`node_modules`; `config.json` не попадает в git и исходники, а хранится в volume `/data/config.json` (`0600`).
- Исходный `.kmy` не изменяется; расшифрованные байты и XML живут только в памяти процесса, временные расшифрованные файлы не создаются. GPG-каталог хоста по умолчанию в контейнер не монтируется; при недоступности ключа в контейнере используется загрузка уже расшифрованного `.kmy`.
- Никаких исходящих сетевых запросов во время работы приложения и внешних CDN/шрифтов/котировок.
- Пароль/секретный ключ не сохраняется, не передаётся аргументом командной строки и не попадает в логи; ошибка `gpg` не логирует stderr с данными.
- На диске постоянно хранится только `config.json` (`0600`): роли счетов по ID, параметры вкладов по ID, пользовательские настройки; без сумм, описаний операций и персональных данных.
- Вся арифметика сумм, количеств, цен и курсов — точные `Fraction` из рациональных строк KMyMoney; округление только при сериализации/отображении.
- Базовая валюта отчётов — `kmm-baseCurrency` из `KEYVALUEPAIRS` файла; в первой версии переключателя валют нет.
- Основная база дохода, yield on cost и прогноза — gross до налога; net и удержанный налог показываются рядом. Прогноз никогда не входит в фактические итоги.
- Последняя дата данных (`as_of`) — максимальная дата проводок/цен в файле, а не сегодняшняя дата. Окно 12 месяцев и прогноз отсчитываются от неё; история выплат и владения используется с начала данных.
- Оценка на дату `T` — только последняя известная цена/курс не позже `T`; котировка старше `as_of` помечается «последняя цена на <дата>» и предупреждением.
- Любая агрегированная цифра раскладывается до операций; сумма drill-down равна цифре; неразнесённый остаток показывается явно, а не скрывается.
- `Общее` = `Портфель` + `Вклады` на одном периоде; внутренние переводы между охватами исключаются из внешних потоков.
- Поддержаны реальные особенности файла: многопроводочные дивиденды/купоны, отрицательные сторнирующие проводки, `Split`, `Add` с отрицательными shares, устаревшие котировки. Неизвестные типы/действия дают явное предупреждение.
- Нет IMOEX-сравнения, анализа расходов/бюджетов/кредитов, редактирования `.kmy`, автозагрузки котировок и налогового планирования «сверху».

## Фокус ревью

- **Многопроводочная выплата с налогом/комиссией/отрицательной корректировкой:** gross, tax, fee, cash и сторно должны попасть в правильные компоненты без двойного счёта; отрицательная корректировка уменьшает факт, а не отбрасывается.
- **Корпоративные действия `Split` и `Add` с отрицательными shares:** сплит/консолидация меняет количество и цену за бумагу без выбытия и P&L; списание в ноль даёт реализованный убыток; неоднозначный `Add` сохраняет стоимость и выдаёт предупреждение.
- **Устаревшая или отсутствующая котировка/курс:** as-of оценка не использует будущую цену; при отсутствии цены на дату позиция получает явный статус/предупреждение, а не нулевую или выдуманную стоимость.
- **Переводы между портфелем и вкладом, валютные остатки и внешние потоки:** внутренний перевод не становится доходом/расходом ни в одном режиме; внешние потоки дают верные `C`/`W`, а валютный эффект не теряется.
- **Граничные и пустые данные:** нет вкладов/дивидендов/цен, нулевые потоки, убыточный портфель, пустой диапазон дат и неизвестные типы операций не роняют API/UI и дают понятные сообщения.
- **Docker-границы и сохраняемость:** порт опубликован только на `127.0.0.1`; конфиг переживает пересоздание контейнера в volume, но не лежит в исходниках; тесты и сборка работают в контейнере без хостовых Python/Node и без временных расшифрованных файлов на диске.

---

## Структура файлов

```text
Dockerfile             # стадии base/dev/runtime (+ frontend-builder в задаче 12)
docker-compose.yml     # app (127.0.0.1:8000, том /data) + dev
.dockerignore
pyproject.toml
backend/app/
  __init__.py
  models.py          # dataclasses домена и DTO, без ввода-вывода
  rational.py        # разбор Fraction/дат, форматирование
  config_store.py    # config.json 0600, схема, миграция v1
  kmy_xml.py         # XML KMyMoney -> RawFile
  gpg_decrypt.py     # определение формата и gpg stdin->stdout
  importer.py        # байты -> ImportService -> SessionStore
  session_store.py   # SQLite :memory:, загрузка RawFile, запросы
  classifier.py      # типы операций, категории, действия
  roles.py           # авто-подсказки ролей и валидация разметки
  price_book.py      # as-of цены/курсы, stale-флаги
  ledger.py          # остатки, позиции, FIFO-партии, потоки
  result_engine.py   # R, XIRR, разложение, сверка режимов
  passive_income.py  # факт, yield on cost, прогноз, календарь
  schemas.py         # Pydantic-схемы запросов/ответов
  api.py             # маршруты FastAPI и ошибки
  main.py            # фабрика app, статика SPA, запуск с KMY_HOST/KMY_PORT
backend/tests/
  conftest.py
  fixtures/sample.kmy
  test_rational.py
  test_config_store.py
  test_kmy_xml.py
  test_gpg_decrypt.py
  test_session_store.py
  test_roles.py
  test_price_book.py
  test_ledger.py
  test_result_engine.py
  test_passive_income.py
  test_api.py
  test_acceptance.py
scripts/import_check.py
README.md
frontend/
  package.json, vite.config.ts, tsconfig.json, index.html
  src/main.tsx, App.tsx, api.ts, types.ts, format.ts
  src/components/AppShell.tsx, ScopeSwitch.tsx, ImportPanel.tsx,
    DecompositionCards.tsx, DrilldownDrawer.tsx, MonthlyBars.tsx,
    EventCalendar.tsx, DepositEditor.tsx, AccountRoleEditor.tsx
  src/pages/ImportPage.tsx, ResultPage.tsx, PassiveIncomePage.tsx,
    DepositsPage.tsx, SettingsPage.tsx
  src/test/setup.ts, fixtures.ts
  src/App.test.tsx, pages/result.test.tsx, pages/passive-deposits-settings.test.tsx
```

## Задача 1: Контейнерный каркас проекта и точная рациональная арифметика

**Файлы:**
- Создать: `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `pyproject.toml`, `backend/app/__init__.py`, `backend/app/rational.py`, `backend/tests/test_rational.py`, `backend/tests/conftest.py`

**Интерфейсы:**
- Использует: ничего.
- Предоставляет: `parse_fraction(text: str) -> Fraction`, `format_money(value: Fraction, digits: int = 2) -> str`, `parse_date(text: str) -> date`, `month_key(d: date) -> str`; Docker-образы `dev`/`runtime` и сервисы `dev`/`app` в Compose.

- [ ] **Шаг 1: Написать падающий тест и каркас контейнера**

Тест:

```python
from fractions import Fraction
from datetime import date
from backend.app.rational import parse_fraction, format_money, parse_date

def test_parse_fraction_exact_and_negative():
    assert parse_fraction("-7369/100") == Fraction(-7369, 100)
    assert parse_fraction("429/2") == Fraction(429, 2)
    assert parse_fraction("0/1") == Fraction(0)
    assert parse_date("2026-12-23T14:49:54+03:00") == date(2026, 12, 23)

def test_format_money_rounds_half_up_for_display():
    assert format_money(Fraction(1, 3)) == "0.33"
    assert format_money(Fraction(-1, 8)) == "-0.13"
```

Минимальные стадии `Dockerfile`: `base` на `python:3.12-slim-bookworm` с `gnupg`, `pinentry-curses`, `tini`; `node` на `node:22-bookworm-slim`; `dev` на `base` копирует Node/npm из `node`, ставит `git` и Python dev-зависимости в `/opt/venv` (`UV_PROJECT_ENVIRONMENT` не нужен; использовать `pip install -e ".[dev]"`), с `PATH=/opt/venv/bin:$PATH`, рабочей директорией `/app` и небуферизованным Python; `runtime` на `base` ставит prod-зависимости, создаёт непривилегированного пользователя, владеющего `/data`, и `CMD` для uvicorn (основной сервис добавляется в задаче 11; сейчас образ собирается, но не запускается). `docker-compose.yml`: `dev` собирает target `dev`, монтирует `.:/app`, `command: sleep infinity`, окружение `KMY_DASHBOARD_CONFIG=/tmp/kmymoney-dev/config.json`; `app` собирает target `runtime`, публикует только `127.0.0.1:8000:8000`, окружение `KMY_HOST=0.0.0.0`, `KMY_PORT=8000`, `KMY_DASHBOARD_CONFIG=/data/config.json`, именованный том `kmymoney_data:/data`. `.dockerignore` исключает `.git`, `.venv`, `node_modules`, `frontend/node_modules`, `frontend/dist`, кеши, `config.json`, `*.kmy`, локальные данные. `pyproject.toml` настраивает поиск пакетов, pytest `testpaths = ["backend/tests"]`, runtime-зависимости `fastapi`, `uvicorn[standard]`, `python-multipart`, `pydantic`, dev-зависимости `pytest`, `httpx`.

- [ ] **Шаг 2: Запустить тест в dev-контейнере и убедиться, что он падает**

Запустить: `docker compose build dev && docker compose run --rm dev pytest backend/tests/test_rational.py -v`
Ожидается: образ собирается со всеми зависимостями; тест ПАДАЕТ с `ModuleNotFoundError` / функцией не определена.

- [ ] **Шаг 3: Реализовать минимальные рациональные функции**

`parse_fraction` разбивает строку по `/`, проверяет ненулевой знаменатель и возвращает `Fraction(int(num), int(den))` (целые числа — `Fraction(int(text))`). `parse_date` принимает префикс ISO-даты `YYYY-MM-DD`. `month_key` возвращает `YYYY-MM`. `format_money` использует целочисленное округление сотых half-away-from-zero. Добавить `backend/__init__.py` и `backend/tests/__init__.py`, если они нужны pytest. Убедиться, что `docker compose config` валиден и на хосте не требуется устанавливать зависимости.

- [ ] **Шаг 4: Запустить тест и проверки контейнера**

Запустить:
```bash
docker compose run --rm dev pytest backend/tests/test_rational.py -v
docker compose config
docker compose run --rm dev sh -c 'python --version && node --version && npm --version && gpg --version | head -1'
```
Ожидается: PASS (2 теста); конфиг Compose валиден; версии Python/Node/npm/gpg печатаются из контейнера.

- [ ] **Шаг 5: Закоммитить**

```bash
git add Dockerfile docker-compose.yml .dockerignore pyproject.toml backend/app backend/tests
git commit -m "chore: add Dockerized scaffold and exact rational helpers"
```

## Задача 2: Постоянное хранилище конфигурации с гарантиями приватности

**Файлы:**
- Создать: `backend/app/config_store.py`, `backend/tests/test_config_store.py`
- Изменить: `backend/app/models.py` (создать при отсутствии с доменными типами конфигурации)

**Интерфейсы:**
- Использует: ничего.
- Предоставляет: enum `AccountRole` (`PORTFOLIO`, `DEPOSIT`, `OTHER`), dataclass `DepositParams` (`rate_annual: Fraction` — годовая ставка в процентах, например `16` = 16% годовых, `start_date: date`, `end_date: date`, `frequency: Literal["monthly","quarterly","semiannual","end"]`, `capitalization: bool`, `note: str`), `ConfigStore(path: Path)` с `load() -> AppConfig`, `save(config: AppConfig) -> None`, `reset() -> None`; пишет JSON-схему `version: 1`, `roles: dict[str,str]`, `deposits: dict[str, dict]`, `settings: dict`. `AppConfig` не содержит сумм и описаний операций.

- [ ] **Шаг 1: Написать падающий тест**

```python
from datetime import date
from fractions import Fraction
import json, stat
from backend.app.config_store import ConfigStore
from backend.app.models import AccountRole, AppConfig, DepositParams

def test_config_roundtrip_is_private_and_0600(tmp_path):
    store = ConfigStore(tmp_path / "config.json")
    params = DepositParams(rate_annual=Fraction(16), start_date=date(2025, 1, 1),
                           end_date=date(2027, 1, 1), frequency="monthly",
                           capitalization=False, note="")
    cfg = AppConfig(roles={"A000073": AccountRole.DEPOSIT.value},
                    deposits={"A000073": params})
    store.save(cfg)
    mode = stat.S_IMODE((tmp_path / "config.json").stat().st_mode)
    assert mode == 0o600
    assert store.load() == cfg
    raw = json.loads((tmp_path / "config.json").read_text())
    assert set(raw) == {"version", "roles", "deposits", "settings"}
    assert "amount" not in json.dumps(raw).lower()
```

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose run --rm dev pytest backend/tests/test_config_store.py -v`
Ожидается: FAIL из-за отсутствующего модуля.

- [ ] **Шаг 3: Реализовать типы конфигурации в `models.py` и `ConfigStore`**

Сериализовать ставку `Fraction` строкой `"16"` или `"12.5"`; даты в ISO; атомарная запись через временный файл рядом + `os.chmod(0o600)` до замены; отсутствующий файл загружать как пустой `AppConfig`; отклонять неизвестные поля и неподдерживаемую версию схемы; `reset()` удаляет файл, если он есть. Значения не логировать.

- [ ] **Шаг 4: Запустить тест и убедиться, что он проходит**

Запустить: `docker compose run --rm dev pytest backend/tests/test_config_store.py -v`
Ожидается: PASS.

- [ ] **Шаг 5: Закоммитить**

```bash
git add backend/app/models.py backend/app/config_store.py backend/tests/test_config_store.py
git commit -m "feat: add private 0600 config store"
```

## Задача 3: Безопасный парсер XML KMyMoney

**Файлы:**
- Создать: `backend/app/kmy_xml.py`, `backend/tests/fixtures/sample.kmy`, `backend/tests/test_kmy_xml.py`
- Изменить: `backend/app/models.py`

**Интерфейсы:**
- Использует: `parse_fraction`, `parse_date`.
- Предоставляет: сырые dataclasses `RawFile(file_version, base_currency, accounts: tuple[RawAccount,...], securities: tuple[RawSecurity,...], currencies: tuple[RawCurrency,...], prices: tuple[RawPricePair,...], transactions: tuple[RawTransaction,...], data_min: date|None, data_max: date|None, warnings: tuple[str,...])`; `RawAccount(id, parent_id, type_code, name, currency, opened)`; `RawSecurity(id, name, symbol, type_code, trading_currency)`; `RawPricePair(from_id, to_id, prices: tuple[RawPrice(date, price, source),...])`; `RawTransaction(id, post_date, entry_date, commodity, memo, splits)`; `RawSplit(id, account_id, value, shares, price, action, memo)`; `parse_kmy_xml(data: bytes) -> RawFile`.

- [ ] **Шаг 1: Написать падающий тест**

Фикстура содержит `VERSION id="1"`, `KEYVALUEPAIRS` с `kmm-baseCurrency="RUB"`, счета типов 7/15/1/2/12/13, бумагу `E1`, одну пару цен `E1->RUB`, многопроводочный `Dividend` с отрицательными рациональными значениями, купон `IntIncome` и действие `Split`. Тест:

```python
from datetime import date
from fractions import Fraction
from backend.app.kmy_xml import parse_kmy_xml

def test_parse_realistic_multisplit_and_exact_values(sample_kmy_bytes):
    raw = parse_kmy_xml(sample_kmy_bytes)
    assert raw.base_currency == "RUB"
    assert raw.accounts[0].id == "A1"
    tx = next(t for t in raw.transactions if t.id == "T_DIV")
    assert [s.action for s in tx.splits] == ["", "", "", "Dividend"]
    assert tx.splits[1].value == Fraction(-935, 1)
    assert tx.splits[2].value == Fraction(121, 1)
    assert raw.data_min == date(2024, 1, 1)
    assert raw.data_max == date(2024, 6, 30)
```

Дополнительно проверить: `parse_kmy_xml(b"<KMYMONEY><FILEINFO/>...")` при отсутствии базовой валюты даёт предупреждение, а fallback `base_currency="RUB"` применяется только если список валют содержит RUB; некорректный XML или XML с DOCTYPE вызывает `KmyParseError`.

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose run --rm dev pytest backend/tests/test_kmy_xml.py -v`
Ожидается: FAIL.

- [ ] **Шаг 3: Реализовать парсер**

Использовать `xml.etree.ElementTree.fromstring`; отклонять байты, содержащие `<!DOCTYPE`/`<!ENTITY`. Искать дочерние элементы осторожно (отсутствующая необязательная секция → пустая + предупреждение; отсутствие `TRANSACTIONS`/`ACCOUNTS` → `KmyParseError`). Читать `FILEINFO/VERSION@id`, `KEYVALUEPAIRS/PAIR@key="kmm-baseCurrency"`. Разбирать `PRICES/PRICEPAIR/PRICE`, `TRANSACTIONS/TRANSACTION/SPLITS/SPLIT`, все атрибуты со значениями по умолчанию `""`, рациональные — `0/1`, цена — `1/1`. Сохранять порядок сплитов и дублирующие/отрицательные записи. Определять `data_min/data_max` по `postdate` транзакций и датам цен (приоритет у дат транзакций; учитываются обе). Неизвестные теги верхнего уровня игнорировать. Входные данные не изменять.

- [ ] **Шаг 4: Запустить тест и убедиться, что он проходит**

Запустить: `docker compose run --rm dev pytest backend/tests/test_kmy_xml.py -v`
Ожидается: PASS.

- [ ] **Шаг 5: Закоммитить**

```bash
git add backend/app/kmy_xml.py backend/app/models.py backend/tests/fixtures/sample.kmy backend/tests/test_kmy_xml.py
git commit -m "feat: parse KMyMoney XML with exact rationals"
```

## Задача 4: Локальная граница расшифровки PGP без копий на диск

**Файлы:**
- Создать: `backend/app/gpg_decrypt.py`, `backend/tests/test_gpg_decrypt.py`
- Изменить: `backend/app/models.py`

**Интерфейсы:**
- Использует: ничего.
- Предоставляет: `SourceFormat = Literal["xml", "pgp"]`; `detect_source(data: bytes) -> SourceFormat`; `decode_kmy(data: bytes, timeout_s: float = 180.0) -> tuple[bytes, SourceFormat]`; `KmyDecryptError(Exception)`.

- [ ] **Шаг 1: Написать падающий тест**

```python
import subprocess
import pytest
from backend.app.gpg_decrypt import decode_kmy, KmyDecryptError

def test_xml_passes_through_and_pgp_uses_stdin_stdout(monkeypatch):
    xml_data = b"\xef\xbb\xbf<?xml version='1.0'?><KMYMONEY/>"
    assert decode_kmy(xml_data) == (xml_data, "xml")
    calls = {}
    def fake_run(cmd, **kw):
        calls["cmd"], calls["kw"] = cmd, kw
        return subprocess.CompletedProcess(cmd, 0, stdout=b"<KMYMONEY/>", stderr=b"")
    monkeypatch.setattr(subprocess, "run", fake_run)
    out, fmt = decode_kmy(b"\xc1\xc0\x01secret")
    assert (out, fmt) == (b"<KMYMONEY/>", "pgp")
    assert calls["kw"]["input"] == b"\xc1\xc0\x01secret"
    assert calls["kw"].get("shell", False) is False
    assert calls["kw"]["stdout"] == subprocess.PIPE and calls["kw"]["stderr"] == subprocess.PIPE

def test_decrypt_error_is_generic_and_never_includes_stderr(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 2, b"", b"secret-payload"))
    with pytest.raises(KmyDecryptError) as e:
        decode_kmy(b"\xc1\xc0\x01")
    assert "secret-payload" not in str(e.value)
```

Дополнительно подменить `Path.write_bytes`, `Path.write_text`, `tempfile.NamedTemporaryFile` на функции, вызывающие исключение, и убедиться, что PGP-путь к ним не обращается. Отклонять похожие на XML, но не KMyMoney данные, а также пустые/слишком большие (>128 МиБ) данные с `KmyDecryptError`.

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose run --rm dev pytest backend/tests/test_gpg_decrypt.py -v`
Ожидается: FAIL (модуль отсутствует).

- [ ] **Шаг 3: Реализовать `detect_source` и `decode_kmy`**

`detect_source` убирает UTF-8 BOM/пробелы и считает XML данные, начинающиеся с `<?xml` или `<KMYMONEY` и содержащие `<KMYMONEY`; иначе возвращает `"pgp"`. `decode_kmy` возвращает XML-байты без изменений или запускает `subprocess.run(["gpg", "--quiet", "--decrypt"], input=data, stdout=PIPE, stderr=PIPE, timeout=timeout_s, shell=False, env=_gpg_env())`, сохраняя `DISPLAY`, `WAYLAND_DISPLAY`, `XDG_RUNTIME_DIR`, `DBUS_SESSION_BUS_ADDRESS`, `GPG_TTY`, `GPG_AGENT_INFO`, `PATH`, `HOME` из окружения. Ненулевой код/таймаут вызывает `KmyDecryptError` с фиксированным русским сообщением: подтвердить pinentry внутри контейнера или загрузить уже расшифрованный `.kmy`; stdout/stderr/данные никогда не включать. Перед возвратом проверить, что расшифрованный результат является XML.

- [ ] **Шаг 4: Запустить тест и убедиться, что он проходит**

Запустить: `docker compose run --rm dev pytest backend/tests/test_gpg_decrypt.py -v`
Ожидается: PASS.

- [ ] **Шаг 5: Закоммитить**

```bash
git add backend/app/gpg_decrypt.py backend/app/models.py backend/tests/test_gpg_decrypt.py
git commit -m "feat: add memory-only local PGP decoding"
```

## Задача 5: Сессионное хранилище SQLite в памяти и отчёт импорта

**Файлы:**
- Создать: `backend/app/session_store.py`, `backend/app/importer.py`, `backend/tests/test_session_store.py`, `backend/tests/test_importer.py`
- Изменить: `backend/app/models.py`

**Интерфейсы:**
- Использует: `RawFile` и сырые dataclasses из задачи 3; `decode_kmy` из задачи 4.
- Предоставляет: `SessionStore(db_path: str = ":memory:")` с `load(raw: RawFile) -> None`, `clear() -> None`, `is_loaded: bool`, `accounts() -> list[RawAccount]`, `securities()`, `currencies()`, `price_pairs() -> list[RawPricePair]`, `transactions() -> list[RawTransaction]`, `counts() -> dict[str, int]`; `ImportService(store: SessionStore).import_bytes(data: bytes) -> ImportReport`; модель `ImportReport` с `source_format`, `file_version`, `base_currency`, `data_min`, `data_max`, `counts`, `action_counts`, `warnings`.

- [ ] **Шаг 1: Написать падающий тест**

```python
def test_import_roundtrips_exact_rationals_and_builds_report(sample_kmy_bytes):
    store = SessionStore()
    report = ImportService(store).import_bytes(sample_kmy_bytes)
    assert store.is_loaded
    assert report.counts["transactions"] == 2
    tx = next(t for t in store.transactions() if t.id == "T_DIV")
    assert tx.splits[1].value == Fraction(-935, 1)
    assert report.action_counts == {"Buy": 1, "Dividend": 1}
    assert report.data_min <= report.data_max

def test_reimport_replaces_session_and_unknown_action_warns(sample_kmy_bytes):
    store = SessionStore(); svc = ImportService(store)
    svc.import_bytes(sample_kmy_bytes)
    unknown = sample_kmy_bytes.replace(b'action="Buy"', b'action="MysteryAction"')
    report = svc.import_bytes(unknown)
    assert store.counts()["transactions"] == 2
    assert any("MysteryAction" in w for w in report.warnings)
    store.clear()
    assert not store.is_loaded
```

Дополнительно проверить: повторный успешный импорт не накапливает строки, а `clear()` очищает все таблицы. Тест хранилища проверяет `PRAGMA database_list` и убеждается, что имя `:memory:`/файл пустой (расшифрованная БД не создана на диске).

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose run --rm dev pytest backend/tests/test_session_store.py backend/tests/test_importer.py -v`
Ожидается: FAIL.

- [ ] **Шаг 3: Реализовать схему, хранилище и импортёр**

Таблицы: `accounts`, `securities`, `currencies`, `price_pairs`, `prices`, `transactions`, `splits`; рациональные колонки хранятся как `(num INTEGER, den INTEGER)`, даты — ISO-текстом, в `splits` есть `tx_id`, `ordinal` и все исходные атрибуты сплита. `load()` очищает и вставляет данные в одной транзакции. `SessionStore` рассчитан на один процесс и одну активную сессию; предоставить `lock: threading.RLock` для API/задачи 11. `ImportService.import_bytes` вызывает `decode_kmy`, `parse_kmy_xml`, `store.load`, считает записи и поддерживаемые действия (`""`, `Buy`, `Sell`, `Dividend`, `IntIncome`, `Split`, `Add`), добавляет по одному предупреждению на неподдерживаемое действие вида `"UnknownAction: <action> (N)"`, а также предупреждает при `file_version != "5.2.2"` или отсутствии базовой валюты. Ошибка импорта оставляет предыдущую сессию нетронутой: сначала декодировать/разобрать, затем загрузить; исключение пробрасывать без очистки хранилища.

- [ ] **Шаг 4: Запустить тест и убедиться, что он проходит**

Запустить: `docker compose run --rm dev pytest backend/tests/test_session_store.py backend/tests/test_importer.py -v`
Ожидается: PASS.

- [ ] **Шаг 5: Закоммитить**

```bash
git add backend/app/session_store.py backend/app/importer.py backend/app/models.py backend/tests/test_session_store.py backend/tests/test_importer.py
git commit -m "feat: normalize imports into in-memory SQLite with report"
```

## Задача 6: Роли счетов, автоподсказки и выбор охвата

**Файлы:**
- Создать: `backend/app/roles.py`, `backend/tests/test_roles.py`
- Изменить: `backend/app/models.py` (если сюда относятся `ScopeMode`/`RoleResolution`), `backend/app/config_store.py` — только если нужны помощники загрузки

**Интерфейсы:**
- Использует: `RawFile`, `RawAccount`, `AppConfig`, `AccountRole` (задачи 2, 5).
- Предоставляет: `ScopeMode = Literal["portfolio","deposits","combined"]`; `default_role_hints(raw: RawFile) -> dict[str, AccountRole]`; `resolve_roles(raw: RawFile, config: AppConfig) -> RoleResolution`, где `RoleResolution` содержит `roles: dict[str, AccountRole]`, `warnings: list[str]`; `scope_accounts(roles, mode: ScopeMode) -> frozenset[str]`.

- [ ] **Шаг 1: Написать падающий тест**

```python
def test_hints_cover_real_kmy_shapes_and_config_overrides(sample_raw):
    hints = default_role_hints(sample_raw)
    assert hints["A_INV"] == AccountRole.PORTFOLIO          # тип 7
    assert hints["A_SEC"] == AccountRole.PORTFOLIO          # тип 15
    assert hints["A_BROKER_CASH"] == AccountRole.PORTFOLIO  # тип 1/9, «Брокерский счёт»/«ИИС»
    assert hints["A_SAVINGS"] == AccountRole.DEPOSIT        # тип 2, кандидат
    assert hints["A_CARD"] == AccountRole.OTHER             # тип 1, без признака брокера
    cfg = AppConfig(roles={"A_SAVINGS": "other", "A_UNKNOWN": "deposit"})
    res = resolve_roles(sample_raw, cfg)
    assert res.roles["A_SAVINGS"] == AccountRole.OTHER
    assert any("A_UNKNOWN" in w for w in res.warnings)
    assert scope_accounts(res.roles, "portfolio") == frozenset({"A_INV", "A_SEC", "A_BROKER_CASH"})
    assert scope_accounts(res.roles, "deposits") == frozenset()
    assert scope_accounts(res.roles, "combined") == frozenset({"A_INV", "A_SEC", "A_BROKER_CASH"})
```

Дополнительно проверить: найденный вклад попадает в `deposits`, `combined` — точное объединение, недопустимое/неизвестное значение роли игнорируется с предупреждением, а security-счёт типа 15, явно отмеченный как `OTHER`, исключается из портфеля.

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose run --rm dev pytest backend/tests/test_roles.py -v`
Ожидается: FAIL.

- [ ] **Шаг 3: Реализовать автоподсказки ролей и их разрешение**

`default_role_hints`: типы `"7"` (инвестиционный) и `"15"` (security-субсчёт) → `PORTFOLIO`; тип `"2"` (сберегательный) → `DEPOSIT`; типы `"1"`/`"9"` → `PORTFOLIO`, если имя счёта или любого его предка в нижнем регистре содержит `брокер`, `иис`, `трейдинг`, `broker` или `iis`, иначе `OTHER`; все остальные типы → `OTHER`. Значения конфигурации разрешать из строк; неизвестные ID счетов дают предупреждение и игнорируются; неизвестные строки ролей игнорируются с предупреждением; явная роль из конфигурации перекрывает подсказку. `scope_accounts` возвращает `{id for role == PORTFOLIO}`, `{id for role == DEPOSIT}` или их объединение. Счета-категории типов 12/13 не включать ни в один охват.

- [ ] **Шаг 4: Запустить тест и убедиться, что он проходит**

Запустить: `docker compose run --rm dev pytest backend/tests/test_roles.py -v`
Ожидается: PASS.

- [ ] **Шаг 5: Закоммитить**

```bash
git add backend/app/roles.py backend/app/models.py backend/tests/test_roles.py
git commit -m "feat: map KMyMoney accounts to portfolio/deposit/other scopes"
```

## Задача 7: Книга цен на дату (as-of) и конвертация валют

**Файлы:**
- Создать: `backend/app/price_book.py`, `backend/tests/test_price_book.py`
- Изменить: `backend/app/models.py`

**Интерфейсы:**
- Использует: `RawFile`, `RawSecurity`, `RawPricePair` из задач 3/5; `parse_fraction`, `date`.
- Предоставляет: `Quote(kind: Literal["price","fx"], key: str, value: Fraction, date: date, source: str)`; `PriceBook.from_raw(raw: RawFile, as_of: date | None = None)`; `PriceBook.security_quote(security: RawSecurity, on: date) -> Quote | None`; `PriceBook.fx_quote(currency: str, on: date) -> Quote | None`; `PriceBook.stale(quote: Quote) -> bool`; `PriceBook.as_of: date`. Для базовой валюты `fx_quote` возвращает `Quote("fx", base, 1, on, "identity")`.

- [ ] **Шаг 1: Написать падающий тест**

```python
def test_as_of_never_uses_future_quote(raw_with_prices):
    book = PriceBook.from_raw(raw_with_prices, as_of=date(2026, 12, 23))
    q = book.security_quote(sec, date(2026, 2, 1))
    assert q.value == Fraction(100) and q.date == date(2026, 1, 1)
    assert book.security_quote(sec, date(2025, 12, 31)) is None  # будущей цены нет
    assert book.stale(q) is True

def test_fx_inverse_and_security_value_split_are_exact(raw_with_prices):
    book = PriceBook.from_raw(raw_with_prices)
    usd = book.fx_quote("USD", date(2026, 2, 1))
    assert usd.value == Fraction(1) / Fraction(121, 10000)  # обратный курс RUB->USD
    q = book.security_quote(foreign_sec, date(2026, 2, 1))
    assert q.value == Fraction(2)  # цена в валюте торговли USD
    assert usd.value == Fraction(10000, 121)
```

Дополнительно проверить: при нескольких ценах на одну дату берётся последняя запись, дубли дат детерминированы (последняя запись в XML), `stale` — false когда дата цены равна `as_of`, отсутствующий курс даёт `None`, прямой курс `ccy->base` предпочтительнее обратного.

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose run --rm dev pytest backend/tests/test_price_book.py -v`
Ожидается: FAIL.

- [ ] **Шаг 3: Реализовать as-of индекс рядов цен**

Построить отсортированные массивы по ключу пары из `prices`. `security_quote`: использовать пару `(security.id, security.trading_currency)`, если она есть; иначе пару `(security.id, base_currency)`, делённую на `fx_quote(security.trading_currency, quote_date)`, если на дату котировки есть курс; иначе `None`. Пары `from_id -> to_id` применяются напрямую; для FX `currency -> base` допустим обратный курс `base -> currency` через точную обратную величину. Бинарным поиском брать последнюю запись с `date <= on` (без заглядывания в будущее). Возвращать котировку с исходной датой и источником. `stale` означает `quote.date < self.as_of` для цены/FX, кроме identity. `as_of` по умолчанию — максимальная дата среди `postdate` транзакций и дат цен.

- [ ] **Шаг 4: Запустить тест и убедиться, что он проходит**

Запустить: `docker compose run --rm dev pytest backend/tests/test_price_book.py -v`
Ожидается: PASS.

- [ ] **Шаг 5: Закоммитить**

```bash
git add backend/app/price_book.py backend/app/models.py backend/tests/test_price_book.py
git commit -m "feat: add as-of quote book with exact fx conversion"
```

## Задача 8: Классификация операций и FIFO-реестр с внешними потоками

**Файлы:**
- Создать: `backend/app/classifier.py`, `backend/app/ledger.py`, `backend/tests/test_ledger.py`
- Изменить: `backend/app/models.py`, `backend/app/session_store.py` (добавить `raw_file() -> RawFile`, восстанавливающий таблицы), `backend/tests/test_session_store.py` (проверить round-trip `raw_file()`)

**Интерфейсы:**
- Использует: `RawFile`/сырые dataclasses, `AccountRole`, `scope_accounts`, `PriceBook`, `SessionStore`.
- Предоставляет:
  - `TxKind` enum: `BUY`, `SELL`, `DIVIDEND`, `COUPON`, `DEPOSIT_INTEREST`, `TRANSFER`, `CORPORATE_SPLIT`, `CORPORATE_ADD`, `OTHER_INCOME`, `FEE`, `TAX`, `UNKNOWN`.
  - `classify_transaction(tx: RawTransaction, accounts: dict[str, RawAccount], roles: dict[str, AccountRole]) -> TxClassification` (`tx_id`, `kind`, `security_id`, `warnings`).
  - `classify_category(account: RawAccount) -> Literal["asset","income","tax","fee","expense"]`.
  - `calculate_ledger(raw: RawFile, roles: dict[str, AccountRole], price_book: PriceBook, scope: ScopeMode, start_exclusive: date | None, end: date) -> LedgerResult`.
  - `LedgerResult(start: date | None, end: date, v_start: Fraction | None, v_end: Fraction | None, contributions: Fraction, withdrawals: Fraction, external_flows: list[FlowRow], components: dict[str, Fraction], component_rows: dict[str, list[ComponentRow]], warnings: list[str])`; ключи `components` строго `dividends`, `deposit_interest`, `realized_pnl`, `unrealized_pnl`, `fx_effect`, `other_income`, `fees`, `taxes`. `ComponentRow(date, tx_id, account_id, entity_type, entity_id, operation_type, label, amount, tax, fee, shares, price)`. `amount` — знаковый gross для доходных компонентов или знаковый P&L/FX; `tax` и `fee` — положительные удержанные/списанные суммы (отрицательные только при сторно); `components["taxes"]` и `components["fees"]` хранятся как отрицательные знаковые значения. `FlowRow(date, tx_id, amount, kind)` с kind `"contribution"|"withdrawal"`.

- [ ] **Шаг 1: Написать падающий тест**

```python
def calc(fx, scope):
    return calculate_ledger(fx.raw, fx.roles, fx.price_book, scope, None, date(2026, 12, 23))

def test_dividend_tax_fee_and_negative_correction_reconcile(ledger_fixture):
    res = calc(ledger_fixture, "portfolio")
    assert res.components["dividends"] == Fraction(935) - Fraction(40)
    assert res.components["taxes"] == Fraction(-121) + Fraction(5)  # сторно восстанавливает 5
    assert res.components["fees"] == Fraction(-5)
    assert res.v_end + res.withdrawals - res.v_start - res.contributions == sum(res.components.values())

def test_internal_transfer_is_not_flow_but_cross_scope_transfer_is(ledger_fixture):
    p = calc(ledger_fixture, "portfolio")
    d = calc(ledger_fixture, "deposits")
    c = calc(ledger_fixture, "combined")
    # перевод 10000 портфель -> вклад в период без доходности
    assert p.withdrawals == 10000 and d.contributions == 10000
    assert c.contributions == 0 and c.withdrawals == 0
    assert p.v_end + p.withdrawals - p.v_start - p.contributions == 0
    assert d.v_end + d.withdrawals - d.v_start - d.contributions == 0
    assert c.v_end + c.withdrawals - c.v_start - c.contributions == 0
```

Добавить тесты: точная классификация категорий `Налог`, `Налоги`, `Комиссия`, `Биржа` (расход), `Проценты` (доход) и английских названий; `Split` сохраняет общую стоимость и корректирует количество/цену за бумагу; отрицательный `Add` — консолидация или списание; неоднозначный `Add` даёт предупреждение и не меняет стоимость; FIFO-продажа двух партий использует точные `qty*(P_T-P_b)*F_b` и `qty*P_T*(F_T-F_b)`; отсутствующая цена возвращает `v_end=None` с предупреждением и не использует будущую цену; FX иностранной наличности через FIFO-курс; внешние потоки считаются только против не-доходных/не-расходных счетов.

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose run --rm dev pytest backend/tests/test_ledger.py -v`
Ожидается: FAIL (модули отсутствуют).

- [ ] **Шаг 3: Реализовать классификатор и реестр**

Приоритет классификатора по действию сплита: `Sell`, `Buy`, `Dividend`, `IntIncome`, `Split`, `Add`; без действия используется контрагент-актив: актив охвата + счёт-вклад + доходная категория = `DEPOSIT_INTEREST`; актив→актив = `TRANSFER`; актив + категория = `OTHER_INCOME`/`FEE`/`TAX`; смешанные/неподдерживаемые действия = `UNKNOWN` + предупреждение. Security ID для Dividend/Coupon/Buy/Sell/Split/Add берётся из валюты security-счёта типа 15 (`account.currency` равна ID бумаги); security-сплит имеет нулевые shares для Dividend/Coupon.

Механика реестра:
- `classify_category` по типу счёта (`12` доход, `13` расход) и ключевым словам в нижнем регистре: налог `налог`/`tax`, комиссия `комисс`/`биржа`/`fee` (для типа 13), иначе доход/расход.
- Типы счетов-активов исключают `12`, `13`; принадлежность к охвату — через `scope_accounts`.
- Базовая стоимость транзакции: `value` сплита задан в `tx.commodity`; пересчитывать через `fx_quote(tx.commodity, tx.post_date)`; отсутствующий курс добавляет предупреждение и помечает затронутые итоги недоступными/остатком.
- Внешние потоки: если транзакция затрагивает не-доходный/не-расходный счёт вне охвата и имеет ненулевую чистую стоимость в активах охвата, добавить её в `contributions` (положительную) или `withdrawals` (отрицательную по модулю) с `FlowRow`; без счёта-контрагента вне категорий внешнего потока нет (доход — это результат, комиссия/налог — удержание).
- FIFO-партии бумаг по `(account_id, security_id)`: `(qty, price_ccy, fx_buy, date, tx_id)`. Покупка: `cost_base = split.value*fx(tx.commodity)`, `F_b = fx(security.trading_currency)`, `P_b = cost_base/(qty*F_b)`. Продажа: снимать FIFO-партии; `proceeds_base = -split.value*fx(tx.commodity)`, `F_s = fx(trading_currency)`, `P_s = proceeds_base/(qty_sold*F_s)`; делить реализованную прибыль на `realized_pnl += q*(P_s-P_b)*F_b` и `fx_effect += q*P_s*(F_s-F_b)`. Списание отрицательным `Add` в ноль использует `P_s=0, F_s=F_b` → полная стоимость уходит в отрицательный `realized_pnl`. `Split` и консолидация `Add` сохраняют общую стоимость, перераспределяют количество/цену за бумагу, без P&L; отрицательный `Add` с нулевым остатком — списание; иначе, если memo содержит `split`/`консолидат`/`обратн`, считать консолидацией, иначе изменить количество и выдать предупреждение. Положительный `Add` использует value сплита как стоимость; при неоднозначности предупредить.
- FIFO-партии наличности/вкладов по `(account_id, currency)` из `shares` сплита; валютные партии хранят курс на дату зачисления; оттоки реализуют FX от курса партии до даты оттока, оставшиеся партии имеют нереализованный FX `qty*(F_end-F_lot)`. У базовой валюты FX нулевой.
- Доходные транзакции (`DIVIDEND`, `COUPON`, `DEPOSIT_INTEREST`, `OTHER_INCOME`): gross = `-sum(value * fx of type-12 splits)`, удержанный налог = сумма type-13 налоговых сплитов (обычно положительных), комиссии = сумма type-13 комиссионных сплитов (обычно положительных); прочий расход type-13 уменьшает `other_income`; отрицательные сторнирующие транзакции обрабатываются как есть с сохранением знаков. Хранить `components["taxes"] = -withheld_tax`, `components["fees"] = -fees`, а в каждом `ComponentRow` — положительные удержания/списания (отрицательные при сторно). Учитываются только транзакции, затрагивающие актив охвата. Привязывать `entity_id` дивиденда/купона к бумаге, процентов — к счёту вклада, комиссий/налогов — к бумаге или счёту актива.
- Нереализованные компоненты = накопленный ценовой/FX-прирост партий на `end` минус на `start_exclusive`; реализованные — из выбытий в `(start_exclusive, end]`. Стартовый снимок нулевой, если `start_exclusive is None`. `v_start/v_end` — снимки на конец дня на эти даты по `price_book` as-of; включать бумаги, наличность и вклады охвата. Для неоценённых позиций общий итог `None` и точное предупреждение с именем счёта/бумаги/даты. `component_rows` заполняются для drill-down (включая строки партий с исходным `tx_id` для realized/unrealized/FX).
- `raw_file()` восстанавливает тот же `RawFile` из SQLite с точными рациональными числами и порядком сплитов.

- [ ] **Шаг 4: Запустить тест и убедиться, что он проходит**

Запустить: `docker compose run --rm dev pytest backend/tests/test_ledger.py backend/tests/test_session_store.py -v`
Ожидается: PASS.

- [ ] **Шаг 5: Закоммитить**

```bash
git add backend/app/classifier.py backend/app/ledger.py backend/app/session_store.py backend/app/models.py backend/tests/test_ledger.py backend/tests/test_session_store.py
git commit -m "feat: add classified FIFO ledger, valuation snapshots, and external flows"
```

## Задача 9: Движок результата, XIRR, остаток разложения и drill-down

**Файлы:**
- Создать: `backend/app/result_engine.py`, `backend/tests/test_result_engine.py`
- Изменить: `backend/app/models.py` (типы DTO результата)

**Интерфейсы:**
- Использует: `LedgerResult`, `calculate_ledger`, `PriceBook`, `RawFile`, роли/охват.
- Предоставляет:
  - `PeriodWindow(start_exclusive: date | None, end: date, start_label: date | None, end_requested: date | None)`.
  - `resolve_period(data_min: date, data_max: date, preset: Literal["all","current_year","custom"], start: date | None = None, end: date | None = None) -> PeriodWindow`.
  - `xirr(flows: list[tuple[date, Fraction]]) -> float | None`.
  - `ResultEngine(raw: RawFile, roles: dict[str, AccountRole], price_book: PriceBook)` с `compute(scope, window) -> ResultSummary`, `yearly(scope, window) -> list[PeriodRow]`, `drilldown(scope, window, component, entity_id=None) -> list[ComponentRow]`.
  - `ResultSummary(scope, window, v_start, v_end, contributions, withdrawals, absolute_result, xirr, components: dict[str, Fraction], positions: list[PositionRow], warnings: list[str])`; ключи components включают восемь ключей реестра плюс `unexplained`. `PositionRow(entity_id, entity_type, name, v_start, v_end, dividends, deposit_interest, realized_pnl, unrealized_pnl, fx_effect, fees, taxes, other, result, share_of_result)`. `PeriodRow(period_start, period_end, v_start, v_end, contributions, withdrawals, result, xirr)`.

- [ ] **Шаг 1: Написать падающий тест**

```python
def test_absolute_result_decomposition_and_drilldown_reconcile(ledger_fixture):
    eng = ledger_fixture.engine
    win = resolve_period(ledger_fixture.raw.data_min, ledger_fixture.raw.data_max, "all")
    res = eng.compute("portfolio", win)
    expected = res.v_end + res.withdrawals - res.v_start - res.contributions
    assert res.absolute_result == expected
    assert sum(res.components.values()) == expected
    assert res.components["unexplained"] == 0
    for name, amount in res.components.items():
        assert sum(r.amount for r in eng.drilldown("portfolio", win, name)) == amount
    assert sum(p.result for p in res.positions) == expected

def test_combined_result_equals_portfolio_plus_deposits(transfer_fixture):
    fx = transfer_fixture
    eng = ResultEngine(fx.raw, fx.roles, fx.price_book)
    win = resolve_period(fx.raw.data_min, fx.raw.data_max, "all")
    p = eng.compute("portfolio", win).absolute_result
    d = eng.compute("deposits", win).absolute_result
    c = eng.compute("combined", win).absolute_result
    assert c == p + d

def test_xirr_exact_known_and_undefined():
    assert round(xirr([(date(2024,1,1), -100), (date(2025,1,1), 110)]), 4) == 0.1
    assert xirr([(date(2024,1,1), -100)]) is None
    assert xirr([(date(2024,1,1), 100), (date(2025,1,1), 90)]) is None
```

Добавить тесты: пресеты периода (`all` начинается до первых данных; `current_year` использует границу `last_data_year-12-31`; произвольный `from..to` использует эксклюзивную границу `from-1day`; `to > data_max` обрезается с предупреждением), отсутствующая оценка даёт `absolute_result=None`/`xirr=None` с предупреждением вместо исключения, предупреждение об устаревшей цене, нулевые пополнения/выводы безопасны, отрицательная доля результата обрабатывается, годовые строки для all-time охватывают ожидаемые годы, а all-time включает историю старше 12 месяцев.

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose run --rm dev pytest backend/tests/test_result_engine.py -v`
Ожидается: FAIL.

- [ ] **Шаг 3: Реализовать движок**

`resolve_period`: `all` → `start_exclusive=None`, `end=data_max`; `current_year` → `start_exclusive=date(data_max.year-1,12,31)`, `end=data_max`; `custom` проверяет обе даты и `start <= end`, `start_exclusive = start - timedelta(days=1)`, `end = min(end, data_max)` и запоминает `end_requested` при обрезке. `compute` вызывает `calculate_ledger`, вычисляет `absolute_result = v_end + withdrawals - v_start - contributions` только при наличии обеих оценок, иначе `None` с предупреждениями; собирает знаковые компоненты (`fees`/`taxes` уже отрицательные), считает `unexplained = absolute_result - sum(eight components)` (или `None`, если оценка недоступна), добавляет понятное предупреждение при ненулевом остатке и обеспечивает равенство суммы компонентов `absolute_result`. `xirr` строит датированные потоки `(-v_start на start_exclusive, если есть)`, `(-contribution)`, `(+withdrawal)`, `(+v_end на end)`, возвращает `None` без смены знака и конечного корня; решает `sum(cf/(1+r)**(days/365)) = 0` бисекцией по `r in (-0.999999, 1e6)` (допуск теста 1e-8). `positions` относит строки компонентов к сущностям и добавляет остаточную строку `other`, чтобы сумма результатов позиций равнялась `R`; доля = `result / R` или `None` при `R == 0`. `yearly` считает каждый календарный год, обрезанный окном, с той же семантикой периода и возвращает по строке на год (включая пустые годы диапазона) с результатом/XIRR. `drilldown` фильтрует строки компонентов реестра по сущности; для `unexplained` возвращает одну синтетическую строку с `tx_id=None` и точной суммой остатка.

- [ ] **Шаг 4: Запустить тест и убедиться, что он проходит**

Запустить: `docker compose run --rm dev pytest backend/tests/test_result_engine.py -v`
Ожидается: PASS.

- [ ] **Шаг 5: Закоммитить**

```bash
git add backend/app/result_engine.py backend/app/models.py backend/tests/test_result_engine.py
git commit -m "feat: add result decomposition, XIRR, periods, and drilldowns"
```

## Задача 10: Факт пассивного дохода, yield on cost, прогноз и календарь

**Файлы:**
- Создать: `backend/app/passive_income.py`, `backend/tests/test_passive_income.py`
- Изменить: `backend/app/ledger.py` (добавить помощники `open_cost_basis(...) -> dict[str, Fraction]` и `deposit_principal(...) -> dict[str, Fraction]`), `backend/app/models.py`

**Интерфейсы:**
- Использует: `RawFile`, параметры вклада из `AppConfig` (`rate_annual` в процентах годовых), `AccountRole`/охват, `PriceBook`, `calculate_ledger`, `ComponentRow`, `open_cost_basis`, `deposit_principal`.
- Предоставляет:
  - `trailing_12_months(as_of: date) -> tuple[date, date]` включительно `(as_of - 1 год + 1 день, as_of)` с корректировкой дня месяца; `next_12_months(as_of: date) -> tuple[date, date]` `(as_of + 1 день, as_of + 1 год)`.
  - `PassiveIncomeEngine(raw: RawFile, roles: dict[str, AccountRole], config: AppConfig, price_book: PriceBook)` с `report(scope: ScopeMode, as_of: date | None = None) -> PassiveIncomeReport` и `drilldown(scope, start_inclusive, end_inclusive, kind: Literal["dividend","coupon","deposit_interest"] | None = None, entity_id: str | None = None) -> list[ComponentRow]` (kind `None` возвращает все три вида).
  - `PassiveIncomeReport(as_of, fact_window_start, forecast_window_end, facts: PassiveFacts, forecast: PassiveForecast, items: list[PassiveItemRow], warnings: list[str])`; `PassiveFacts(trailing_gross, trailing_net, trailing_tax, trailing_fees, dividends_gross, coupons_gross, deposit_interest_gross, monthly_average_gross, monthly: list[MonthlyPassiveRow])`; `PassiveForecast(gross_total, monthly: list[MonthlyPassiveRow], calendar: list[CalendarEvent])`; `MonthlyPassiveRow(month: str, gross: Fraction, net: Fraction | None, tax: Fraction, status: Literal["fact","estimate"])` (у строк-оценок `net=None, tax=0`); `PassiveItemRow(entity_type: Literal["security","deposit"], entity_id, name, kind: Literal["dividend","coupon","deposit_interest","none"], payments_per_year: int | None, last_payment_date: date | None, last_payment_gross: Fraction | None, trailing_gross: Fraction, trailing_net: Fraction, trailing_tax: Fraction, yield_on_cost: Fraction | None, next_expected_date: date | None, next_expected_gross: Fraction | None, forecast_12m_gross: Fraction, status: Literal["ok","estimate_by_history","no_history","matured","no_params"])`; `CalendarEvent(date, kind: Literal["dividend","coupon","deposit_interest","deposit_end"], entity_type, entity_id, name, amount: Fraction, status: Literal["estimate"], source: Literal["history","params"])`.

- [ ] **Шаг 1: Написать падающий тест**

```python
def test_trailing_window_anchors_to_file_date_and_gross_is_primary(passive_fixture):
    as_of = date(2026, 12, 23)
    assert trailing_12_months(as_of) == (date(2025, 12, 24), as_of)
    assert next_12_months(as_of) == (date(2026, 12, 24), date(2027, 12, 23))
    rep = engine.report("portfolio", as_of=as_of)
    assert rep.facts.trailing_gross == sum(m.gross for m in rep.facts.monthly)
    assert rep.facts.trailing_net == rep.facts.trailing_gross - rep.facts.trailing_tax - rep.facts.trailing_fees
    assert rep.facts.trailing_gross == rep.facts.dividends_gross + rep.facts.coupons_gross + rep.facts.deposit_interest_gross
    assert rep.facts.monthly_average_gross == rep.facts.trailing_gross / 12
    assert all(row.status == "fact" for row in rep.facts.monthly)
    assert all(row.status == "estimate" for row in rep.forecast.monthly)
```

Дополнительные тесты: прогноз по всей истории, даже если в последние 12 месяцев выплат не было (статус `estimate_by_history`, событие появляется); нет истории → нет прогноза/события и статус `no_history`; стоимость покупки 2020 года даёт yield on cost по цене 2020 года, а не по цене 2026; отрицательная корректировка дивиденда уменьшает факт; месячные корзины прогноза покрывают 12-месячное окно, а суммы gross совпадают; у прогноза `net` = null и налог 0 (налоги не моделируются); простой и капитализированный прогноз вклада (капитализация строго больше, точные значения по `balance*rate/100*days/365`, баланс из KMyMoney, параметры влияют только на прогноз); дата окончания вклада и следующие даты выплат; нет параметров → `no_params`; охват фильтрует портфель/вклады/общее; факт не включает прогноз, а сумма `drilldown` равна компоненту факта; `as_of` по умолчанию — максимальная дата данных в файле, а не сегодняшняя.

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose run --rm dev pytest backend/tests/test_passive_income.py -v`
Ожидается: FAIL.

- [ ] **Шаг 3: Реализовать движок пассивного дохода**

Факт: один раз вызвать `calculate_ledger(raw, roles, price_book, scope, None, as_of)`; взять `component_rows["dividends"]` и `["deposit_interest"]` (amount = gross; налог/комиссия в строке хранятся как положительные удержания, при сторно могут быть отрицательными; net = gross - tax - fee). Разделять строки бумаг по `operation_type`: `Dividend` идёт в `dividends_gross`, `IntIncome` — в `coupons_gross`; строки вкладов — в `deposit_interest_gross`. `drilldown(kind=None)` фильтрует строки по виду (или возвращает все три при None). Фильтровать строки по `fact_window_start <= date <= as_of`; агрегировать по месячным корзинам `YYYY-MM` для календарных месяцев, пересекающих скользящее окно (включая нулевые корзины), и по сущностям. `monthly_average_gross = trailing_gross / 12`; суммы — точные `Fraction`. `open_cost_basis` возвращает текущую базовую стоимость открытых FIFO-партий по `(security_id)` в охвате; `yield_on_cost` для бумаги = скользящий gross по бумаге / её открытая стоимость (None при нулевой стоимости); для вклада = скользящие gross-проценты по счёту / `deposit_principal` (чистые внешние пополнения счёта с начала минус выводы; None при основном долге ≤ 0). Никогда не использовать текущую рыночную цену для yield on cost.

Горизонт прогноза = `next_12_months(as_of)`. Бумаги/купоны:
- собрать все положительные gross-события дивидендов/купонов по бумаге из всей истории; определить `recent` = события за последние 36 месяцев, `basis` = `recent`, если он непуст, иначе все положительные события; `expected_months = sorted({event.month for event in basis})`, `payments_per_year = len(expected_months)`, `last_payment = последнее положительное событие за всю историю`; если положительной истории нет → `status="no_history"`, событий нет.
- Для каждого ожидаемого месяца, пересекающего горизонт прогноза, дата события = день последней выплаты с корректировкой под месяц; сумма = gross последней выплаты; добавить `CalendarEvent(kind="dividend"|"coupon", source="history", status="estimate")`. Статус элемента `estimate_by_history`, если в последние 12 месяцев положительных выплат не было (прогноз всё равно строится по более ранней истории), иначе `ok`.
- `forecast.monthly` содержит корзины от месяца начала прогноза до месяца окончания с оценочным gross; `forecast.gross_total = sum`; факт остаётся отдельным.

Прогноз вкладов:
- Нужны `AppConfig.deposits[account_id]`; при отсутствии пропустить со статусом `no_params`; если `end_date <= as_of`, пометить `matured` без будущих событий/прогноза.
- Определить даты выплат от `start_date` по частоте (`monthly` +1 мес., `quarterly` +3 мес., `semiannual` +6 мес., `end` только в `end_date`, дни обрезаются по месяцу) до `end_date`; найти даты в `(as_of, min(end_date, forecast_window_end)]`. Баланс = текущий баланс счёта KMyMoney в базовой валюте; начисление за интервал = `balance * (rate_annual/100) * Fraction(days, 365)`. Без капитализации: баланс не меняется, сумма события = начисление за интервал. С капитализацией: сумма события = начисление и `balance += accrual` на каждом событии. Событие `deposit_end` в `end_date`, если дата в окне прогноза, с ожидаемым остатком (возврат тела вклада — событие календаря, не добавляется в gross пассивного дохода). `forecast.gross_total` для вклада = сумма процентных событий. Вычислить `next_expected_date/gross`, `forecast_12m_gross`, статус `"ok"` (прогноз — оценка).
- Общий прогноз собирает месячные ряды/календарь портфеля и вкладов по выбранному охвату. Агрегировать элементы по ID бумаги или счёту вклада. Не изменять конфигурацию и исходные данные.

- [ ] **Шаг 4: Запустить тест и убедиться, что он проходит**

Запустить: `docker compose run --rm dev pytest backend/tests/test_passive_income.py -v`
Ожидается: PASS.

- [ ] **Шаг 5: Закоммитить**

```bash
git add backend/app/passive_income.py backend/app/ledger.py backend/app/models.py backend/tests/test_passive_income.py
git commit -m "feat: add passive income facts, history forecast, yield on cost, and deposit calendar"
```

## Задача 11: Локальное FastAPI-приложение, схемы, состояние и эндпоинты

**Файлы:**
- Создать: `backend/app/schemas.py`, `backend/app/api.py`, `backend/app/main.py`, `backend/tests/test_api.py`
- Изменить: `backend/app/models.py` (поля dataclass для API только при необходимости), `pyproject.toml` (точка входа)

**Интерфейсы:**
- Использует: `ImportService`, `SessionStore`, `ConfigStore`, `RawFile`, роли, `PriceBook`, `ResultEngine`, `PassiveIncomeEngine`.
- Предоставляет: `AppState(config_path: Path | None = None)` с одной активной сессией в памяти и `threading.RLock`, методами `import_bytes`, `accounts_view`, `set_roles`, `deposits_view`, `save_deposit`, `delete_deposit`, `result`, `result_drilldown`, `passive_income`, `passive_drilldown`, `clear_session`, `reset_config`; `create_app(state: AppState | None = None) -> FastAPI`; `run() -> None` с привязкой к `KMY_HOST` (по умолчанию `127.0.0.1`) и `KMY_PORT` (по умолчанию `8000`); JSON-схемы в `schemas.py`. Денежные значения сериализуются десятичными строками с 2 знаками после запятой (точная арифметика остаётся `Fraction` внутри; округление только на границе API); проценты/ставки — строками; XIRR — float или null.

- [ ] **Шаг 1: Написать падающий тест**

```python
def test_api_import_roles_deposits_reports_and_privacy(tmp_path, sample_kmy_bytes, monkeypatch):
    app = create_app(AppState(config_path=tmp_path / "config.json"))
    client = TestClient(app)
    assert client.get("/api/status").json()["loaded"] is False
    assert client.get("/api/result?scope=portfolio&preset=all").status_code == 409
    r = client.post("/api/import", files={"file": ("sample.kmy", sample_kmy_bytes, "application/xml")})
    assert r.status_code == 200 and r.json()["counts"]["transactions"] > 0
    assert client.get("/api/status").json()["loaded"] is True
    assert client.get("/api/result?scope=portfolio&preset=all").headers["cache-control"] == "no-store"
    assert client.put("/api/accounts/roles", json={"roles": {"A_SAVINGS": "deposit"}}).status_code == 200
    assert stat.S_IMODE((tmp_path / "config.json").stat().st_mode) == 0o600
    dep = {"rate_annual": "12", "start_date": "2025-01-01", "end_date": "2027-01-01",
           "frequency": "monthly", "capitalization": False, "note": ""}
    assert client.put("/api/deposits/A_SAVINGS", json=dep).status_code == 200
    cfg = json.loads((tmp_path / "config.json").read_text())
    assert set(cfg["deposits"]["A_SAVINGS"]) == {"rate_annual", "start_date", "end_date", "frequency", "capitalization", "note"}
    assert all(word not in json.dumps(cfg, ensure_ascii=False).lower() for word in ["balance", "amount", "transaction", "memo"])
    assert client.get("/api/passive-income?scope=deposits").status_code == 200
    assert client.post("/api/session/clear").status_code == 200
    assert client.get("/api/result?scope=portfolio&preset=all").status_code == 409
    assert (tmp_path / "config.json").exists()
```

Дополнительные API-тесты: ошибка GPG возвращает 400 с общим сообщением и не раскрывает stderr; некорректный multipart/пустой/слишком большой файл даёт 400/413; неизвестный scope/preset/дата дают 422; отсутствие дат для произвольного периода даёт 422; ответ результата содержит компоненты, включая `unexplained`, позиции и предупреждения; строки drilldown содержат дату/счёт/сущность/тип/количество/цену/сумму/комиссию/налог/ID транзакции и итог; сохранение параметров для не-вклада/неизвестного счёта возвращает 404/409 или предупреждение по спецификации; `DELETE /api/config` удаляет `config.json`, но данные сессии остаются до очистки; каждый ответ `/api/*` имеет `Cache-Control: no-store`; тело запроса и имена из импорта не логируются (проверка через `caplog`).

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose run --rm dev pytest backend/tests/test_api.py -v`
Ожидается: FAIL.

- [ ] **Шаг 3: Реализовать состояние, схемы, маршруты и раздачу статики**

`AppState` владеет `SessionStore`, `ConfigStore` и опциональными `RawFile`/`ImportReport`/`PriceBook`/`ResultEngine`/`PassiveIncomeEngine`; при успешном импорте заменяет все загруженные объекты; при `set_roles` объединяет валидные роли в `AppConfig` и сохраняет, пересоздаёт движки; при `save_deposit` требует существующий счёт с ролью вклада, проверяет end > start, rate > 0, сохраняет параметры, пересоздаёт движок; удаление параметров вклада убирает их. `result`/`result_drilldown`/`passive_income` возвращают 409, если данные не загружены. `clear_session` очищает только хранилище/сырые данные/движки; `reset_config` удаляет файл конфигурации, сбрасывает роли/параметры в памяти и пересоздаёт движки с автоподсказками, если сессия загружена.

Маршруты:
- `POST /api/import` (multipart `file`, лимит 128 МиБ с 413, прочитать все байты, вызвать импорт состояния, вернуть `ImportReport`; `KmyDecryptError`/`KmyParseError` → 400 с фиксированным безопасным сообщением + предупреждения отчёта, если доступны).
- `GET /api/status` → `{loaded, report, data_min, data_max, base_currency}`.
- `GET /api/accounts` → счета с `role`, `hint`, `type_code`, `currency`, `parent_id` и предупреждениями.
- `PUT /api/accounts/roles` → тело `{roles: {id: "portfolio"|"deposit"|"other"}}`; возвращает разрешённые роли + предупреждения; неизвестная роль — 422.
- `GET /api/deposits` → `{as_of, items: [{account_id, name, balance, actual_trailing_gross, forecast_12m_gross, params, status}]}`; `PUT /api/deposits/{account_id}`, `DELETE /api/deposits/{account_id}`.
- `GET /api/result` (`scope`, `preset=all|current_year|custom`, опционально `start`,`end`) → сериализованная сводка + строки `yearly` из `engine.yearly(scope, window)`; `GET /api/result/drilldown` (те же параметры периода + `component`, опционально `entity_id`) → `{rows, total}`.
- `GET /api/passive-income` (`scope` по умолчанию `combined`) → отчёт пассивного дохода; `GET /api/passive-income/drilldown` (`scope,start,end,kind?`, где kind — `dividend|coupon|deposit_interest` или отсутствует для всех, `entity_id?`) → строки/итог.
- `POST /api/session/clear`; `DELETE /api/config`.
- Middleware выставляет `Cache-Control: no-store` для `/api`. Монтировать `frontend/dist` в `/`, если он есть (SPA fallback `index.html`), никогда не проксировать внешние ассеты. CORS не добавлять (только same-origin). `run()` использует `uvicorn.run(create_app(), host=os.environ.get("KMY_HOST", "127.0.0.1"), port=int(os.environ.get("KMY_PORT", "8000")))`; в Compose runtime задаёт `KMY_HOST=0.0.0.0`, но публикует только `127.0.0.1:8000:8000`. Путь конфигурации по умолчанию — `KMY_DASHBOARD_CONFIG` или `~/.config/kmymoney-local-dashboard/config.json` (Compose задаёт `/data/config.json`). Добавить `if __name__ == "__main__": run()`, чтобы runtime `CMD ["tini","--","python","-m","backend.app.main"]` запускал сервер.

- [ ] **Шаг 4: Запустить тест и убедиться, что он проходит**

Запустить: `docker compose run --rm dev pytest backend/tests/test_api.py -v`
Ожидается: PASS.

- [ ] **Шаг 5: Закоммитить**

```bash
git add backend/app/schemas.py backend/app/api.py backend/app/main.py backend/app/models.py backend/tests/test_api.py pyproject.toml
git commit -m "feat: expose localhost API with session, roles, deposits, and reports"
```

## Задача 12: Каркас фронтенда, типизированный API-клиент, оболочка и общий переключатель охвата

**Файлы:**
- Создать: `frontend/package.json`, `frontend/vite.config.ts`, `frontend/tsconfig.json`, `frontend/index.html`, `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/api.ts`, `frontend/src/types.ts`, `frontend/src/format.ts`, `frontend/src/components/AppShell.tsx`, `frontend/src/components/ScopeSwitch.tsx`, `frontend/src/pages/ImportPage.tsx`, `frontend/src/pages/ResultPage.tsx`, `frontend/src/pages/PassiveIncomePage.tsx`, `frontend/src/pages/DepositsPage.tsx`, `frontend/src/pages/SettingsPage.tsx`, `frontend/src/test/setup.ts`, `frontend/src/App.test.tsx`
- Изменить: `Dockerfile`, `docker-compose.yml`, `.dockerignore` (зависимости сборки/разработки фронтенда в образе)

**Интерфейсы:**
- Использует: HTTP-контракты API из задачи 11 (`/api/status`, `/api/import`, `/api/accounts`, `/api/accounts/roles`, `/api/result`, `/api/result/drilldown`, `/api/passive-income`, `/api/passive-income/drilldown`, `/api/deposits`, `/api/deposits/{id}`, `/api/session/clear`, `/api/config`).
- Предоставляет:
  - `Scope = "portfolio" | "deposits" | "combined"`; `ScopeSwitch({ value, onChange })` рендерит кнопки с точными подписями `Портфель`, `Вклады`, `Общее` и `aria-pressed`.
  - объект `api`: `status()`, `accounts()`, `importFile(file: File)`, `saveRoles(roles)`, `result(params)`, `resultDrilldown(params)`, `passiveIncome(scope)`, `passiveDrilldown(params)`, `deposits()`, `saveDeposit(id, data)`, `deleteDeposit(id)`, `clearSession()`, `resetConfig()`. Все используют относительные `/api/...`, `cache: "no-store"` и бросают `ApiError(message,status)` с `detail` от сервера.
  - `AppShell({ children, page, onPage, loaded, scope, onScope, hasWarnings })` с вкладками навигации `Импорт`, `Результат`, `Пассивный доход`, `Вклады`, `Настройки`.
  - `App` хранит `status`, `scope`, `page`; загружает статус при монтировании; передаёт страницам props `scope`/`onScopeChange`/`onReload`. В этой задаче страницы — минимальные заглушки только с заголовками; задачи 13/14 заменят внутренности, не меняя props.

- [ ] **Шаг 1: Написать падающий тест**

```tsx
it("shows shell and keeps the selected scope across Result and Passive pages", async () => {
  vi.mock("./api", () => ({ api: mockApi }))
  mockApi.status.mockResolvedValue({ loaded: true, report: { base_currency: "RUB", counts: {} }, data_min: "2024-01-01", data_max: "2026-12-23", base_currency: "RUB" })
  render(<App />)
  const resultTab = await screen.findByRole("tab", { name: "Результат" })
  fireEvent.click(resultTab)
  expect(screen.getByRole("button", { name: "Портфель" })).toHaveAttribute("aria-pressed", "true")
  fireEvent.click(screen.getByRole("button", { name: "Вклады" }))
  expect(screen.getByRole("button", { name: "Вклады" })).toHaveAttribute("aria-pressed", "true")
  fireEvent.click(screen.getByRole("tab", { name: "Пассивный доход" }))
  expect(screen.getByRole("button", { name: "Вклады" })).toHaveAttribute("aria-pressed", "true")
  expect(screen.getByRole("button", { name: "Общее" })).toBeInTheDocument()
})
```

Дополнительно проверить: `ApiError` показывает `detail` сервера, `formatMoney("1234.50")` рендерит `1 234,50 ₽` (допускается неразрывный/обычный пробел), `formatPercent` отображает null как `—`, setup подключает `@testing-library/jest-dom`; `npm run build` проходит без внешних URL в собранных ассетах (проверка/grep в задаче 15).

Добавить стадию `frontend-builder` (`node:22-bookworm-slim`, `npm ci`, `npm run build`) и копировать `dist` в runtime `/app/frontend/dist`; в `dev` выполнять `npm --prefix frontend ci`, чтобы зависимости были в образе; добавить `dev` именованный том `frontend_node_modules:/app/frontend/node_modules`, чтобы bind mount не скрывал установленные модули. Сгенерировать lock-файл без Node на хосте: `docker run --rm -v "$PWD/frontend:/work" -w /work node:22-bookworm-slim npm install --package-lock-only`; закоммитить `frontend/package-lock.json`.

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose build dev && docker compose run --rm dev npm --prefix frontend test -- --run src/App.test.tsx`
Ожидается: образ собирается с npm-зависимостями; тест ПАДАЕТ (файлы отсутствуют).

- [ ] **Шаг 3: Реализовать каркас, API-клиент, типы, оболочку, `ScopeSwitch` и `App`**

`package.json`: dependencies `react`, `react-dom`, `recharts`; devDependencies `vite`, `@vitejs/plugin-react`, `typescript`, `vitest`, `jsdom`, `@testing-library/react`, `@testing-library/jest-dom`, `@testing-library/user-event`; scripts `dev`, `build` (`tsc -b && vite build`), `test` (`vitest`). Все установки выполняются через `docker compose build dev`; никогда не запускать `npm install` на хосте и не коммитить `node_modules`. `vite.config.ts`: react plugin, сервер на `0.0.0.0`, proxy `/api` → `http://127.0.0.1:8000`, build `outDir: "dist"`, test `environment: "jsdom"`, `setupFiles: "./src/test/setup.ts"`. Никаких CDN-ссылок в `index.html`. `api.ts`: небольшая обёртка над fetch проверяет `response.ok`, разбирает JSON и повторно бросает `ApiError`; `importFile` использует `FormData` с полем `"file"`. `types.ts` повторяет DTO задачи 11, денежные поля типизированы как `string`, `xirr: number | null`. `App.tsx`: начальная загрузка статуса через `api.status()`; состояния загрузки/ошибки с понятными русскими сообщениями; страница по умолчанию `"import"` при отсутствии загрузки, иначе сохраняется выбранная; scope по умолчанию `"portfolio"`; рендерить `AppShell` с нужной страницей (пока заголовки-заглушки). `ScopeSwitch` — сегментированный переключатель из трёх кнопок с `aria-pressed`, подписи неизменяемы. `AppShell` рендерит пункты навигации с `role="tab"` и `aria-selected` (чтобы не дублировать доступные имена с кнопками охвата) и при загруженных данных на страницах `result`/`passive` показывает `ScopeSwitch`. Страницы принимают `{ scope, onScopeChange, reload }`, заглушки просто показывают заголовок.

- [ ] **Шаг 4: Запустить тест и сборку runtime-образа**

Запустить:
```bash
docker compose run --rm dev npm --prefix frontend test -- --run src/App.test.tsx
docker compose build app
```
Ожидается: PASS; runtime-образ собирается со вшитыми статическими файлами SPA; `frontend/node_modules` не создаётся в рабочем дереве репозитория.

- [ ] **Шаг 5: Закоммитить**

```bash
git add Dockerfile docker-compose.yml .dockerignore frontend
git commit -m "feat: scaffold local SPA shell, API client, and report scope switch"
```

## Задача 13: Экраны импорта/разметки счетов и «Результат»

**Файлы:**
- Создать: `frontend/src/components/ImportPanel.tsx`, `frontend/src/components/AccountRoleEditor.tsx`, `frontend/src/components/DecompositionCards.tsx`, `frontend/src/components/DrilldownDrawer.tsx`, `frontend/src/pages/result.test.tsx`
- Изменить: `frontend/src/pages/ImportPage.tsx`, `frontend/src/pages/ResultPage.tsx`, `frontend/src/types.ts`, `frontend/src/format.ts`

**Интерфейсы:**
- Использует: `api.importFile`, `api.accounts`, `api.saveRoles`, `api.clearSession`, `api.result`, `api.resultDrilldown`, `api.deposits`, состояние `ScopeSwitch` из `App`.
- Предоставляет: `ImportPage` с загрузкой drag/drop/выбором файла, сводкой, предупреждениями, `AccountRoleEditor` и действием очистки сессии; `ResultPage` с пресетами периода, карточками, разложением, панелью drilldown, таблицей позиций, таблицей по годам и списком вкладов. Ответ API для `ResultPage` включает `yearly: PeriodRow[]`, который рендерится как таблица периодов. Ответ `api.deposits()` имеет форму `{ as_of, items: DepositRow[] }`, где `DepositRow` содержит `account_id, name, balance, actual_trailing_gross, forecast_12m_gross, params, status`.

- [ ] **Шаг 1: Написать падающий тест**

```tsx
it("imports, shows report, edits account roles", async () => {
  mockApi.importFile.mockResolvedValue(importReportFixture)
  mockApi.accounts.mockResolvedValue({ accounts: accountsFixture, warnings: [] })
  render(<ImportPage onReload={vi.fn()} />)
  const input = screen.getByLabelText("Файл KMyMoney .kmy")
  fireEvent.change(input, { target: { files: [new File(["x"], "sample.kmy")] } })
  await screen.findByText("32 791")
  expect(screen.getByText("RUB")).toBeInTheDocument()
  fireEvent.change(screen.getByLabelText("Роль счёта A_SAVINGS"), { target: { value: "deposit" } })
  fireEvent.click(screen.getByRole("button", { name: "Сохранить разметку" }))
  expect(mockApi.saveRoles).toHaveBeenCalledWith(expect.objectContaining({ A_SAVINGS: "deposit" }))
})

it("renders result decomposition and opens drilldown with exact rows", async () => {
  mockApi.result.mockResolvedValue(resultFixture)
  mockApi.resultDrilldown.mockResolvedValue(drilldownFixture)
  render(<ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />)
  await screen.findByText("Дивиденды")
  fireEvent.click(screen.getByRole("button", { name: /Дивиденды/ }))
  expect(mockApi.resultDrilldown).toHaveBeenCalledWith(expect.objectContaining({ scope: "portfolio", component: "dividends" }))
  expect(await screen.findByText("T_DIV")).toBeInTheDocument()
  expect(screen.getByText(/1 234,50/)).toBeInTheDocument()
})

it("shows — for unavailable result and an explicit warning", async () => {
  mockApi.result.mockResolvedValue({ ...resultFixture, absolute_result: null, xirr: null, warnings: ["Нет цены E_MISSING на 2026-12-23"] })
  render(<ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />)
  expect(await screen.findByText("Нет цены E_MISSING на 2026-12-23")).toBeInTheDocument()
  expect(screen.getAllByText("—").length).toBeGreaterThan(0)
})
```

Дополнительные тесты: ошибка импорта из `ApiError` показывает сообщение и сохраняет предыдущее состояние; загрузчик принимает `.kmy`; таблица счетов показывает подсказку и выбранную роль и реализует все три варианта; ошибка сохранения отображается; переключение пресета периода (`Всё время`, `Текущий год`, `Произвольный период`) с валидацией дат и вызовом API с произвольными датами; все девять подписей компонентов и их значения рендерятся; форматирование отрицательных значений/null XIRR; таблица позиций показывает имя/результат/долю, а список вкладов виден для `scope="deposits"`/`"combined"` и скрыт для `portfolio`; строки годовой таблицы рендерятся; панель drilldown закрывается.

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose run --rm dev npm --prefix frontend test -- --run src/pages/result.test.tsx`
Ожидается: FAIL.

- [ ] **Шаг 3: Реализовать UI импорта и результата**

`ImportPage`: поле выбора файла и drop-зона вызывают `api.importFile`; показывать загрузку/ошибку; при успехе показать счётчики в формате `Intl.NumberFormat("ru-RU")`, период `data_min`–`data_max`, базовую валюту, количества действий, предупреждения с предупреждающим стилем; вызвать `onReload`; отрендерить `AccountRoleEditor` по `api.accounts()`. `AccountRoleEditor` хранит черновик ролей, инициализированный из счетов; каждая строка подписана `Роль счёта <id>`, варианты — `Портфель`, `Вклады`, `Прочее`; показывать автоподсказку, сохранять через `api.saveRoles(draft)` и показывать предупреждения/результат. Кнопка очистки сессии вызывает `api.clearSession`, затем `onReload` и показывает подтверждение; окна браузера не использовать, кроме необязательного confirm.

`ResultPage`: управление периодом по умолчанию `preset="all"`, кнопки `Всё время`, `Текущий год`, `Произвольный период`; для произвольного показывать поля дат `С`/`По` и запрашивать только при валидном start<=end. Загрузка при монтировании и изменении scope/preset/дат с защитой от устаревших ответов; показывать индикатор загрузки и ошибку. Карточки: `Стоимость на конец`, `Внешние потоки` (C/W), `Абсолютный результат`, `XIRR` (процент; null → `—`). `DecompositionCards` рендерит кнопку каждого компонента с русской подписью, знаковой суммой и `aria-label` с подписью; клик открывает `DrilldownDrawer`, запрашивающий `api.resultDrilldown({ scope, preset, start, end, component, entity_id? })`; панель — `<dialog>`/боковая панель с заголовком, предупреждением о ненулевом остатке, строками с датой, счётом, сущностью/бумагой, типом операции, количеством, ценой, суммой, комиссией, налогом, ID исходной транзакции и итогом; кнопка закрытия. Таблица позиций `Кто дал/отнял` с именем/типом сущности, результатом, дивидендами/процентами, изменением и отформатированной долей; таблица `По годам` с потоками/результатом/XIRR; при `scope` равном `deposits` или `combined` запросить `api.deposits()` и показать список `Вклады` с балансом и фактическими процентами за 12 месяцев отдельно от результата; для portfolio скрыть. Предупреждения результата показывать над карточками. Никогда не показывать прогноз на экране «Результат».

- [ ] **Шаг 4: Запустить тест и убедиться, что он проходит**

Запустить: `docker compose run --rm dev npm --prefix frontend test -- --run src/pages/result.test.tsx`
Ожидается: PASS.

- [ ] **Шаг 5: Закоммитить**

```bash
git add frontend/src
git commit -m "feat: build import/mapping and result screens with drilldowns"
```

## Задача 14: Экраны «Пассивный доход», «Вклады» и «Настройки»

**Файлы:**
- Создать: `frontend/src/components/MonthlyBars.tsx`, `frontend/src/components/EventCalendar.tsx`, `frontend/src/components/DepositEditor.tsx`, `frontend/src/pages/passive-deposits-settings.test.tsx`
- Изменить: `frontend/src/pages/PassiveIncomePage.tsx`, `frontend/src/pages/DepositsPage.tsx`, `frontend/src/pages/SettingsPage.tsx`, `frontend/src/types.ts`

**Интерфейсы:**
- Использует: `api.passiveIncome`, `api.passiveDrilldown`, `api.deposits`, `api.saveDeposit`, `api.deleteDeposit`, `api.accounts`, `api.saveRoles`, `api.clearSession`, `api.resetConfig`, общий `Scope` из `App`.
- Предоставляет:
  - `PassiveIncomePage({ scope, onScopeChange, reload })`: рендерит карточки факта gross/net/tax и разбивки, средний месяц, карточку прогноза gross с явной пометкой `оценка`; `MonthlyBars({ facts, forecast })` рисует два непересекающихся ряда (прогноз не входит в факт); кнопки разбивки факта (`Дивиденды`, `Купоны`, `Проценты по вкладам`) открывают `DrilldownDrawer` через `api.passiveDrilldown({ scope, start: fact_window_start, end: as_of, kind })`; `EventCalendar({ events })`; таблица элементов с частотой, последней выплатой, yield on cost, следующей датой/суммой и статусами (`estimate_by_history` → `Оценка по истории`, `no_history` → `Нет данных`, `no_params` → `Нет параметров`, `matured` → `Срок истёк`). Загружать при смене scope.
  - `DepositsPage({ scope, onScopeChange, reload })`: список `DepositRow` с балансом, параметрами, днями до конца, фактическими процентами за 12 месяцев и прогнозом на 12 месяцев; добавление/редактирование через `DepositEditor({ accountId, value, onSubmit, onCancel })`; удаление параметров. Пустое состояние `Нет вкладов — отметьте счёт как «Вклад» в настройках`. После сохранения/удаления обновлять через `api.deposits` и `reload`.
  - `SettingsPage({ reload })`: переиспользует `AccountRoleEditor`, показывает заметку о приватности и опасные действия `Очистить сессию` (`api.clearSession`) и `Сбросить настройки` (`api.resetConfig`) с `window.confirm`; после успеха вызывает `reload`.

- [ ] **Шаг 1: Написать падающий тест**

```tsx
it("separates fact and forecast and drills down fact totals", async () => {
  mockApi.passiveIncome.mockResolvedValue(passiveReportFixture)
  mockApi.passiveDrilldown.mockResolvedValue(drilldownFixture)
  render(<PassiveIncomePage scope="combined" onScopeChange={vi.fn()} reload={vi.fn()} />)
  expect(await screen.findByText("Факт за 12 месяцев (gross)")).toBeInTheDocument()
  expect(screen.getByText("Прогноз на 12 месяцев (оценка)")).toBeInTheDocument()
  expect(screen.getByText("Оценка по истории")).toBeInTheDocument()
  expect(screen.getAllByText("Оценка").length).toBeGreaterThan(0)
  fireEvent.click(screen.getByRole("button", { name: /Дивиденды/ }))
  expect(mockApi.passiveDrilldown).toHaveBeenCalledWith(expect.objectContaining({ scope: "combined", kind: "dividend" }))
  expect(await screen.findByText("T_DIV")).toBeInTheDocument()
})

it("edits deposit params and keeps actual vs forecast labels", async () => {
  mockApi.deposits.mockResolvedValue({ as_of: "2026-12-23", items: [depositRowFixture] })
  render(<DepositsPage scope="deposits" onScopeChange={vi.fn()} reload={vi.fn()} />)
  fireEvent.click(await screen.findByRole("button", { name: "Изменить параметры" }))
  fireEvent.change(screen.getByLabelText("Ставка, % годовых"), { target: { value: "14" } })
  fireEvent.click(screen.getByRole("button", { name: "Сохранить" }))
  expect(mockApi.saveDeposit).toHaveBeenCalledWith("A_DEPOSIT", expect.objectContaining({ rate_annual: "14" }))
})
```

Дополнительные тесты: смена scope вызывает новый `api.passiveIncome`; статусы no-history/no-params/matured и пустой список вкладов рендерятся; `yield_on_cost` показывается процентом или `—`; календарь отсортирован по дате и содержит дату/тип/сущность/сумму/`Оценка`, пустой календарь показывает сообщение; форма вклада требует ставку/начало/конец и end>start, варианты частоты `Ежемесячно`, `Ежеквартально`, `Раз в полгода`, `В конце срока`, чекбокс капитализации и заметку; удаление вызывает `api.deleteDeposit` после подтверждения; «Настройки» очищают сессию/сбрасывают настройки через API, обрабатывают отмену, показывают текст о приватности, а сброс перезагружает данные; все экраны показывают ошибки API без падения.

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose run --rm dev npm --prefix frontend test -- --run src/pages/passive-deposits-settings.test.tsx`
Ожидается: FAIL.

- [ ] **Шаг 3: Реализовать UI пассивного дохода, вкладов и настроек**

`MonthlyBars`: использовать Recharts `ResponsiveContainer`, `BarChart`, два ряда `Bar` `fact` и `forecast` разных цветов, без стекирования, подписи месяцев по оси X, tooltip и легенду `Факт` и `Прогноз (оценка)`; дополнительно рендерить доступную таблицу/список месячных строк с `data-status` и подписями. `EventCalendar`: таблица, отсортированная по дате, с подписями типов (`Дивиденд`, `Купон`, `Проценты по вкладу`, `Окончание вклада`), источником и статусом `Оценка`. Карточки факта: gross основной, net/tax рядом; разбивка факта из `facts.dividends_gross`, `facts.coupons_gross`, `facts.deposit_interest_gross` (кнопки только для ненулевых или все три; клик вызывает drilldown с соответствующим kind); средний месяц = gross/12. Карточка/таблица прогноза явно помечены `оценка` и никогда не добавляются к карточкам факта. Таблица элементов использует `PassiveItemRow`, показывает `yield_on_cost` через `formatPercent`, подпись `status` и последнюю выплату. `DepositEditor` — контролируемая форма с клиентской валидацией и нормализацией пустой заметки в `""`; значения частоты строго `"monthly"|"quarterly"|"semiannual"|"end"`. `DepositsPage` вычисляет `days_to_end` из `as_of`/параметров или берёт значение API; фактические и прогнозные суммы подписаны отдельно, статусы — бейджами. `SettingsPage` переиспользует `AccountRoleEditor`, показывает заметку о приватности `config.json` 0600 и подтверждает опасные действия.

- [ ] **Шаг 4: Запустить тест и убедиться, что он проходит**

Запустить: `docker compose run --rm dev npm --prefix frontend test -- --run src/pages/passive-deposits-settings.test.tsx`
Ожидается: PASS.

- [ ] **Шаг 5: Закоммитить**

```bash
git add frontend/src
git commit -m "feat: add passive income, deposits, and settings screens"
```

## Задача 15: Сквозные приёмочные тесты, проверка реального файла и документация

**Файлы:**
- Создать: `backend/tests/test_acceptance.py`, `scripts/import_check.py`, `README.md`, `.gitignore`
- Изменить: `backend/app/api.py` / `backend/app/result_engine.py` при необходимости для защиты пустых файлов; `docker-compose.yml` (healthcheck); `pyproject.toml` при добавлении точки входа скрипта
- Добавить сгенерированный `frontend/package-lock.json` (в git); без `node_modules` и `.venv` на хосте

**Интерфейсы:**
- Использует: все предыдущие задачи.
- Предоставляет: `scripts/import_check.py <path-to-kmy>` печатает безопасную сводку (формат, базовая валюта, период, счётчики, действия, роли, результат портфеля если вычислим, предупреждения) без записи файлов и логирования секретов; `README.md` с инструкциями запуска/тестов/приватности/ограничений; сквозные приёмочные тесты.

- [ ] **Шаг 1: Написать падающий тест**

```python
def test_end_to_end_import_result_passive_params_privacy(tmp_path, acceptance_kmy_bytes):
    before = hashlib.sha256(acceptance_kmy_bytes).hexdigest()
    app = create_app(AppState(config_path=tmp_path / "config.json"))
    c = TestClient(app)
    r = c.post("/api/import", files={"file": ("a.kmy", acceptance_kmy_bytes, "application/xml")})
    assert r.status_code == 200 and r.json()["base_currency"] == "RUB"
    assert hashlib.sha256(acceptance_kmy_bytes).hexdigest() == before  # исходник никогда не изменяется
    c.put("/api/accounts/roles", json={"roles": {"A_SEC": "portfolio", "A_CASH": "portfolio", "A_BANK": "other", "A_DEP": "deposit"}})
    res = c.get("/api/result?scope=portfolio&preset=all").json()
    assert Decimal(res["components"]["dividends"]) != 0
    assert abs(sum(Decimal(v) for v in res["components"].values()) - Decimal(res["absolute_result"])) <= Decimal("0.05")
    assert abs((Decimal(res["v_end"]) + Decimal(res["withdrawals"]) - Decimal(res["v_start"]) - Decimal(res["contributions"])) - Decimal(res["absolute_result"])) <= Decimal("0.05")
    for comp in res["components"]:
        rows = c.get(f"/api/result/drilldown?scope=portfolio&preset=all&component={comp}").json()["rows"]
        assert abs(sum(Decimal(x["amount"]) for x in rows) - Decimal(res["components"][comp])) <= Decimal("0.05")
    p = c.get("/api/passive-income?scope=portfolio").json()
    assert p["facts"]["trailing_gross"] == p["facts"]["dividends_gross"] + p["facts"]["coupons_gross"] + p["facts"]["deposit_interest_gross"]
    assert p["forecast"]["calendar"] and all(e["status"] == "estimate" for e in p["forecast"]["calendar"])
    res_dep_before = c.get("/api/result?scope=deposits&preset=all").json()
    pass_before = c.get("/api/passive-income?scope=deposits").json()
    c.put("/api/deposits/A_DEP", json={"rate_annual": "20", "start_date": "2025-01-01", "end_date": "2027-01-01", "frequency": "quarterly", "capitalization": True, "note": "test"})
    res_dep_after = c.get("/api/result?scope=deposits&preset=all").json()
    pass_after = c.get("/api/passive-income?scope=deposits").json()
    assert res_dep_after["absolute_result"] == res_dep_before["absolute_result"]
    assert pass_after["facts"] == pass_before["facts"]
    assert pass_after["forecast"]["gross_total"] != pass_before["forecast"]["gross_total"]
    assert set(json.loads((tmp_path / "config.json").read_text())) <= {"version", "roles", "deposits", "settings"}
    assert c.post("/api/session/clear").status_code == 200
    assert c.get("/api/result?scope=portfolio&preset=all").status_code == 409
    assert list(tmp_path.glob("*")) == [tmp_path / "config.json"]
```

Дополнительно проверить: минимальный пустой файл/файл без транзакций и фикстура без вкладов/дивидендов возвращают валидные пустые ответы результата/пассивного дохода без 500; конфиг переживает очистку сессии, но удаляется `DELETE /api/config`.

- [ ] **Шаг 2: Запустить тест и убедиться, что он падает**

Запустить: `docker compose run --rm dev pytest backend/tests/test_acceptance.py -v`
Ожидается: FAIL.

- [ ] **Шаг 3: Реализовать защиту краевых случаев, CLI-проверку и README**

Добавить защиту пустых файлов: если в разобранном файле нет транзакций/дат, импорт всё равно успешен с предупреждениями; эндпоинты результата/пассивного дохода возвращают пустые структуры с понятными предупреждениями и `null` вместо падения (409 остаётся только если сессия не импортирована). `scripts/import_check.py` собирает `SessionStore`/отчёт и автоподсказки ролей, печатает `format`, `base_currency`, период, счётчики, действия, роли, предупреждения и компоненты результата портфеля (`—` при неполной оценке); никогда не пишет расшифрованные байты/конфиг. Добавить в Compose `healthcheck` для `app` через Python `urllib` к `http://127.0.0.1:8000/api/status` (без зависимости от `curl` в runtime-образе).

README описывает Docker-only установку и команды (`docker compose build`, `docker compose up -d app`, тесты через `docker compose run --rm dev ...`, проверку через `docker compose run --rm -v "$(realpath <file>):/input.kmy:ro" dev python scripts/import_check.py /input.kmy`), исключения первой версии, гарантии приватности (публикация только на `127.0.0.1:8000`, конфиг только `/data/config.json` 0600 в именованном томе, без сети/CDN в runtime), ручную проверку реального файла (расшифровка через `gpg` внутри контейнера при наличии ключа или загрузка уже расшифрованного `.kmy`; проверка контрольной суммы исходника; сверка 320 счетов / 87 бумаг / 32 791 транзакции / 68 305 сплитов / RUB на известном образце) и правило, что на хосте не нужны Python/Node. `.gitignore` исключает `.venv/`, `__pycache__/`, `.pytest_cache/`, `node_modules/`, `frontend/node_modules/`, `frontend/dist/`, `config.json`, `data/`, `.env`.

- [ ] **Шаг 4: Запустить все проверки внутри Docker**

Запустить:
```bash
docker compose build
docker compose run --rm dev pytest -v
docker compose run --rm dev npm --prefix frontend test -- --run
docker compose run --rm dev npm --prefix frontend run build
docker compose up -d --build app
curl -fsS http://127.0.0.1:8000/api/status
docker compose port app 8000
docker compose run --rm app python -c "from backend.app.config_store import ConfigStore; from backend.app.models import AppConfig, AccountRole; ConfigStore('/data/config.json').save(AppConfig(roles={'A1': AccountRole.DEPOSIT.value}))"
docker compose run --rm app stat -c '%a' /data/config.json
docker compose run --rm app python -c "from backend.app.config_store import ConfigStore; assert ConfigStore('/data/config.json').load().roles['A1'] == 'deposit'"
docker compose run --rm app rm /data/config.json
docker compose down
```
Ожидается: все backend- и frontend-тесты проходят внутри контейнеров; сборка SPA успешна; `curl` возвращает JSON статуса; `docker compose port app 8000` начинается с `127.0.0.1:`; конфиг сохраняется в именованном томе с правами `600` и переживает пересоздание контейнера; в репозитории на хосте нет `node_modules`/`.venv`; в собранном JS нет внешних URL (допустим только namespace `www.w3.org`; без CDN/Google Fonts/unpkg); `git status --short` показывает только ожидаемые файлы.

- [ ] **Шаг 5: Закоммитить**

```bash
git add backend/tests/test_acceptance.py scripts/import_check.py README.md .gitignore docker-compose.yml frontend/package-lock.json
git commit -m "test: add end-to-end acceptance checks and Docker usage docs"
```
