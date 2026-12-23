# Локальный кабинет KMyMoney Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Локальное браузерное приложение, которое читает `.kmy` без изменения исходника и показывает отчёты «Результат» и «Пассивный доход» по портфелю, вкладам и их объединению.

**Architecture:** Приложение разрабатывается, тестируется и запускается в Docker. Runtime-образ на `python:3.12-slim-bookworm` содержит backend, собранный SPA и `gnupg`; dev-сервис монтирует исходники, но все зависимости установлены в образ. Backend принимает `.kmy` в память, разбирает XML KMyMoney и загружает нормализованные данные в SQLite `:memory:`. Расчёты — точные `Fraction` в базовой валюте файла; SPA на React/Vite получает JSON-срезы и drill-down. Docker Compose публикует только `127.0.0.1:8000`, а `config.json` с правами `0600` хранится в именованном volume `/data`.

**Tech Stack:** Docker + Docker Compose; `python:3.12-slim-bookworm`, `node:22-bookworm-slim` (только build/dev), `gnupg`, `pinentry-curses`; Python 3.12, FastAPI, Uvicorn, Pydantic, pytest, `fractions.Fraction`, `sqlite3`, `subprocess(gpg)`; React + TypeScript + Vite, Recharts, Vitest + Testing Library. Все npm-ассеты собираются локально в образе, CDN и телеметрия не используются; на хосте не нужны Python/Node.

**Spec:** `docs/superpowers/specs/2026-12-23-kmymoney-local-dashboard-design.md`

## Global Constraints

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

## Review Focus

- **Многопроводочная выплата с налогом/комиссией/отрицательной корректировкой:** gross, tax, fee, cash и сторно должны попасть в правильные компоненты без двойного счёта; отрицательная корректировка уменьшает факт, а не отбрасывается.
- **Корпоративные действия `Split` и `Add` с отрицательными shares:** сплит/консолидация меняет количество и цену за бумагу без выбытия и P&L; списание в ноль даёт реализованный убыток; неоднозначный `Add` сохраняет стоимость и выдаёт предупреждение.
- **Устаревшая или отсутствующая котировка/курс:** as-of оценка не использует будущую цену; при отсутствии цены на дату позиция получает явный статус/предупреждение, а не нулевую или выдуманную стоимость.
- **Переводы между портфелем и вкладом, валютные остатки и внешние потоки:** внутренний перевод не становится доходом/расходом ни в одном режиме; внешние потоки дают верные `C`/`W`, а валютный эффект не теряется.
- **Граничные и пустые данные:** нет вкладов/дивидендов/цен, нулевые потоки, убыточный портфель, пустой диапазон дат и неизвестные типы операций не роняют API/UI и дают понятные сообщения.
- **Docker-границы и сохраняемость:** порт опубликован только на `127.0.0.1`; конфиг переживает пересоздание контейнера в volume, но не лежит в исходниках; тесты и сборка работают в контейнере без хостовых Python/Node и без временных расшифрованных файлов на диске.

---

## File Structure

```text
Dockerfile             # base/dev/runtime (+ frontend-builder в Task 12)
docker-compose.yml     # app (127.0.0.1:8000, volume /data) + dev
.dockerignore
pyproject.toml
backend/app/
  __init__.py
  models.py          # dataclasses домена и DTO, без I/O
  rational.py        # Fraction/date parsing, форматирование
  config_store.py    # config.json 0600, схема, миграция v1
  kmy_xml.py         # XML KMyMoney -> RawFile
  gpg_decrypt.py     # определение формата и gpg stdin->stdout
  importer.py        # bytes -> ImportService -> SessionStore
  session_store.py   # SQLite :memory:, загрузка RawFile, запросы
  classifier.py      # типы операций, категории, действия
  roles.py           # авто-подсказки ролей и валидация разметки
  price_book.py      # as-of цены/курсы, stale-флаги
  ledger.py          # остатки, позиции, FIFO-партии, потоки
  result_engine.py   # R, XIRR, разложение, сверка режимов
  passive_income.py  # факт, yield on cost, прогноз, календарь
  schemas.py         # Pydantic request/response
  api.py             # FastAPI routes и ошибки
  main.py            # app factory, static SPA, KMY_HOST/KMY_PORT run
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

## Task 1: Dockerized project scaffold and exact rational primitives

**Files:**
- Create: `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `pyproject.toml`, `backend/app/__init__.py`, `backend/app/rational.py`, `backend/tests/test_rational.py`, `backend/tests/conftest.py`

**Interfaces:**
- Consumes: none.
- Produces: `parse_fraction(text: str) -> Fraction`, `format_money(value: Fraction, digits: int = 2) -> str`, `parse_date(text: str) -> date`, `month_key(d: date) -> str`; dev/runtime Docker images and `dev`/`app` Compose services.

- [ ] **Step 1: Write the failing test and container scaffold**

Test:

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

Minimal `Dockerfile` stages: `base` on `python:3.12-slim-bookworm` with `gnupg`, `pinentry-curses`, `tini`; `node` on `node:22-bookworm-slim`; `dev` on `base` copying Node/npm from `node`, installing `git` and Python dev deps into `/opt/venv` (`UV_PROJECT_ENVIRONMENT` not needed; use `pip install -e ".[dev]"`), with `PATH=/opt/venv/bin:$PATH`, workdir `/app`, unbuffered Python; `runtime` on `base` installing prod deps, non-root user, `/data` owned by that user, `CMD` for uvicorn (main service is added in Task 11; at this point the image builds but is not started). `docker-compose.yml`: `dev` builds target `dev`, mounts `.:/app`, `command: sleep infinity`, environment `KMY_DASHBOARD_CONFIG=/tmp/kmymoney-dev/config.json`; `app` builds target `runtime`, publishes only `127.0.0.1:8000:8000`, environment `KMY_HOST=0.0.0.0`, `KMY_PORT=8000`, `KMY_DASHBOARD_CONFIG=/data/config.json`, named volume `kmymoney_data:/data`. `.dockerignore` excludes `.git`, `.venv`, `node_modules`, `frontend/node_modules`, `frontend/dist`, caches, `config.json`, `*.kmy`, local data. `pyproject.toml` configures package discovery, pytest `testpaths = ["backend/tests"]`, runtime deps `fastapi`, `uvicorn[standard]`, `python-multipart`, `pydantic`, dev deps `pytest`, `httpx`.

- [ ] **Step 2: Run test in dev container to verify it fails**

Run: `docker compose build dev && docker compose run --rm dev pytest backend/tests/test_rational.py -v`
Expected: image builds with all dependencies; test FAILS with `ModuleNotFoundError` / function not defined.

- [ ] **Step 3: Implement minimal rational functions**

`parse_fraction` splits on `/`, validates non-zero denominator, returns `Fraction(int(num), int(den))` (whole numbers return `Fraction(int(text))`). `parse_date` accepts ISO date prefix `YYYY-MM-DD`. `month_key` returns `YYYY-MM`. `format_money` uses integer half-away-from-zero rounding on hundredths. Add `backend/__init__.py` and `backend/tests/__init__.py` if needed by pytest. Ensure `docker compose config` is valid and no source/dependency install is needed on the host.

- [ ] **Step 4: Run test and container checks**

Run:
```bash
docker compose run --rm dev pytest backend/tests/test_rational.py -v
docker compose config
docker compose run --rm dev sh -c 'python --version && node --version && npm --version && gpg --version | head -1'
```
Expected: PASS (2 tests); Compose config valid; Python/Node/npm/gpg versions print from inside the container.

- [ ] **Step 5: Commit**

```bash
git add Dockerfile docker-compose.yml .dockerignore pyproject.toml backend/app backend/tests
git commit -m "chore: add Dockerized scaffold and exact rational helpers"
```

## Task 2: Persistent config store with privacy guarantees

**Files:**
- Create: `backend/app/config_store.py`, `backend/tests/test_config_store.py`
- Modify: `backend/app/models.py` (create if absent with config domain types)

