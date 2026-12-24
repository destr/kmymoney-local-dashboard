"""FastAPI state, routes, error handling, and static SPA serving."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from fractions import Fraction
import os
from pathlib import Path
import threading
from typing import Any

from fastapi import APIRouter, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.formparsers import MultiPartParser

from backend.app.config_store import ConfigStore
from backend.app.gpg_decrypt import KmyDecryptError, MAX_KMY_BYTES
from backend.app.importer import ImportService
from backend.app.kmy_xml import KmyParseError
from backend.app.ledger import EMPTY_DATA_ANCHOR, calculate_ledger
from backend.app.models import (
    AccountRole,
    AppConfig,
    DepositParams,
    ImportReport,
    PassiveItemRow,
    RawFile,
    RoleResolution,
)
from backend.app.passive_income import PassiveIncomeEngine
from backend.app.price_book import PriceBook
from backend.app.result_engine import ResultEngine, resolve_period
from backend.app.roles import default_role_hints, resolve_roles
from backend.app.schemas import (
    AccountsResponse,
    ConfigResetResponse,
    DepositItemResponse,
    DepositParamsRequest,
    DepositsResponse,
    DrilldownResponse,
    ImportReportResponse,
    OkResponse,
    PassiveIncomeResponse,
    ResultResponse,
    RolesUpdateRequest,
    RolesUpdateResponse,
    StatusResponse,
    serialize_deposit_item,
    serialize_drilldown,
    serialize_import_report,
    serialize_passive_report,
    serialize_result,
)
from backend.app.session_store import SessionStore

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
MULTIPART_SPOOL_MAX_SIZE = MAX_KMY_BYTES + 1024 * 1024
_DEPOSIT_PAYMENTS_PER_YEAR = {
    "monthly": 12,
    "quarterly": 4,
    "semiannual": 2,
    "end": 1,
}
_CATEGORY_TYPES = frozenset({"12", "13"})
_SCOPES = frozenset({"portfolio", "deposits", "combined"})
_PRESETS = frozenset({"all", "current_year", "custom"})
_VALID_ROLES = frozenset(role.value for role in AccountRole)


def _configure_multipart_spool() -> None:
    """Keep accepted uploads in memory instead of spooling XML to disk."""
    if MultiPartParser.spool_max_size < MULTIPART_SPOOL_MAX_SIZE:
        MultiPartParser.spool_max_size = MULTIPART_SPOOL_MAX_SIZE


_configure_multipart_spool()
_IMPORT_ERROR = (
    "Не удалось импортировать файл. Проверьте, что это корректный файл "
    "KMyMoney (.kmy), или загрузите уже расшифрованный .kmy."
)
_MISSING_FILE_ERROR = "Файл не передан. Выберите файл .kmy."
_TOO_LARGE_ERROR = (
    "Файл слишком большой: максимальный размер — 128 МиБ. "
    "Загрузите файл .kmy меньшего размера."
)


class StateError(Exception):
    """Base error translated to a safe HTTP error response."""

    status_code = 400

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class SessionNotLoadedError(StateError):
    status_code = 409


class AccountNotFoundError(StateError):
    status_code = 404


class DepositConflictError(StateError):
    status_code = 409


class AppValidationError(StateError):
    status_code = 422


class ImportTooLargeError(StateError):
    status_code = 413


def _default_config_path() -> Path:
    configured = os.environ.get("KMY_DASHBOARD_CONFIG")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".config" / "kmymoney-local-dashboard" / "config.json"


def _empty_data_anchor(raw: RawFile) -> date:
    opened = [
        account.opened for account in raw.accounts if account.opened is not None
    ]
    return max(opened) if opened else EMPTY_DATA_ANCHOR


class AppState:
    """One active in-memory session plus the persistent private config."""

    def __init__(self, config_path: Path | str | None = None) -> None:
        self.lock = threading.RLock()
        path = Path(config_path) if config_path is not None else _default_config_path()
        self.config_store = ConfigStore(path)
        self.config: AppConfig = self.config_store.load()
        self.store = SessionStore()
        self.raw: RawFile | None = None
        self.report: ImportReport | None = None
        self.price_book: PriceBook | None = None
        self.result_engine: ResultEngine | None = None
        self.passive_engine: PassiveIncomeEngine | None = None
        self.role_resolution: RoleResolution | None = None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _require_loaded(self) -> None:
        if (
            not self.store.is_loaded
            or self.raw is None
            or self.price_book is None
            or self.role_resolution is None
            or self.result_engine is None
            or self.passive_engine is None
            or self.report is None
        ):
            raise SessionNotLoadedError(
                "Данные не загружены. Импортируйте файл .kmy."
            )

    def _ensure_role_resolution(self) -> RoleResolution:
        assert self.raw is not None
        if self.role_resolution is None:
            self.role_resolution = resolve_roles(self.raw, self.config)
        return self.role_resolution

    def _rebuild_engines(self) -> None:
        if self.raw is None or self.price_book is None:
            return
        resolution = self._ensure_role_resolution()
        self.result_engine = ResultEngine(
            self.raw, resolution.roles, self.price_book
        )
        self.passive_engine = PassiveIncomeEngine(
            self.raw, resolution.roles, self.config, self.price_book
        )

    def _rebuild_passive_engine(self) -> None:
        if self.raw is None or self.price_book is None:
            return
        resolution = self._ensure_role_resolution()
        self.passive_engine = PassiveIncomeEngine(
            self.raw, resolution.roles, self.config, self.price_book
        )

    @staticmethod
    def _validate_scope(scope: str) -> str:
        if scope not in _SCOPES:
            raise AppValidationError(f"Unknown scope: {scope!r}")
        return scope

    def _resolve_window(
        self,
        preset: str,
        start: date | None,
        end: date | None,
    ):
        assert self.raw is not None
        if preset not in _PRESETS:
            raise AppValidationError(f"Unknown period preset: {preset!r}")
        if self.raw.data_min is not None and self.raw.data_max is not None:
            data_min, data_max = self.raw.data_min, self.raw.data_max
        elif self.raw.data_max is not None:
            data_max = self.raw.data_max
            data_min = self.raw.data_min or data_max
        elif self.raw.data_min is not None:
            data_min = self.raw.data_min
            data_max = data_min
        else:
            anchor = _empty_data_anchor(self.raw)
            data_min = data_max = anchor
        try:
            return resolve_period(data_min, data_max, preset, start, end)
        except ValueError as exc:
            raise AppValidationError(str(exc)) from None

    @staticmethod
    def _new_config(
        *,
        roles: dict[str, str] | None = None,
        deposits: dict[str, DepositParams] | None = None,
        settings: dict[str, Any] | None = None,
    ) -> AppConfig:
        return AppConfig(
            roles=roles if roles is not None else {},
            deposits=deposits if deposits is not None else {},
            settings=settings if settings is not None else {},
        )

    def _copy_config(
        self,
        *,
        roles: dict[str, str] | None = None,
        deposits: dict[str, DepositParams] | None = None,
        settings: dict[str, Any] | None = None,
    ) -> AppConfig:
        return AppConfig(
            roles=dict(self.config.roles) if roles is None else roles,
            deposits=dict(self.config.deposits) if deposits is None else deposits,
            settings=dict(self.config.settings) if settings is None else settings,
        )

    def _save_config(self, config: AppConfig) -> None:
        try:
            self.config_store.save(config)
        except ValueError as exc:
            raise AppValidationError(str(exc)) from None
        self.config = config

    # ------------------------------------------------------------------
    # Session / import / status
    # ------------------------------------------------------------------

    def import_bytes(self, data: bytes) -> ImportReport:
        with self.lock:
            # Build a fresh store so any failure preserves the previous session.
            store = SessionStore()
            service = ImportService(store)
            report = service.import_bytes(data)
            raw = store.raw_file()
            price_book = PriceBook.from_raw(raw)
            resolution = resolve_roles(raw, self.config)
            result_engine = ResultEngine(raw, resolution.roles, price_book)
            passive_engine = PassiveIncomeEngine(
                raw, resolution.roles, self.config, price_book
            )
            self.store = store
            self.raw = raw
            self.report = report
            self.price_book = price_book
            self.role_resolution = resolution
            self.result_engine = result_engine
            self.passive_engine = passive_engine
            return report

    def status_view(self) -> dict[str, Any]:
        with self.lock:
            if (
                self.raw is None
                or self.report is None
                or not self.store.is_loaded
            ):
                return {
                    "loaded": False,
                    "report": None,
                    "data_min": None,
                    "data_max": None,
                    "base_currency": None,
                }
            report = serialize_import_report(self.report)
            return {
                "loaded": True,
                "report": report,
                "data_min": (
                    self.raw.data_min.isoformat()
                    if self.raw.data_min is not None
                    else None
                ),
                "data_max": (
                    self.raw.data_max.isoformat()
                    if self.raw.data_max is not None
                    else None
                ),
                "base_currency": (
                    self.raw.base_currency or self.report.base_currency or None
                ),
            }

    def clear_session(self) -> dict[str, Any]:
        with self.lock:
            self.store.clear()
            self.raw = None
            self.report = None
            self.price_book = None
            self.role_resolution = None
            self.result_engine = None
            self.passive_engine = None
            return {"ok": True}

    def reset_config(self) -> dict[str, Any]:
        with self.lock:
            self.config_store.reset()
            self.config = self._new_config()
            roles: dict[str, str] = {}
            warnings: list[str] = []
            if self.raw is not None and self.store.is_loaded:
                self.role_resolution = resolve_roles(self.raw, self.config)
                self._rebuild_engines()
                roles = {
                    account.id: self.role_resolution.roles.get(
                        account.id, AccountRole.OTHER
                    ).value
                    for account in self.raw.accounts
                }
                warnings = list(self.role_resolution.warnings)
            else:
                self.role_resolution = None
                self.result_engine = None
                self.passive_engine = None
            return {"ok": True, "roles": roles, "warnings": warnings}

    # ------------------------------------------------------------------
    # Accounts / roles
    # ------------------------------------------------------------------

    def accounts_view(self) -> dict[str, Any]:
        with self.lock:
            self._require_loaded()
            assert self.raw is not None
            resolution = self._ensure_role_resolution()
            hints = default_role_hints(self.raw)
            accounts = [
                {
                    "id": account.id,
                    "name": account.name,
                    "parent_id": account.parent_id,
                    "type_code": account.type_code,
                    "currency": account.currency,
                    "opened": (
                        account.opened.isoformat()
                        if account.opened is not None
                        else None
                    ),
                    "role": resolution.roles.get(
                        account.id, AccountRole.OTHER
                    ).value,
                    "hint": hints.get(account.id, AccountRole.OTHER).value,
                }
                for account in self.raw.accounts
            ]
            return {
                "accounts": accounts,
                "warnings": list(resolution.warnings),
            }

    def set_roles(self, roles: Mapping[str, AccountRole | str]) -> dict[str, Any]:
        with self.lock:
            self._require_loaded()
            assert self.raw is not None
            accounts = {account.id: account for account in self.raw.accounts}
            warnings: list[str] = []
            updated = dict(self.config.roles)
            for account_id, raw_role in roles.items():
                if isinstance(raw_role, AccountRole):
                    role = raw_role.value
                elif isinstance(raw_role, str) and raw_role in _VALID_ROLES:
                    role = raw_role
                else:
                    raise AppValidationError(
                        f"Unknown account role {raw_role!r} for account {account_id!r}"
                    )
                account = accounts.get(account_id)
                if account is None:
                    warnings.append(
                        f"Config role references unknown account "
                        f"{account_id!r}; ignored"
                    )
                    continue
                if account.type_code in _CATEGORY_TYPES and role != "other":
                    warnings.append(
                        f"Category account {account_id!r} cannot have role "
                        f"{role!r}; ignored"
                    )
                    continue
                updated[account_id] = role

            new_config = self._copy_config(roles=updated)
            self._save_config(new_config)
            self.role_resolution = resolve_roles(self.raw, new_config)
            self._rebuild_engines()
            effective = {
                account.id: self.role_resolution.roles.get(
                    account.id, AccountRole.OTHER
                ).value
                for account in self.raw.accounts
            }
            warnings.extend(self.role_resolution.warnings)
            return {"roles": effective, "warnings": warnings}

    # ------------------------------------------------------------------
    # Deposits
    # ------------------------------------------------------------------

    def _deposit_rows(
        self,
        passive_engine: PassiveIncomeEngine,
        config: AppConfig,
    ) -> dict[str, Any]:
        assert (
            self.raw is not None
            and self.price_book is not None
            and self.role_resolution is not None
        )
        report = passive_engine.report("deposits")
        ledger = calculate_ledger(
            self.raw,
            self.role_resolution.roles,
            self.price_book,
            "deposits",
            None,
            report.as_of,
        )
        accounts = {account.id: account for account in self.raw.accounts}
        report_items = {
            item.entity_id: item
            for item in report.items
            if item.entity_type == "deposit"
        }
        deposit_ids = sorted(
            account_id
            for account_id, role in self.role_resolution.roles.items()
            if role == AccountRole.DEPOSIT and account_id in accounts
        )
        for entity_id in report_items:
            if entity_id not in deposit_ids:
                deposit_ids.append(entity_id)
        deposit_ids.sort()
        items = []
        for account_id in deposit_ids:
            account = accounts.get(account_id)
            params = config.deposits.get(account_id)
            item = report_items.get(account_id)
            if item is None:
                if params is None:
                    status = "no_params"
                    payments_per_year = None
                else:
                    status = (
                        "matured"
                        if params.end_date <= report.as_of
                        else "ok"
                    )
                    payments_per_year = _DEPOSIT_PAYMENTS_PER_YEAR.get(
                        params.frequency
                    )
                zero = Fraction(0)
                item = PassiveItemRow(
                    entity_type="deposit",
                    entity_id=account_id,
                    name=account.name if account is not None else account_id,
                    kind="deposit_interest",
                    payments_per_year=payments_per_year,
                    last_payment_date=None,
                    last_payment_gross=None,
                    trailing_gross=zero,
                    trailing_net=zero,
                    trailing_tax=zero,
                    yield_on_cost=None,
                    next_expected_date=None,
                    next_expected_gross=None,
                    forecast_12m_gross=zero,
                    status=status,
                )
            balance = ledger.entity_v_end.get(
                ("deposit", account_id), Fraction(0)
            )
            items.append(serialize_deposit_item(item, balance, params))
        return {"as_of": report.as_of.isoformat(), "items": items}

    def deposits_view(self) -> dict[str, Any]:
        with self.lock:
            self._require_loaded()
            assert self.passive_engine is not None
            return self._deposit_rows(self.passive_engine, self.config)

    def _require_deposit_account(self, account_id: str) -> None:
        assert self.raw is not None
        accounts = {account.id: account for account in self.raw.accounts}
        account = accounts.get(account_id)
        if account is None:
            raise AccountNotFoundError(f"Account {account_id!r} was not found")
        resolution = self._ensure_role_resolution()
        role = resolution.roles.get(account_id, AccountRole.OTHER)
        if role != AccountRole.DEPOSIT:
            raise DepositConflictError(
                f"Account {account_id!r} is not marked as a deposit"
            )

    def save_deposit(
        self, account_id: str, params: DepositParams | DepositParamsRequest
    ) -> dict[str, Any]:
        if isinstance(params, DepositParamsRequest):
            params = params.to_params()
        if not isinstance(params, DepositParams):
            raise AppValidationError("Invalid deposit parameters")
        if not isinstance(params.rate_annual, Fraction) or params.rate_annual <= 0:
            raise AppValidationError("rate_annual must be positive")
        if params.end_date <= params.start_date:
            raise AppValidationError("end_date must be after start_date")
        if params.frequency not in ("monthly", "quarterly", "semiannual", "end"):
            raise AppValidationError("Unknown deposit frequency")
        if not isinstance(params.capitalization, bool):
            raise AppValidationError("capitalization must be boolean")
        if not isinstance(params.note, str):
            raise AppValidationError("note must be a string")

        with self.lock:
            self._require_loaded()
            self._require_deposit_account(account_id)
            assert (
                self.raw is not None
                and self.price_book is not None
                and self.role_resolution is not None
            )
            deposits = dict(self.config.deposits)
            deposits[account_id] = params
            new_config = self._copy_config(deposits=deposits)
            # Build the new engine and validate the resulting item before
            # touching config on disk or in memory.
            new_passive_engine = PassiveIncomeEngine(
                self.raw,
                self.role_resolution.roles,
                new_config,
                self.price_book,
            )
            view = self._deposit_rows(new_passive_engine, new_config)
            item = next(
                (
                    row
                    for row in view["items"]
                    if row["account_id"] == account_id
                ),
                None,
            )
            if item is None:
                raise AccountNotFoundError(
                    f"Account {account_id!r} was not found"
                )
            self._save_config(new_config)
            self.passive_engine = new_passive_engine
            return item

    def delete_deposit(self, account_id: str) -> dict[str, Any]:
        with self.lock:
            self._require_loaded()
            self._require_deposit_account(account_id)
            changed = account_id in self.config.deposits
            if changed or self.config_store.path.exists():
                deposits = dict(self.config.deposits)
                deposits.pop(account_id, None)
                new_config = self._copy_config(deposits=deposits)
                self._save_config(new_config)
                if changed:
                    self._rebuild_passive_engine()
            return {"ok": True}

    # ------------------------------------------------------------------
    # Reports / drill-downs
    # ------------------------------------------------------------------

    def result(
        self,
        scope: str = "portfolio",
        preset: str = "all",
        start: date | None = None,
        end: date | None = None,
    ) -> dict[str, Any]:
        with self.lock:
            self._require_loaded()
            assert (
                self.raw is not None
                and self.result_engine is not None
            )
            scope = self._validate_scope(scope)
            window = self._resolve_window(preset, start, end)
            summary = self.result_engine.compute(scope, window)
            yearly = self.result_engine.yearly(scope, window)
            extra_warnings: list[str] = []
            if self.raw.data_min is None and self.raw.data_max is None:
                extra_warnings.append(
                    "No dated transactions or prices found in file; using "
                    f"anchor date {window.end.isoformat()}"
                )
            return serialize_result(summary, yearly, extra_warnings)

    def result_drilldown(
        self,
        scope: str,
        preset: str,
        component: str,
        start: date | None = None,
        end: date | None = None,
        entity_id: str | None = None,
    ) -> dict[str, Any]:
        with self.lock:
            self._require_loaded()
            assert self.result_engine is not None
            scope = self._validate_scope(scope)
            window = self._resolve_window(preset, start, end)
            try:
                rows = self.result_engine.drilldown(
                    scope, window, component, entity_id
                )
            except ValueError as exc:
                raise AppValidationError(str(exc)) from None
            return serialize_drilldown(rows)

    def passive_income(self, scope: str = "combined") -> dict[str, Any]:
        with self.lock:
            self._require_loaded()
            assert self.passive_engine is not None
            scope = self._validate_scope(scope)
            try:
                report = self.passive_engine.report(scope)
            except ValueError as exc:
                raise AppValidationError(str(exc)) from None
            return serialize_passive_report(report)

    def passive_drilldown(
        self,
        scope: str = "combined",
        start: date | None = None,
        end: date | None = None,
        kind: str | None = None,
        entity_id: str | None = None,
    ) -> dict[str, Any]:
        with self.lock:
            self._require_loaded()
            assert self.passive_engine is not None
            scope = self._validate_scope(scope)
            if start is None or end is None:
                raise AppValidationError(
                    "Passive income drilldown requires both start and end dates"
                )
            if start > end:
                raise AppValidationError(
                    f"Start date {start.isoformat()} is after end date "
                    f"{end.isoformat()}"
                )
            try:
                rows = self.passive_engine.drilldown(
                    scope, start, end, kind, entity_id
                )
            except ValueError as exc:
                raise AppValidationError(str(exc)) from None
            return serialize_drilldown(rows)


def _state_error_handler(request: Request, exc: StateError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code, content={"detail": exc.detail}
    )


async def _validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    if request.url.path == "/api/import":
        return JSONResponse(
            status_code=400, content={"detail": _MISSING_FILE_ERROR}
        )
    return await request_validation_exception_handler(request, exc)


def _install_spa(app: FastAPI, dist: Path) -> None:
    dist = dist.resolve()
    index_file = dist / "index.html"

    @app.api_route(
        "/{full_path:path}",
        methods=["GET", "HEAD"],
        include_in_schema=False,
    )
    def spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (dist / full_path).resolve()
        if candidate != dist and dist not in candidate.parents:
            raise HTTPException(status_code=404, detail="Not Found")
        if candidate.is_file():
            return FileResponse(candidate)
        if full_path.startswith("assets/"):
            raise HTTPException(status_code=404, detail="Not Found")
        return FileResponse(index_file)


def create_app(
    state: AppState | None = None,
    *,
    static_dir: Path | str | None = None,
) -> FastAPI:
    app_state = state if state is not None else AppState()
    _configure_multipart_spool()
    app = FastAPI(
        title="KMyMoney Local Dashboard",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.app_state = app_state
    app.add_exception_handler(StateError, _state_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)

    router = APIRouter(prefix="/api")

    @router.post("/import", response_model=ImportReportResponse)
    async def import_file(file: UploadFile | None = File(default=None)):
        if file is None:
            raise HTTPException(status_code=400, detail=_MISSING_FILE_ERROR)
        try:
            if file.size is not None and file.size > MAX_KMY_BYTES:
                raise HTTPException(
                    status_code=413, detail=_TOO_LARGE_ERROR
                )
            payload = bytearray()
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                payload.extend(chunk)
                if len(payload) > MAX_KMY_BYTES:
                    raise HTTPException(
                        status_code=413, detail=_TOO_LARGE_ERROR
                    )
        finally:
            await file.close()
        try:
            report = await run_in_threadpool(
                app_state.import_bytes, bytes(payload)
            )
        except (KmyDecryptError, KmyParseError):
            raise HTTPException(status_code=400, detail=_IMPORT_ERROR) from None
        return serialize_import_report(report)

    @router.get("/status", response_model=StatusResponse)
    def status():
        return app_state.status_view()

    @router.get("/accounts", response_model=AccountsResponse)
    def accounts():
        return app_state.accounts_view()

    @router.put("/accounts/roles", response_model=RolesUpdateResponse)
    def update_roles(body: RolesUpdateRequest):
        return app_state.set_roles(body.roles)

    @router.get("/deposits", response_model=DepositsResponse)
    def deposits():
        return app_state.deposits_view()

    @router.put(
        "/deposits/{account_id}", response_model=DepositItemResponse
    )
    def update_deposit(account_id: str, body: DepositParamsRequest):
        return app_state.save_deposit(account_id, body.to_params())

    @router.delete("/deposits/{account_id}", response_model=OkResponse)
    def remove_deposit(account_id: str):
        return app_state.delete_deposit(account_id)

    @router.get("/result", response_model=ResultResponse)
    def result(
        scope: str = "portfolio",
        preset: str = "all",
        start: date | None = None,
        end: date | None = None,
    ):
        return app_state.result(scope, preset, start, end)

    @router.get("/result/drilldown", response_model=DrilldownResponse)
    def result_drilldown(
        component: str,
        scope: str = "portfolio",
        preset: str = "all",
        start: date | None = None,
        end: date | None = None,
        entity_id: str | None = None,
    ):
        return app_state.result_drilldown(
            scope, preset, component, start, end, entity_id
        )

    @router.get("/passive-income", response_model=PassiveIncomeResponse)
    def passive_income(scope: str = "combined"):
        return app_state.passive_income(scope)

    @router.get(
        "/passive-income/drilldown", response_model=DrilldownResponse
    )
    def passive_drilldown(
        start: date,
        end: date,
        scope: str = "combined",
        kind: str | None = None,
        entity_id: str | None = None,
    ):
        return app_state.passive_drilldown(
            scope, start, end, kind, entity_id
        )

    @router.post("/session/clear", response_model=OkResponse)
    def clear_session():
        return app_state.clear_session()

    @router.delete("/config", response_model=ConfigResetResponse)
    def reset_config():
        return app_state.reset_config()

    app.include_router(router)

    @app.middleware("http")
    async def cache_control_middleware(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path == "/api" or path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    dist = (
        Path(static_dir)
        if static_dir is not None
        else FRONTEND_DIST
    )
    if dist.is_dir() and (dist / "index.html").is_file():
        _install_spa(app, dist)

    return app


__all__ = [
    "AppState",
    "AppValidationError",
    "AccountNotFoundError",
    "DepositConflictError",
    "SessionNotLoadedError",
    "StateError",
    "create_app",
]