**Interfaces:**
- Consumes: none.
- Produces: `AccountRole` enum (`PORTFOLIO`, `DEPOSIT`, `OTHER`), `DepositParams` dataclass (`rate_annual: Fraction` — годовая ставка в процентах, например `16` = 16% годовых, `start_date: date`, `end_date: date`, `frequency: Literal["monthly","quarterly","semiannual","end"]`, `capitalization: bool`, `note: str`), `ConfigStore(path: Path)` with `load() -> AppConfig`, `save(config: AppConfig) -> None`, `reset() -> None`; writes JSON schema `version: 1`, `roles: dict[str,str]`, `deposits: dict[str, dict]`, `settings: dict`. `AppConfig` contains no amount/description fields.

- [ ] **Step 1: Write the failing test**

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

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose run --rm dev pytest backend/tests/test_config_store.py -v`
Expected: FAIL with missing module.

- [ ] **Step 3: Implement `models.py` config types and `ConfigStore`**

Serialize `Fraction` rate as string `"16"` or `"12.5"`; ISO dates; atomic write via temporary sibling + `os.chmod(0o600)` before replace; load missing file as empty `AppConfig`; reject unknown fields and schema version; `reset()` deletes the file if present. No logging of values.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker compose run --rm dev pytest backend/tests/test_config_store.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/models.py backend/app/config_store.py backend/tests/test_config_store.py
git commit -m "feat: add private 0600 config store"
```

## Task 3: Safe KMyMoney XML parser

**Files:**
- Create: `backend/app/kmy_xml.py`, `backend/tests/fixtures/sample.kmy`, `backend/tests/test_kmy_xml.py`
- Modify: `backend/app/models.py`

**Interfaces:**
- Consumes: `parse_fraction`, `parse_date`.
- Produces: raw dataclasses `RawFile(file_version, base_currency, accounts: tuple[RawAccount,...], securities: tuple[RawSecurity,...], currencies: tuple[RawCurrency,...], prices: tuple[RawPricePair,...], transactions: tuple[RawTransaction,...], data_min: date|None, data_max: date|None, warnings: tuple[str,...])`; `RawAccount(id, parent_id, type_code, name, currency, opened)`; `RawSecurity(id, name, symbol, type_code, trading_currency)`; `RawPricePair(from_id, to_id, prices: tuple[RawPrice(date, price, source),...])`; `RawTransaction(id, post_date, entry_date, commodity, memo, splits)`; `RawSplit(id, account_id, value, shares, price, action, memo)`; `parse_kmy_xml(data: bytes) -> RawFile`.

- [ ] **Step 1: Write the failing test**

Fixture contains `VERSION id="1"`, `KEYVALUEPAIRS` with `kmm-baseCurrency="RUB"`, accounts type 7/15/1/2/12/13, security `E1`, one price pair `E1->RUB`, a multi-split Dividend with negative rational values, an IntIncome coupon, and a Split action. Test:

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

Also assert `parse_kmy_xml(b"<KMYMONEY><FILEINFO/>...")` missing base currency yields warning and `base_currency="RUB"` fallback only if currency list contains RUB; malformed/DOCTYPE XML raises `KmyParseError`.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose run --rm dev pytest backend/tests/test_kmy_xml.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement parser**

Use `xml.etree.ElementTree.fromstring`; reject bytes containing `<!DOCTYPE`/`<!ENTITY`. Locate children defensively (missing optional sections -> empty + warning; missing TRANSACTIONS/ACCOUNTS -> `KmyParseError`). Read `FILEINFO/VERSION@id`, `KEYVALUEPAIRS/PAIR@key="kmm-baseCurrency"`. Parse `PRICES/PRICEPAIR/PRICE`, `TRANSACTIONS/TRANSACTION/SPLITS/SPLIT`, all attributes with defaults `""`, rational defaults `0/1` and price default `1/1`. Preserve split order and duplicate/negative entries. Determine `data_min/data_max` from transaction `postdate` and price dates (transaction dates preferred; both included). Unknown top-level tags ignored. Never mutate input.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker compose run --rm dev pytest backend/tests/test_kmy_xml.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/kmy_xml.py backend/app/models.py backend/tests/fixtures/sample.kmy backend/tests/test_kmy_xml.py
git commit -m "feat: parse KMyMoney XML with exact rationals"
```

## Task 4: Local PGP decoding boundary without disk copies

**Files:**
- Create: `backend/app/gpg_decrypt.py`, `backend/tests/test_gpg_decrypt.py`
- Modify: `backend/app/models.py`

**Interfaces:**
- Consumes: none.
- Produces: `SourceFormat = Literal["xml", "pgp"]`; `detect_source(data: bytes) -> SourceFormat`; `decode_kmy(data: bytes, timeout_s: float = 180.0) -> tuple[bytes, SourceFormat]`; `KmyDecryptError(Exception)`.

- [ ] **Step 1: Write the failing test**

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

Also monkeypatch `Path.write_bytes`, `Path.write_text`, `tempfile.NamedTemporaryFile` to raise; assert PGP path never touches them. Reject XML-looking non-KMyMoney and empty/oversized (>128 MiB) data with `KmyDecryptError`.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose run --rm dev pytest backend/tests/test_gpg_decrypt.py -v`
Expected: FAIL (module missing).

- [ ] **Step 3: Implement `detect_source` and `decode_kmy`**

`detect_source` strips UTF-8 BOM/whitespace and treats data starting with `<?xml` or `<KMYMONEY` and containing `<KMYMONEY` as XML; otherwise `"pgp"`. `decode_kmy` returns XML bytes unchanged or runs `subprocess.run(["gpg", "--quiet", "--decrypt"], input=data, stdout=PIPE, stderr=PIPE, timeout=timeout_s, shell=False, env=_gpg_env())`, preserving `DISPLAY`, `WAYLAND_DISPLAY`, `XDG_RUNTIME_DIR`, `DBUS_SESSION_BUS_ADDRESS`, `GPG_TTY`, `GPG_AGENT_INFO`, `PATH`, `HOME` from the current environment. Non-zero/timeout raises `KmyDecryptError` with a fixed Russian message suggesting local pinentry confirmation or uploading an already decrypted `.kmy`; never include stdout/stderr/data. Verify decrypted output is XML before returning.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker compose run --rm dev pytest backend/tests/test_gpg_decrypt.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/gpg_decrypt.py backend/app/models.py backend/tests/test_gpg_decrypt.py
git commit -m "feat: add memory-only local PGP decoding"
```

## Task 5: In-memory SQLite session store and import report

**Files:**
- Create: `backend/app/session_store.py`, `backend/app/importer.py`, `backend/tests/test_session_store.py`, `backend/tests/test_importer.py`
- Modify: `backend/app/models.py`

**Interfaces:**
- Consumes: `RawFile` and raw dataclasses from Task 3; `decode_kmy` from Task 4.
- Produces: `SessionStore(db_path: str = ":memory:")` with `load(raw: RawFile) -> None`, `clear() -> None`, `is_loaded: bool`, `accounts() -> list[RawAccount]`, `securities()`, `currencies()`, `price_pairs() -> list[RawPricePair]`, `transactions() -> list[RawTransaction]`, `counts() -> dict[str, int]`; `ImportService(store: SessionStore).import_bytes(data: bytes) -> ImportReport`; `ImportReport` model with `source_format`, `file_version`, `base_currency`, `data_min`, `data_max`, `counts`, `action_counts`, `warnings`.

- [ ] **Step 1: Write the failing test**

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

Also test repeated successful import does not accumulate rows, and `clear()` empties all tables. A store test inspects `PRAGMA database_list` and asserts name `:memory:`/file empty (no decrypted DB file).

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose run --rm dev pytest backend/tests/test_session_store.py backend/tests/test_importer.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement schema, store, and importer**

Tables: `accounts`, `securities`, `currencies`, `price_pairs`, `prices`, `transactions`, `splits`; rational columns stored as `(num INTEGER, den INTEGER)`, dates as ISO text, `splits` has `tx_id`, `ordinal`, all raw split attrs. `load()` clears and inserts in one transaction. `SessionStore` is single-process/single-active-session; expose `lock: threading.RLock` for API/task 11. `ImportService.import_bytes` calls `decode_kmy`, `parse_kmy_xml`, `store.load`, counts records, counts supported actions (`""`, `Buy`, `Sell`, `Dividend`, `IntIncome`, `Split`, `Add`), adds one warning per unsupported action like `"UnknownAction: <action> (N)"`, also warns if `file_version != "5.2.2"` or base currency missing. Import failure leaves previous session unchanged: decode/parse before load, catch and re-raise without clearing store.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker compose run --rm dev pytest backend/tests/test_session_store.py backend/tests/test_importer.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/session_store.py backend/app/importer.py backend/app/models.py backend/tests/test_session_store.py backend/tests/test_importer.py
git commit -m "feat: normalize imports into in-memory SQLite with report"
```

## Task 6: Account roles, auto-hints, and scope selection

**Files:**
- Create: `backend/app/roles.py`, `backend/tests/test_roles.py`
- Modify: `backend/app/models.py` (if `ScopeMode`/`RoleResolution` belong here), `backend/app/config_store.py` only if loader helpers are needed

**Interfaces:**
- Consumes: `RawFile`, `RawAccount`, `AppConfig`, `AccountRole` (Tasks 2, 5).
- Produces: `ScopeMode = Literal["portfolio","deposits","combined"]`; `default_role_hints(raw: RawFile) -> dict[str, AccountRole]`; `resolve_roles(raw: RawFile, config: AppConfig) -> RoleResolution` where `RoleResolution` has `roles: dict[str, AccountRole]`, `warnings: list[str]`; `scope_accounts(roles, mode: ScopeMode) -> frozenset[str]`.

- [ ] **Step 1: Write the failing test**

```python
def test_hints_cover_real_kmy_shapes_and_config_overrides(sample_raw):
    hints = default_role_hints(sample_raw)
    assert hints["A_INV"] == AccountRole.PORTFOLIO          # type 7
    assert hints["A_SEC"] == AccountRole.PORTFOLIO          # type 15
    assert hints["A_BROKER_CASH"] == AccountRole.PORTFOLIO  # type 1/9, "Брокерский счёт"/"ИИС"
    assert hints["A_SAVINGS"] == AccountRole.DEPOSIT        # type 2, candidate
    assert hints["A_CARD"] == AccountRole.OTHER             # type 1, no broker marker
    cfg = AppConfig(roles={"A_SAVINGS": "other", "A_UNKNOWN": "deposit"})
    res = resolve_roles(sample_raw, cfg)
    assert res.roles["A_SAVINGS"] == AccountRole.OTHER
    assert any("A_UNKNOWN" in w for w in res.warnings)
    assert scope_accounts(res.roles, "portfolio") == frozenset({"A_INV", "A_SEC", "A_BROKER_CASH"})
    assert scope_accounts(res.roles, "deposits") == frozenset()
    assert scope_accounts(res.roles, "combined") == frozenset({"A_INV", "A_SEC", "A_BROKER_CASH"})
```

Also test a discovered deposit is in `deposits`, `combined` is exact union, invalid/unknown role value is ignored with warning, and a type-15 security account explicitly mapped to `OTHER` is removed from portfolio.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose run --rm dev pytest backend/tests/test_roles.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement role hints and resolution**

`default_role_hints`: type codes `"7"` (investment) and `"15"` (security subaccount) → `PORTFOLIO`; type `"2"` (savings) → `DEPOSIT`; types `"1"`/`"9"` → `PORTFOLIO` if casefolded account name or any ancestor name contains `брокер`, `иис`, `трейдинг`, `broker` or `iis`, otherwise `OTHER`; all remaining types → `OTHER`. Resolve config values from strings; unknown account IDs produce warnings and are ignored; unknown role strings ignored with warning; explicit config role overrides hint. `scope_accounts` returns `{id for role == PORTFOLIO}`, `{id for role == DEPOSIT}`, or their union. Do not include type 12/13 category accounts in any scope.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker compose run --rm dev pytest backend/tests/test_roles.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/roles.py backend/app/models.py backend/tests/test_roles.py
git commit -m "feat: map KMyMoney accounts to portfolio/deposit/other scopes"
```

## Task 7: As-of price book and FX conversion

**Files:**
- Create: `backend/app/price_book.py`, `backend/tests/test_price_book.py`
- Modify: `backend/app/models.py`

**Interfaces:**
- Consumes: `RawFile`, `RawSecurity`, `RawPricePair` from Tasks 3/5; `parse_fraction`, `date`.
- Produces: `Quote(kind: Literal["price","fx"], key: str, value: Fraction, date: date, source: str)`; `PriceBook.from_raw(raw: RawFile, as_of: date | None = None)`; `PriceBook.security_quote(security: RawSecurity, on: date) -> Quote | None`; `PriceBook.fx_quote(currency: str, on: date) -> Quote | None`; `PriceBook.stale(quote: Quote) -> bool`; `PriceBook.as_of: date`. For base currency `fx_quote` returns `Quote("fx", base, 1, on, "identity")`.

- [ ] **Step 1: Write the failing test**

```python
def test_as_of_never_uses_future_quote(raw_with_prices):
    book = PriceBook.from_raw(raw_with_prices, as_of=date(2026, 12, 23))
    q = book.security_quote(sec, date(2026, 2, 1))
    assert q.value == Fraction(100) and q.date == date(2026, 1, 1)
    assert book.security_quote(sec, date(2025, 12, 31)) is None  # no future price
    assert book.stale(q) is True

def test_fx_inverse_and_security_value_split_are_exact(raw_with_prices):
    book = PriceBook.from_raw(raw_with_prices)
    usd = book.fx_quote("USD", date(2026, 2, 1))
    assert usd.value == Fraction(1) / Fraction(121, 10000)  # inverse of RUB->USD
    q = book.security_quote(foreign_sec, date(2026, 2, 1))
    assert q.value == Fraction(2)  # price in trading currency USD
    assert usd.value == Fraction(10000, 121)
```

Also test same-date last price chosen (latest entry), duplicate dates deterministic (last entry in XML), stale false when price date == as_of, missing FX yields `None`, and direct ccy->base preferred over inverse.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose run --rm dev pytest backend/tests/test_price_book.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement as-of series index**

Build sorted arrays per pair key from `prices`. `security_quote`: use pair `(security.id, security.trading_currency)` if present; else pair `(security.id, base_currency)` divided by `fx_quote(security.trading_currency, quote_date)` if that FX exists at the quote date; else `None`. Price pairs `from_id -> to_id` apply as direct; for FX `currency -> base`, fallback inverse `base -> currency` using exact reciprocal. Binary-search last entry `date <= on` (no lookahead). Return quote with original quote date/source. `stale` means `quote.date < self.as_of` and quote kind price/fx not identity. `as_of` defaults to max date among transaction postdates and price dates.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker compose run --rm dev pytest backend/tests/test_price_book.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/price_book.py backend/app/models.py backend/tests/test_price_book.py
git commit -m "feat: add as-of quote book with exact fx conversion"
```

## Task 8: Transaction classification and FIFO ledger with external flows

**Files:**
- Create: `backend/app/classifier.py`, `backend/app/ledger.py`, `backend/tests/test_ledger.py`
- Modify: `backend/app/models.py`, `backend/app/session_store.py` (add `raw_file() -> RawFile` reconstructing stored tables), `backend/tests/test_session_store.py` (assert `raw_file()` round-trip)

**Interfaces:**
- Consumes: `RawFile`/raw dataclasses, `AccountRole`, `scope_accounts`, `PriceBook`, `SessionStore`.
- Produces:
  - `TxKind` enum: `BUY`, `SELL`, `DIVIDEND`, `COUPON`, `DEPOSIT_INTEREST`, `TRANSFER`, `CORPORATE_SPLIT`, `CORPORATE_ADD`, `OTHER_INCOME`, `FEE`, `TAX`, `UNKNOWN`.
  - `classify_transaction(tx: RawTransaction, accounts: dict[str, RawAccount], roles: dict[str, AccountRole]) -> TxClassification` (`tx_id`, `kind`, `security_id`, `warnings`).
  - `classify_category(account: RawAccount) -> Literal["asset","income","tax","fee","expense"]`.
  - `calculate_ledger(raw: RawFile, roles: dict[str, AccountRole], price_book: PriceBook, scope: ScopeMode, start_exclusive: date | None, end: date) -> LedgerResult`.
  - `LedgerResult(start: date | None, end: date, v_start: Fraction | None, v_end: Fraction | None, contributions: Fraction, withdrawals: Fraction, external_flows: list[FlowRow], components: dict[str, Fraction], component_rows: dict[str, list[ComponentRow]], warnings: list[str])`; components keys exactly `dividends`, `deposit_interest`, `realized_pnl`, `unrealized_pnl`, `fx_effect`, `other_income`, `fees`, `taxes`. `ComponentRow(date, tx_id, account_id, entity_type, entity_id, operation_type, label, amount, tax, fee, shares, price)`. `amount` is signed gross for income components or signed P&L/FX; `tax` and `fee` are positive withheld/charged amounts (negative only for a reversal); `components["taxes"]` and `components["fees"]` are stored as negative signed values. `FlowRow(date, tx_id, amount, kind)` with kind `"contribution"|"withdrawal"`.

- [ ] **Step 1: Write the failing test**

```python
def calc(fx, scope):
    return calculate_ledger(fx.raw, fx.roles, fx.price_book, scope, None, date(2026, 12, 23))

def test_dividend_tax_fee_and_negative_correction_reconcile(ledger_fixture):
    res = calc(ledger_fixture, "portfolio")
    assert res.components["dividends"] == Fraction(935) - Fraction(40)
    assert res.components["taxes"] == Fraction(-121) + Fraction(5)  # reversal restores 5
    assert res.components["fees"] == Fraction(-5)
    assert res.v_end + res.withdrawals - res.v_start - res.contributions == sum(res.components.values())

def test_internal_transfer_is_not_flow_but_cross_scope_transfer_is(ledger_fixture):
    p = calc(ledger_fixture, "portfolio")
    d = calc(ledger_fixture, "deposits")
    c = calc(ledger_fixture, "combined")
    # transfer 10000 portfolio -> deposit during empty-return period
    assert p.withdrawals == 10000 and d.contributions == 10000
    assert c.contributions == 0 and c.withdrawals == 0
    assert p.v_end + p.withdrawals - p.v_start - p.contributions == 0
    assert d.v_end + d.withdrawals - d.v_start - d.contributions == 0
    assert c.v_end + c.withdrawals - c.v_start - c.contributions == 0
```

Add tests: exact category classification of `Налог`, `Налоги`, `Комиссия`, `Биржа` (expense), `Проценты` (income), English names; `Split` preserves total cost and adjusts per-unit quantity; negative `Add` consolidation vs write-off; ambiguous `Add` warning and unchanged cost; FIFO sell with two lots uses exact `qty*(P_T-P_b)*F_b` and `qty*P_T*(F_T-F_b)`; missing price returns `v_end=None` with warning and does not use future price; foreign cash FX via FIFO rate; external-flows only against non-income/expense accounts.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose run --rm dev pytest backend/tests/test_ledger.py -v`
Expected: FAIL (modules missing).

- [ ] **Step 3: Implement classifier and ledger**

Classifier priority by split action: `Sell`, `Buy`, `Dividend`, `IntIncome`, `Split`, `Add`; no action uses asset counterpart: scope asset → deposit account plus income category = `DEPOSIT_INTEREST`; asset→asset = `TRANSFER`; asset plus category = `OTHER_INCOME`/`FEE`/`TAX`; mixed/unsupported actions = `UNKNOWN` + warning. Security ID for Dividend/Coupon/Buy/Sell/Split/Add comes from the type-15 split account's currency (`account.currency` equals security ID); security split has zero shares for Dividend/Coupon.

Ledger mechanics:
- `classify_category` by account type (`12` income, `13` expense) and casefolded name keywords: tax `налог`/`tax`, fee `комисс`/`биржа`/`fee` (for type 13), otherwise income/expense.
- Asset account types exclude `12`, `13`; scope membership per `scope_accounts`.
- Transaction base value: split `value` is in `tx.commodity`; convert with `fx_quote(tx.commodity, tx.post_date)`; missing rate adds warning and marks affected totals unavailable/residual.
- External flows: if a transaction touches a non-income/expense account outside scope and has net non-zero value in scope asset splits, add net to `contributions` (positive) or `withdrawals` (negative abs value) with `FlowRow`; no outside non-category account means no external flow (income is return, fee/tax is deduction).
- Security lots FIFO per `(account_id, security_id)`: `(qty, price_ccy, fx_buy, date, tx_id)`. Buy: derive `cost_base = split.value*fx(tx.commodity)`, `F_b = fx(security.trading_currency)` and `P_b = cost_base/(qty*F_b)`. Sell: remove FIFO lots; `proceeds_base = -split.value*fx(tx.commodity)`, `F_s = fx(trading_currency)`, `P_s = proceeds_base/(qty_sold*F_s)`; split realized gain into `realized_pnl += q*(P_s-P_b)*F_b` and `fx_effect += q*P_s*(F_s-F_b)`. Write-off from negative `Add` to zero quantities uses `P_s=0, F_s=F_b` → full cost as negative `realized_pnl`. `Split` and consolidation `Add` keep total cost basis, redistribute quantity/per-unit cost, no P&L; negative `Add` with zero resulting qty is write-off; otherwise if memo matches split/консолидат/обратн treat as consolidation, else apply quantity change and emit warning. Positive `Add` uses split value as cost; warns if ambiguous.
- Cash/deposit lots FIFO per `(account_id, currency)` from split `shares`; foreign currency lots carry FX rate at receipt; outflows realize FX from lot rate to outflow date, remaining lots have unrealized FX `qty*(F_end-F_lot)`. Base currency has zero FX.
- Income transactions (`DIVIDEND`, `COUPON`, `DEPOSIT_INTEREST`, `OTHER_INCOME`): gross = `-sum(value * fx of type-12 splits)`, withheld tax = sum type-13 tax splits (positive normally), fees = sum type-13 fee splits (positive normally); other type-13 expense reduces `other_income`; negative correction transactions are processed normally, preserving signs. Store `components["taxes"] = -withheld_tax`, `components["fees"] = -fees`, and positive withheld/charged values on each `ComponentRow` (negative for a reversal). Only transactions touching an in-scope asset account contribute. Attribute dividend/coupon `entity_id` to security, deposit interest to deposit account, fees/taxes to annotated security or asset account.
- Unrealized components = cumulative lot price/FX gain at `end` minus at `start_exclusive`; realized components from disposals in `(start_exclusive, end]`. Start snapshot is zero if `start_exclusive is None`. `v_start/v_end` from end-of-day snapshots at those dates using `price_book` as-of those dates; include securities, cash and deposits in scope. For unvalued positions set total `None` and add exact warning naming account/security/date. `component_rows` populated for drill-down (including lot rows with `tx_id` source for realized/unrealized/FX).
- `raw_file()` reconstructs the same `RawFile` from SQLite with exact rationals, preserving split order.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker compose run --rm dev pytest backend/tests/test_ledger.py backend/tests/test_session_store.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/classifier.py backend/app/ledger.py backend/app/session_store.py backend/app/models.py backend/tests/test_ledger.py backend/tests/test_session_store.py
git commit -m "feat: add classified FIFO ledger, valuation snapshots, and external flows"
```

## Task 9: Result engine, XIRR, decomposition residual, and drill-down

**Files:**
- Create: `backend/app/result_engine.py`, `backend/tests/test_result_engine.py`
- Modify: `backend/app/models.py` (result DTO types)

**Interfaces:**
- Consumes: `LedgerResult`, `calculate_ledger`, `PriceBook`, `RawFile`, roles/scope.
- Produces:
  - `PeriodWindow(start_exclusive: date | None, end: date, start_label: date | None, end_requested: date | None)`.
  - `resolve_period(data_min: date, data_max: date, preset: Literal["all","current_year","custom"], start: date | None = None, end: date | None = None) -> PeriodWindow`.
  - `xirr(flows: list[tuple[date, Fraction]]) -> float | None`.
  - `ResultEngine(raw: RawFile, roles: dict[str, AccountRole], price_book: PriceBook)` with `compute(scope, window) -> ResultSummary`, `yearly(scope, window) -> list[PeriodRow]`, `drilldown(scope, window, component, entity_id=None) -> list[ComponentRow]`.
  - `ResultSummary(scope, window, v_start, v_end, contributions, withdrawals, absolute_result, xirr, components: dict[str, Fraction], positions: list[PositionRow], warnings: list[str])`; components keys include the eight ledger keys plus `unexplained`. `PositionRow(entity_id, entity_type, name, v_start, v_end, dividends, deposit_interest, realized_pnl, unrealized_pnl, fx_effect, fees, taxes, other, result, share_of_result)`. `PeriodRow(period_start, period_end, v_start, v_end, contributions, withdrawals, result, xirr)`.

- [ ] **Step 1: Write the failing test**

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

Add tests for period presets (`all` starts before first data; `current_year` uses `last_data_year-12-31` boundary; custom `from..to` uses `from-1day` exclusive; `to > data_max` clamped with warning), missing valuation gives `absolute_result=None`/`xirr=None` with warning instead of exception, stale price warning appears, zero contributions/withdrawals safe, negative result share handled, yearly rows for an all-time fixture span expected years, and all-time includes history older than 12 months.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose run --rm dev pytest backend/tests/test_result_engine.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement engine**

`resolve_period`: `all` → `start_exclusive=None`, `end=data_max`; `current_year` → `start_exclusive=date(data_max.year-1,12,31)`, `end=data_max`; `custom` validates both dates and `start <= end`, `start_exclusive = start - timedelta(days=1)`, `end = min(end, data_max)`, records `end_requested` when clamped. `compute` calls `calculate_ledger`, sets `absolute_result = v_end + withdrawals - v_start - contributions` only when both valuations exist, otherwise `None` with warnings; builds signed components (`fees`/`taxes` negative as returned), computes `unexplained = absolute_result - sum(eight components)` (or `None` if unavailable), adds a plain-language warning when non-zero, and ensures component sum equals `absolute_result`. `xirr` builds dated flows `(-v_start at start_exclusive if present)`, `(-contribution)`, `(+withdrawal)`, `(+v_end at end)`, returns `None` unless a sign change and finite root exist; solve NPV `sum(cf/(1+r)**(days/365)) = 0` with bisection over `r in (-0.999999, 1e6)` (tested tolerance 1e-8). `positions` attributes component rows by entity, includes `other` residual row so sum of position results equals `R`; share = `result / R` or `None` if `R == 0`. `yearly` computes each calendar-year slice clipped to window using same period semantics and returns one row per year (even empty years in range) with result/XIRR. `drilldown` filters ledger component rows by entity; for `unexplained` returns one synthetic row with `tx_id=None` and exact residual amount.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker compose run --rm dev pytest backend/tests/test_result_engine.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/result_engine.py backend/app/models.py backend/tests/test_result_engine.py
git commit -m "feat: add result decomposition, XIRR, periods, and drilldowns"
```

## Task 10: Passive income facts, yield on cost, forecasts, and calendar

**Files:**
- Create: `backend/app/passive_income.py`, `backend/tests/test_passive_income.py`
- Modify: `backend/app/ledger.py` (add `open_cost_basis(...) -> dict[str, Fraction]` and `deposit_principal(...) -> dict[str, Fraction]` helpers), `backend/app/models.py`

**Interfaces:**
- Consumes: `RawFile`, `AppConfig` deposit params (`rate_annual` is in percent per annum), `AccountRole`/scope, `PriceBook`, `calculate_ledger`, `ComponentRow`, `open_cost_basis`, `deposit_principal`.
- Produces:
  - `trailing_12_months(as_of: date) -> tuple[date, date]` inclusive `(as_of - 1 year + 1 day, as_of)` with day clamped; `next_12_months(as_of: date) -> tuple[date, date]` `(as_of + 1 day, as_of + 1 year)`.
  - `PassiveIncomeEngine(raw: RawFile, roles: dict[str, AccountRole], config: AppConfig, price_book: PriceBook)` with `report(scope: ScopeMode, as_of: date | None = None) -> PassiveIncomeReport` and `drilldown(scope, start_inclusive, end_inclusive, kind: Literal["dividend","coupon","deposit_interest"] | None = None, entity_id: str | None = None) -> list[ComponentRow]` (kind `None` returns all three kinds).
  - `PassiveIncomeReport(as_of, fact_window_start, forecast_window_end, facts: PassiveFacts, forecast: PassiveForecast, items: list[PassiveItemRow], warnings: list[str])`; `PassiveFacts(trailing_gross, trailing_net, trailing_tax, trailing_fees, dividends_gross, coupons_gross, deposit_interest_gross, monthly_average_gross, monthly: list[MonthlyPassiveRow])`; `PassiveForecast(gross_total, monthly: list[MonthlyPassiveRow], calendar: list[CalendarEvent])`; `MonthlyPassiveRow(month: str, gross: Fraction, net: Fraction | None, tax: Fraction, status: Literal["fact","estimate"])` (estimate rows have `net=None, tax=0`); `PassiveItemRow(entity_type: Literal["security","deposit"], entity_id, name, kind: Literal["dividend","coupon","deposit_interest","none"], payments_per_year: int | None, last_payment_date: date | None, last_payment_gross: Fraction | None, trailing_gross: Fraction, trailing_net: Fraction, trailing_tax: Fraction, yield_on_cost: Fraction | None, next_expected_date: date | None, next_expected_gross: Fraction | None, forecast_12m_gross: Fraction, status: Literal["ok","estimate_by_history","no_history","matured","no_params"])`; `CalendarEvent(date, kind: Literal["dividend","coupon","deposit_interest","deposit_end"], entity_type, entity_id, name, amount: Fraction, status: Literal["estimate"], source: Literal["history","params"])`.

- [ ] **Step 1: Write the failing test**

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

Additional tests: forecast from full history despite no payments in trailing 12m (label `estimate_by_history` and event appears); no history → no forecast/event and `no_history`; 2020 purchase cost basis gives yield-on-cost using 2020 cost, not 2026 price; negative dividend correction reduces fact; monthly forecast buckets cover the 12-month forecast window and gross totals match sum; forecast `net` is null and tax zero (taxes not modeled); simple vs capitalized deposit forecast (capitalized strictly greater, exact values computed via `balance*rate/100*days/365`, principal balance from KMyMoney, params only affect forecast); deposit maturity and next payment dates; no params → `no_params`; scope filters portfolio/deposit/combined; facts exclude forecast and `drilldown` sum equals fact component; `as_of` defaults to raw max data date not today.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose run --rm dev pytest backend/tests/test_passive_income.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement passive income engine**

Facts: compute `calculate_ledger(raw, roles, price_book, scope, None, as_of)` once; take `component_rows["dividends"]` and `["deposit_interest"]` (amount = gross; row tax/fee stored as positive withheld amounts, possibly negative on correction; net = gross - tax - fee). Split security rows by `operation_type`: `Dividend` contributes `dividends_gross`, `IntIncome` contributes `coupons_gross`; deposit rows contribute `deposit_interest_gross`. `drilldown(kind=None)` filters these rows by kind (or returns all three when None). Filter rows by `fact_window_start <= date <= as_of`; aggregate monthly buckets keyed `YYYY-MM` for calendar months intersecting the trailing window (include zero buckets) and by entity. `monthly_average_gross = trailing_gross / 12`; sums are exact `Fraction`. `open_cost_basis` returns current open FIFO lot base cost by `(security_id)` over scope; `yield_on_cost` for a security = trailing gross by that security / its open cost basis (None if cost 0); for deposit = trailing gross interest by account / `deposit_principal` (net external contributions to that account from beginning minus withdrawals; None if principal ≤ 0). Never use current market price for yield on cost.

Forecast horizon = `next_12_months(as_of)`. Securities/coupons:
- collect all positive gross dividend/coupon events per security from full history; determine `recent` = events in trailing 36 months, `basis` = recent if nonempty else all positive events; `expected_months = sorted({event.month for event in basis})`, `payments_per_year = len(expected_months)`, `last_payment = latest positive event overall`; if no positive history → `status="no_history"`, no events.
- For each expected month that intersects forecast horizon, event date = last payment day clamped to month; amount = last payment gross; add `CalendarEvent(kind="dividend"|"coupon", source="history", status="estimate")`. Set item status `estimate_by_history` when no positive payment occurred in the trailing 12 months (forecast still built from older history), otherwise `ok`.
- `forecast.monthly` has 12 buckets from forecast start month through end month with estimated gross; `forecast.gross_total = sum`; facts remain separate.

Deposit forecast:
- Need `AppConfig.deposits[account_id]`; skip with `no_params` if absent; if `end_date <= as_of` mark `matured` and no future events/forecast.
- Determine payment dates from `start_date` by frequency (`monthly` +1m, `quarterly` +3m, `semiannual` +6m, `end` only at end_date, clamped days) up to `end_date`; find dates in `(as_of, min(end_date, forecast_window_end)]`. Balance = current KMyMoney account balance in base currency; accrual per interval = `balance * (rate_annual/100) * Fraction(days, 365)`. Non-capitalized: balance unchanged, event amount = interval accrual. Capitalized: event amount = accrual and `balance += accrual` at each event. `deposit_end` event at `end_date` when within forecast window with expected balance amount (principal return is calendar event, not added to passive income gross). `forecast.gross_total` for deposit = sum of interest events. Compute item `next_expected_date/gross`, `forecast_12m_gross`, status `"ok"` (note forecast is estimate).
- Combined forecast monthly/calendar merges portfolio and deposit results according to scope. Aggregate items by security id or deposit account. Do not mutate config or raw data.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker compose run --rm dev pytest backend/tests/test_passive_income.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/passive_income.py backend/app/ledger.py backend/app/models.py backend/tests/test_passive_income.py
git commit -m "feat: add passive income facts, history forecast, yield on cost, and deposit calendar"
```

## Task 11: Local FastAPI application, schemas, state, and endpoints

**Files:**
- Create: `backend/app/schemas.py`, `backend/app/api.py`, `backend/app/main.py`, `backend/tests/test_api.py`
- Modify: `backend/app/models.py` (API-facing dataclass fields only if needed), `pyproject.toml` (entry point)

**Interfaces:**
- Consumes: `ImportService`, `SessionStore`, `ConfigStore`, `RawFile`, roles, `PriceBook`, `ResultEngine`, `PassiveIncomeEngine`.
- Produces: `AppState(config_path: Path | None = None)` holding one active in-memory session with a `threading.RLock`, methods `import_bytes`, `accounts_view`, `set_roles`, `deposits_view`, `save_deposit`, `delete_deposit`, `result`, `result_drilldown`, `passive_income`, `passive_drilldown`, `clear_session`, `reset_config`; `create_app(state: AppState | None = None) -> FastAPI`; `run() -> None` binding `KMY_HOST` (default `127.0.0.1`) and `KMY_PORT` (default `8000`); JSON schemas in `schemas.py`. Money values are serialized as decimal strings with 2 fraction digits (exact math remains `Fraction` internally; rounding only at the API boundary); percentages/rates as strings; XIRR as float or null.

- [ ] **Step 1: Write the failing test**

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

Additional API tests: GPG failure returns 400 with generic message and does not expose stderr; bad multipart/empty/oversized file returns 400/413; unknown scope/preset/date returns 422; missing dates for custom period returns 422; result response contains components including `unexplained`, positions, warnings; drilldown rows include date/account/entity/type/quantity/price/amount/fee/tax/tx id and total; deposit save for non-deposit/unknown account returns 404/409 or warning as specified; `DELETE /api/config` removes `config.json` while session data stays until clear; every `/api/*` response has `Cache-Control: no-store`; no request body or imported names logged (use `caplog` assertion).

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose run --rm dev pytest backend/tests/test_api.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement state, schemas, routes, static mounting**

`AppState` owns `SessionStore`, `ConfigStore`, optional `RawFile`/`ImportReport`/`PriceBook`/`ResultEngine`/`PassiveIncomeEngine`; on import success replace all loaded objects; on `set_roles` merge valid roles into `AppConfig` and save; remap engines; on `save_deposit` require existing deposit-role account, validate end > start, rate > 0, persist params, rebuild engine; deposit delete removes params. `result`/`result_drilldown`/`passive_income` return 409 if not loaded. `clear_session` clears store/raw/engines only; `reset_config` deletes config file, resets in-memory roles/deposits, and rebuilds engines with default hints if a session is loaded.

Routes:
- `POST /api/import` (multipart `file`, enforce 128 MiB with 413, read all bytes, call state import, return `ImportReport`; `KmyDecryptError`/`KmyParseError` → 400 with fixed safe message + report warnings when available).
- `GET /api/status` → `{loaded, report, data_min, data_max, base_currency}`.
- `GET /api/accounts` → accounts with `role`, `hint`, `type_code`, `currency`, `parent_id`, warnings.
- `PUT /api/accounts/roles` → body `{roles: {id: "portfolio"|"deposit"|"other"}}`; returns resolved roles + warnings; unknown role 422.
- `GET /api/deposits` → `{as_of, items: [{account_id, name, balance, actual_trailing_gross, forecast_12m_gross, params, status}]}`; `PUT /api/deposits/{account_id}`, `DELETE /api/deposits/{account_id}`.
- `GET /api/result` (`scope`, `preset=all|current_year|custom`, optional `start`,`end`) → computed summary serialized plus `yearly` rows from `engine.yearly(scope, window)`; `GET /api/result/drilldown` (same period params + `component`, optional `entity_id`) → `{rows, total}`.
- `GET /api/passive-income` (`scope` default `combined`) → passive report; `GET /api/passive-income/drilldown` (`scope,start,end,kind?` where kind is `dividend|coupon|deposit_interest` or omitted for all, `entity_id?`) → rows/total.
- `POST /api/session/clear`; `DELETE /api/config`.
- Middleware sets `Cache-Control: no-store` for `/api`. Mount `frontend/dist` at `/` if present (SPA fallback `index.html`), never proxy external assets. Add CORS none (same-origin only). `run()` uses `uvicorn.run(create_app(), host=os.environ.get("KMY_HOST", "127.0.0.1"), port=int(os.environ.get("KMY_PORT", "8000")))`; Compose runtime sets `KMY_HOST=0.0.0.0` while publishing only `127.0.0.1:8000:8000`. Default config path `KMY_DASHBOARD_CONFIG` or `~/.config/kmymoney-local-dashboard/config.json` (Compose sets `/data/config.json`). Provide `if __name__ == "__main__": run()` so runtime `CMD ["tini","--","python","-m","backend.app.main"]` starts the server.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker compose run --rm dev pytest backend/tests/test_api.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/schemas.py backend/app/api.py backend/app/main.py backend/app/models.py backend/tests/test_api.py pyproject.toml
git commit -m "feat: expose localhost API with session, roles, deposits, and reports"
```

## Task 12: Frontend scaffold, typed API client, shell, and global scope switch

**Files:**
- Create: `frontend/package.json`, `frontend/vite.config.ts`, `frontend/tsconfig.json`, `frontend/index.html`, `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/api.ts`, `frontend/src/types.ts`, `frontend/src/format.ts`, `frontend/src/components/AppShell.tsx`, `frontend/src/components/ScopeSwitch.tsx`, `frontend/src/pages/ImportPage.tsx`, `frontend/src/pages/ResultPage.tsx`, `frontend/src/pages/PassiveIncomePage.tsx`, `frontend/src/pages/DepositsPage.tsx`, `frontend/src/pages/SettingsPage.tsx`, `frontend/src/test/setup.ts`, `frontend/src/App.test.tsx`
- Modify: `Dockerfile`, `docker-compose.yml`, `.dockerignore` (frontend build/dev dependencies in image)

**Interfaces:**
- Consumes: Task 11 HTTP API contracts (`/api/status`, `/api/import`, `/api/accounts`, `/api/accounts/roles`, `/api/result`, `/api/result/drilldown`, `/api/passive-income`, `/api/passive-income/drilldown`, `/api/deposits`, `/api/deposits/{id}`, `/api/session/clear`, `/api/config`).
- Produces:
  - `Scope = "portfolio" | "deposits" | "combined"`; `ScopeSwitch({ value, onChange })` renders buttons with exact labels `Портфель`, `Вклады`, `Общее` and `aria-pressed`.
  - `api` object: `status()`, `accounts()`, `importFile(file: File)`, `saveRoles(roles)`, `result(params)`, `resultDrilldown(params)`, `passiveIncome(scope)`, `passiveDrilldown(params)`, `deposits()`, `saveDeposit(id, data)`, `deleteDeposit(id)`, `clearSession()`, `resetConfig()`. All use relative `/api/...`, `cache: "no-store"`, throw `ApiError(message,status)` with server `detail`.
  - `AppShell({ children, page, onPage, loaded, scope, onScope, hasWarnings })` with nav tabs `Импорт`, `Результат`, `Пассивный доход`, `Вклады`, `Настройки`.
  - `App` owns `status`, `scope`, `page`; loads status on mount; passes `scope`/`onScopeChange`/`onReload` props to pages. Pages in this task are minimal placeholders with headings only; Tasks 13/14 replace internals without changing props.

- [ ] **Step 1: Write the failing test**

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

Also test `ApiError` surfaces server detail, `formatMoney("1234.50")` renders `1 234,50 ₽` (non-breaking/regular space tolerated), `formatPercent` handles null as `—`, setup loads `@testing-library/jest-dom`; `npm run build` succeeds with no external URLs in built assets (test/grep in task 15).

Add the `frontend-builder` stage (`node:22-bookworm-slim`, `npm ci`, `npm run build`) and copy `dist` into runtime `/app/frontend/dist`; in `dev`, run `npm --prefix frontend ci` so dependencies live in the image; add named volume `frontend_node_modules:/app/frontend/node_modules` to `dev` so the bind mount does not hide installed modules. Generate the lockfile without host Node: `docker run --rm -v "$PWD/frontend:/work" -w /work node:22-bookworm-slim npm install --package-lock-only`; commit `frontend/package-lock.json`.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose build dev && docker compose run --rm dev npm --prefix frontend test -- --run src/App.test.tsx`
Expected: image builds with npm dependencies; test FAILS (files missing).

- [ ] **Step 3: Implement scaffold, API client, types, shell, ScopeSwitch, App**

`package.json`: dependencies `react`, `react-dom`, `recharts`; devDependencies `vite`, `@vitejs/plugin-react`, `typescript`, `vitest`, `jsdom`, `@testing-library/react`, `@testing-library/jest-dom`, `@testing-library/user-event`; scripts `dev`, `build` (`tsc -b && vite build`), `test` (`vitest`). All installs happen via `docker compose build dev`; never run `npm install` on the host and never commit `node_modules`. `vite.config.ts`: react plugin, server host `0.0.0.0`, proxy `/api` → `http://127.0.0.1:8000`, build `outDir: "dist"`, test `environment: "jsdom"`, `setupFiles: "./src/test/setup.ts"`. No CDN links in `index.html`. `api.ts` small fetch wrapper checks `response.ok`, parses JSON, rethrows `ApiError`; `importFile` uses `FormData` field `"file"`. `types.ts` mirrors Task 11 DTOs with money fields typed `string`, `xirr: number | null`. `App.tsx`: initial status load via `api.status()`; loading/error states with readable Russian messages; page default `"import"` when not loaded, otherwise preserve selected page; scope state default `"portfolio"`; render `AppShell` with appropriate page (placeholder headings now). `ScopeSwitch` uses a three-button segmented control with `aria-pressed`; labels immutable. `AppShell` renders nav items as `role="tab"` with `aria-selected` (avoiding duplicate accessible names with the scope buttons) and, when loaded and page is `result`/`passive`, renders `ScopeSwitch`. Pages accept `{ scope, onScopeChange, reload }` and placeholders simply display title.

- [ ] **Step 4: Run test and runtime build to verify it passes**

Run:
```bash
docker compose run --rm dev npm --prefix frontend test -- --run src/App.test.tsx
docker compose build app
```
Expected: PASS; runtime image builds with SPA static files baked in; `frontend/node_modules` is not created in the repository working tree.

- [ ] **Step 5: Commit**

```bash
git add Dockerfile docker-compose.yml .dockerignore frontend
git commit -m "feat: scaffold local SPA shell, API client, and report scope switch"
```

## Task 13: Import/account mapping and Result screens

**Files:**
- Create: `frontend/src/components/ImportPanel.tsx`, `frontend/src/components/AccountRoleEditor.tsx`, `frontend/src/components/DecompositionCards.tsx`, `frontend/src/components/DrilldownDrawer.tsx`, `frontend/src/pages/result.test.tsx`
- Modify: `frontend/src/pages/ImportPage.tsx`, `frontend/src/pages/ResultPage.tsx`, `frontend/src/types.ts`, `frontend/src/format.ts`

**Interfaces:**
- Consumes: `api.importFile`, `api.accounts`, `api.saveRoles`, `api.clearSession`, `api.result`, `api.resultDrilldown`, `api.deposits`, `ScopeSwitch` state from `App`.
- Produces: `ImportPage` with drag/drop/select upload, summary, warnings, `AccountRoleEditor`, clear-session action; `ResultPage` with period presets, cards, decomposition, drilldown drawer, positions table, yearly table, deposit list. `ResultPage` API response is assumed to include `yearly: PeriodRow[]` and `yearly` is rendered as period table. `api.deposits()` response shape is `{ as_of, items: DepositRow[] }` where `DepositRow` has `account_id, name, balance, actual_trailing_gross, forecast_12m_gross, params, status`.

- [ ] **Step 1: Write the failing test**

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

Additional tests: import error from `ApiError` displays its message and keeps previous state; upload input accepts `.kmy`; account table shows hint vs selected role and implements all three choices; save failure displays error; result period preset switch (`Всё время`, `Текущий год`, `Произвольный период`) with date validation and API call using custom dates; all nine decomposition labels and component values render; negative/xirr null formatting; positions table shows name/result/share and deposit list appears for `scope="deposits"`/`"combined"`, hidden for `portfolio`; yearly table rows render; drawer closes.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose run --rm dev npm --prefix frontend test -- --run src/pages/result.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement Import and Result UI**

`ImportPage`: file input + drop zone calls `api.importFile`; show loading/error; on success show counts formatted with `Intl.NumberFormat("ru-RU")`, `data_min`–`data_max`, base currency, action counts, warnings with warning styling; call `onReload`; render `AccountRoleEditor` from `api.accounts()`; `AccountRoleEditor` maintains draft roles initialized from accounts, each row labeled `Роль счёта <id>`, options `Портфель`, `Вклады`, `Прочее`, displays auto-hint, saves via `api.saveRoles(draft)` and shows warnings/result. Clear session button calls `api.clearSession`, then `onReload` and shows confirmation; no window alerts except optional confirm.

`ResultPage`: period controls default `preset="all"`, buttons `Всё время`, `Текущий год`, `Произвольный период`; custom reveals date inputs `С`/`По`, only fetch valid start<=end. Fetch on mount and on scope/preset/date changes, with stale-request guard; show loading skeleton/text and error. Cards: `Стоимость на конец`, `Внешние потоки` (C/W), `Абсолютный результат`, `XIRR` (format percent; null `—`). `DecompositionCards` renders each component button with Russian label, signed money, and `aria-label` containing label; click opens `DrilldownDrawer` fetching `api.resultDrilldown({ scope, preset, start, end, component, entity_id? })`; drawer is a `<dialog>`/side panel with header, warning if residual, rows showing date, account, entity/paper, operation type, quantity, price, amount, fee, tax, source tx id, and total; close button. Positions table title `Кто дал/отнял` with entity name/type, result, dividends/interest, change, share formatted; yearly table title `По годам` with streams/result/XIRR; if scope is `deposits` or `combined`, fetch `api.deposits()` and render `Вклады` list with balance and actual trailing interest separately from result; hide on portfolio. Display result warnings above cards. Never show forecast in Result screen.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker compose run --rm dev npm --prefix frontend test -- --run src/pages/result.test.tsx`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "feat: build import/mapping and result screens with drilldowns"
```

## Task 14: Passive income, Deposits, and Settings screens

**Files:**
- Create: `frontend/src/components/MonthlyBars.tsx`, `frontend/src/components/EventCalendar.tsx`, `frontend/src/components/DepositEditor.tsx`, `frontend/src/pages/passive-deposits-settings.test.tsx`
- Modify: `frontend/src/pages/PassiveIncomePage.tsx`, `frontend/src/pages/DepositsPage.tsx`, `frontend/src/pages/SettingsPage.tsx`, `frontend/src/types.ts`

**Interfaces:**
- Consumes: `api.passiveIncome`, `api.passiveDrilldown`, `api.deposits`, `api.saveDeposit`, `api.deleteDeposit`, `api.accounts`, `api.saveRoles`, `api.clearSession`, `api.resetConfig`, shared `Scope` from `App`.
- Produces:
  - `PassiveIncomePage({ scope, onScopeChange, reload })`: renders fact gross/net/tax/breakdown cards, average month, forecast gross card clearly marked `оценка`; `MonthlyBars({ facts, forecast })` plots two non-stacked series (no forecast inside facts); fact breakdown buttons (`Дивиденды`, `Купоны`, `Проценты по вкладам`) open `DrilldownDrawer` via `api.passiveDrilldown({ scope, start: fact_window_start, end: as_of, kind })`; `EventCalendar({ events })`; items table with frequency, last payment, yield on cost, next date/amount, status labels (`estimate_by_history` → `Оценка по истории`, `no_history` → `Нет данных`, `no_params` → `Нет параметров`, `matured` → `Срок истёк`). Fetch on scope change.
  - `DepositsPage({ scope, onScopeChange, reload })`: list of `DepositRow` with balance, params, days to end, actual trailing interest, forecast 12m; add/edit `DepositEditor({ accountId, value, onSubmit, onCancel })`; delete params. Empty state `Нет вкладов — отметьте счёт как «Вклад» в настройках`. After save/delete refresh via `api.deposits` and `reload`.
  - `SettingsPage({ reload })`: reuses `AccountRoleEditor`, shows privacy note and destructive actions `Очистить сессию` (`api.clearSession`) and `Сбросить настройки` (`api.resetConfig`) with `window.confirm`; after success calls `reload`.

- [ ] **Step 1: Write the failing test**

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

Additional tests: scope switch triggers new `api.passiveIncome` call; no-history/no-params/matured statuses and empty deposit list render; calibration `yield_on_cost` shows percent or `—`; calendar sorted with date/type/entity/amount/`Оценка` and empty calendar message; deposit form requires rate/start/end and end>start, frequency options `Ежемесячно`, `Ежеквартально`, `Раз в полгода`, `В конце срока`, capitalization checkbox, note; delete calls `api.deleteDeposit` after confirm; Settings clear session/reset settings call APIs, handle cancellation, show privacy text, and reset reloads; all screens show API error messages without crashing.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose run --rm dev npm --prefix frontend test -- --run src/pages/passive-deposits-settings.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement Passive/Deposits/Settings UI**

`MonthlyBars`: use Recharts `ResponsiveContainer`, `BarChart`, two `Bar` series `fact` and `forecast` with distinct colors, never stacked, x-axis month labels, tooltip, legend labels `Факт` and `Прогноз (оценка)`; render accessible table/list of monthly rows with `data-status` and labels as fallback. `EventCalendar`: table sorted by date, type labels (`Дивиденд`, `Купон`, `Проценты по вкладу`, `Окончание вклада`), source and status `Оценка`. Passive facts cards: gross primary, net/tax adjacent; fact breakdown from `facts.dividends_gross`, `facts.coupons_gross`, `facts.deposit_interest_gross` (only nonzero or all three buttons; clicking calls drilldown with matching kind); average month = gross/12. Forecast card/table clearly tagged `оценка` and never added to fact cards. Items table uses `PassiveItemRow`, shows `yield_on_cost` via `formatPercent`, `status` label, and latest payment. `DepositEditor` controlled form validates client-side and normalizes empty note to `""`; frequency values exactly `"monthly"|"quarterly"|"semiannual"|"end"`. `DepositsPage` computes `days_to_end` from `as_of`/params or uses API value; actual and forecast amounts labeled separately, status badges. `SettingsPage` reuses `AccountRoleEditor`, shows `config.json` 0600 privacy note, and confirms destructive actions.

- [ ] **Step 4: Run test to verify it passes**

Run: `docker compose run --rm dev npm --prefix frontend test -- --run src/pages/passive-deposits-settings.test.tsx`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src
git commit -m "feat: add passive income, deposits, and settings screens"
```

## Task 15: End-to-end acceptance tests, real-file checker, and documentation

**Files:**
- Create: `backend/tests/test_acceptance.py`, `scripts/import_check.py`, `README.md`, `.gitignore`
- Modify: `backend/app/api.py` / `backend/app/result_engine.py` if needed for empty-file guards; `docker-compose.yml` (healthcheck); `pyproject.toml` if adding a script entry
- Add generated `frontend/package-lock.json` (committed); no host `node_modules` or `.venv`

**Interfaces:**
- Consumes: all prior tasks.
- Produces: `scripts/import_check.py <path-to-kmy>` prints a safe summary (format, base currency, data range, counts, action counts, role counts, portfolio result if computable, warnings) without writing files or logging secrets; `README.md` run/test/privacy/limitations instructions; end-to-end acceptance tests.

- [ ] **Step 1: Write the failing test**

```python
def test_end_to_end_import_result_passive_params_privacy(tmp_path, acceptance_kmy_bytes):
    before = hashlib.sha256(acceptance_kmy_bytes).hexdigest()
    app = create_app(AppState(config_path=tmp_path / "config.json"))
    c = TestClient(app)
    r = c.post("/api/import", files={"file": ("a.kmy", acceptance_kmy_bytes, "application/xml")})
    assert r.status_code == 200 and r.json()["base_currency"] == "RUB"
    assert hashlib.sha256(acceptance_kmy_bytes).hexdigest() == before  # input never changed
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

Also test a minimal empty/zero-transaction file and a fixture with no deposits/no dividends returns valid empty result/passive responses without 500; test config survives session clear but not `DELETE /api/config`.

- [ ] **Step 2: Run test to verify it fails**

Run: `docker compose run --rm dev pytest backend/tests/test_acceptance.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement acceptance guard, CLI checker, and README**

Add empty-file guard where needed: if parsed file has no transactions/dates, import still succeeds with warnings; result/passive endpoints return empty structures with readable warnings and `null` figures rather than crashing (keep 409 only for no session imported). `scripts/import_check.py` builds `SessionStore`/report and role hints, prints `format`, `base_currency`, period, counts, action counts, role counts, warning lines, and portfolio result components (`—` if incomplete); never writes decoded bytes/config. Add a Compose `healthcheck` for `app` using Python `urllib` against `http://127.0.0.1:8000/api/status` (no `curl` dependency in runtime image).

README documents Docker-only setup and commands (`docker compose build`, `docker compose up -d app`, tests via `docker compose run --rm dev ...`, checker via `docker compose run --rm -v "$(realpath <file>):/input.kmy:ro" dev python scripts/import_check.py /input.kmy`), first-version exclusions, privacy guarantees (published only on `127.0.0.1:8000`, config only `/data/config.json` 0600 in named volume, no network/CDN in runtime), manual real-file verification (decrypt via `gpg` inside container if key available or upload already decrypted `.kmy`; verify source checksum; compare 320 accounts / 87 securities / 32 791 transactions / 68 305 splits / RUB on the known sample), and the rule that no host Python/Node install is needed. `.gitignore` excludes `.venv/`, `__pycache__/`, `.pytest_cache/`, `node_modules/`, `frontend/node_modules/`, `frontend/dist/`, `config.json`, `data/`, `.env`.

- [ ] **Step 4: Run all verification inside Docker**

Run:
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
Expected: full backend and frontend test suites pass inside containers; SPA build succeeds; `curl` returns JSON status; `docker compose port app 8000` starts with `127.0.0.1:`; config saved in the named volume with mode `600` and survives container replacement; host repo contains no `node_modules`/`.venv`; inspecting built JS shows no external URLs (only `www.w3.org` SVG namespace allowed; no CDN/Google Fonts/unpkg); `git status --short` shows only intended files.

- [ ] **Step 5: Commit**

```bash
git add backend/tests/test_acceptance.py scripts/import_check.py README.md .gitignore docker-compose.yml frontend/package-lock.json
git commit -m "test: add end-to-end acceptance checks and Docker usage docs"
```
