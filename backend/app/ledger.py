"""FIFO ledger, valuation snapshots, income decomposition and external flows."""

from __future__ import annotations

from collections.abc import Mapping
import copy
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from backend.app.classifier import classify_category, classify_transaction
from backend.app.models import (
    AccountRole,
    ComponentRow,
    FlowRow,
    LEDGER_COMPONENT_KEYS,
    LedgerResult,
    RawAccount,
    RawFile,
    RawSplit,
    RawTransaction,
    ScopeMode,
    TxClassification,
    TxKind,
)
from backend.app.price_book import PriceBook
from backend.app.roles import scope_accounts

_SECURITY_ACCOUNT_TYPE = "15"
_DEPOSIT_ACCOUNT_TYPE = "2"
EMPTY_DATA_ANCHOR = date(1970, 1, 1)

_CONSOLIDATION_MARKERS = (
    "split",
    "консолидат",
    "обратн",
    "consolid",
    "reverse",
)


@dataclass
class _SecurityLot:
    account_id: str
    security_id: str
    qty: Fraction
    price_ccy: Fraction
    fx_buy: Fraction
    date: date
    tx_id: str


@dataclass
class _CashLot:
    account_id: str
    currency: str
    qty: Fraction
    fx_buy: Fraction
    date: date
    tx_id: str


@dataclass
class _BoundaryCapture:
    date: date
    security_lots: dict
    cash_lots: dict
    contributions: Fraction
    withdrawals: Fraction
    external_flows: list[FlowRow]
    components: dict[str, Fraction]
    deposit_principal: dict[str, Fraction]


def _role_value(role: object) -> str | None:
    if isinstance(role, AccountRole):
        return role.value
    if isinstance(role, str):
        return role
    return None


def _asset_entity_type(
    account: RawAccount | None, roles: Mapping[str, AccountRole | str]
) -> str:
    if account is None:
        return "account"
    role = _role_value(roles.get(account.id))
    if account.type_code == _DEPOSIT_ACCOUNT_TYPE or role == AccountRole.DEPOSIT.value:
        return "deposit"
    return "account"


def _kind_operation_label(kind: TxKind) -> str:
    return {
        TxKind.BUY: "Buy",
        TxKind.SELL: "Sell",
        TxKind.DIVIDEND: "Dividend",
        TxKind.COUPON: "IntIncome",
        TxKind.DEPOSIT_INTEREST: "DepositInterest",
        TxKind.TRANSFER: "Transfer",
        TxKind.CORPORATE_SPLIT: "Split",
        TxKind.CORPORATE_ADD: "Add",
        TxKind.OTHER_INCOME: "OtherIncome",
        TxKind.FEE: "Fee",
        TxKind.TAX: "Tax",
        TxKind.UNKNOWN: "Unknown",
    }[kind]


def _calculate_ledger_core(
    raw: RawFile,
    roles: Mapping[str, AccountRole | str],
    price_book: PriceBook,
    scope: ScopeMode,
    capture_dates: list[date],
    final_end: date,
):
    """Run a single chronological sweep and return a per-window ledger builder.

    ``capture_dates`` are the boundary dates whose FIFO lots and cumulative flow
    state must be snapshotted during the sweep.  The returned ``derive`` callable
    builds a :class:`LedgerResult` for any ``(start_exclusive, end)`` window whose
    boundaries are both in ``capture_dates`` (or ``start_exclusive is None``).
    """
    accounts = {account.id: account for account in raw.accounts}
    securities = {security.id: security for security in raw.securities}
    base_currency = raw.base_currency

    scope_ids = scope_accounts(roles, scope)
    scope_assets = frozenset(
        account_id
        for account_id in scope_ids
        if account_id in accounts
        and classify_category(accounts[account_id]) == "asset"
    )

    def _security_id_for_account(account: RawAccount) -> str:
        security_id = account.currency
        if security_id in securities:
            return security_id
        # Some hand-made/simple files put the security ID in the account name
        # while keeping the trading currency in ACCOUNT@currency.
        matches = [
            known_id
            for known_id in securities
            if known_id and (known_id in account.name or known_id in account.id)
        ]
        if len(matches) == 1:
            return matches[0]
        return security_id

    cumulative_components: dict[str, Fraction] = {
        key: Fraction(0) for key in LEDGER_COMPONENT_KEYS
    }
    all_rows: dict[str, list[ComponentRow]] = {
        key: [] for key in LEDGER_COMPONENT_KEYS
    }
    warnings: list[str] = []
    warned: set[str] = set()

    def warn(message: str) -> None:
        if message not in warned:
            warned.add(message)
            warnings.append(message)

    all_external_flows: list[FlowRow] = []
    cumulative_contributions = Fraction(0)
    cumulative_withdrawals = Fraction(0)
    unavailable_dates: list[date] = []
    has_undated = False

    def mark_unavailable(on_date: date) -> None:
        unavailable_dates.append(on_date)

    security_lots: dict[tuple[str, str], list[_SecurityLot]] = {}
    cash_lots: dict[tuple[str, str], list[_CashLot]] = {}
    deposit_principal_totals: dict[str, Fraction] = {
        account_id: Fraction(0)
        for account_id in scope_ids
        if account_id in accounts and _is_deposit_account(accounts[account_id], roles)
    }

    def _split_action_kind(split: RawSplit) -> TxKind | None:
        action = split.action.strip().casefold()
        return {
            "buy": TxKind.BUY,
            "sell": TxKind.SELL,
            "split": TxKind.CORPORATE_SPLIT,
            "add": TxKind.CORPORATE_ADD,
        }.get(action)

    def _resolve_entity(
        tx: RawTransaction, classification: TxClassification
    ) -> tuple[str, str, str]:
        kind = classification.kind
        if kind is TxKind.DEPOSIT_INTEREST:
            deposit_split = next(
                (
                    split
                    for split in tx.splits
                    if split.account_id in scope_assets
                    and _asset_entity_type(accounts.get(split.account_id), roles)
                    == "deposit"
                ),
                None,
            )
            if deposit_split is None:
                deposit_split = next(
                    (split for split in tx.splits if split.account_id in scope_assets),
                    None,
                )
            if deposit_split is not None:
                account_id = deposit_split.account_id
                return "deposit", account_id, account_id

        if classification.security_id is not None:
            security_splits = [
                (split, account, _security_id_for_account(account))
                for split in tx.splits
                if (account := accounts.get(split.account_id)) is not None
                and account.type_code == _SECURITY_ACCOUNT_TYPE
            ]
            chosen = next(
                (
                    item
                    for item in security_splits
                    if item[2] == classification.security_id
                    or item[1].currency == classification.security_id
                ),
                security_splits[0] if security_splits else None,
            )
            if chosen is not None:
                split, account, resolved_id = chosen
                return "security", resolved_id, split.account_id

        first = next(
            (split for split in tx.splits if split.account_id in scope_assets), None
        )
        if first is None:
            return "account", "", ""
        account = accounts.get(first.account_id)
        return (
            _asset_entity_type(account, roles),
            first.account_id,
            first.account_id,
        )

    def _apply_cash_delta(
        account_id: str,
        currency: str,
        delta: Fraction,
        fx_now: Fraction,
        on_date: date,
        tx_id: str,
        kind: TxKind,
    ) -> None:
        account = accounts.get(account_id)
        account_name = account.name if account is not None else account_id
        entity_type = _asset_entity_type(account, roles)
        operation = _kind_operation_label(kind)
        lots = cash_lots.setdefault((account_id, currency), [])

        if delta > 0:
            remaining = delta
            for lot in list(lots):
                if remaining <= 0:
                    break
                if lot.qty >= 0:
                    continue
                take = min(-lot.qty, remaining)
                fx_piece = take * (lot.fx_buy - fx_now)
                lot.qty += take
                remaining -= take
                if fx_piece != 0:
                    cumulative_components["fx_effect"] += fx_piece
                    all_rows["fx_effect"].append(
                        ComponentRow(
                            date=on_date,
                            tx_id=tx_id,
                            account_id=account_id,
                            entity_type=entity_type,
                            entity_id=account_id,
                            operation_type=operation,
                            label=(
                                f"FX on {currency} inflow in account {account_id} "
                                f"({account_name})"
                            ),
                            amount=fx_piece,
                            shares=take,
                            price=fx_now,
                        )
                    )
            if remaining > 0:
                lots.append(
                    _CashLot(
                        account_id=account_id,
                        currency=currency,
                        qty=remaining,
                        fx_buy=fx_now,
                        date=on_date,
                        tx_id=tx_id,
                    )
                )
            lots[:] = [lot for lot in lots if lot.qty != 0]
        elif delta < 0:
            remaining = -delta
            for lot in list(lots):
                if remaining <= 0:
                    break
                if lot.qty <= 0:
                    continue
                take = min(lot.qty, remaining)
                fx_piece = take * (fx_now - lot.fx_buy)
                lot.qty -= take
                remaining -= take
                if fx_piece != 0:
                    cumulative_components["fx_effect"] += fx_piece
                    all_rows["fx_effect"].append(
                        ComponentRow(
                            date=on_date,
                            tx_id=tx_id,
                            account_id=account_id,
                            entity_type=entity_type,
                            entity_id=account_id,
                            operation_type=operation,
                            label=(
                                f"FX on {currency} outflow in account {account_id} "
                                f"({account_name})"
                            ),
                            amount=fx_piece,
                            shares=take,
                            price=fx_now,
                        )
                    )
            if remaining > 0:
                lots.append(
                    _CashLot(
                        account_id=account_id,
                        currency=currency,
                        qty=-remaining,
                        fx_buy=fx_now,
                        date=on_date,
                        tx_id=tx_id,
                    )
                )
            lots[:] = [lot for lot in lots if lot.qty != 0]

    def _trade_fx(security_id: str, on_date: date, context: str) -> Fraction | None:
        security = securities.get(security_id)
        trading = (
            security.trading_currency
            if security is not None and security.trading_currency
            else base_currency
        )
        if not trading:
            trading = base_currency
        quote = price_book.fx_quote(trading, on_date)
        if quote is None or quote.value == 0:
            warn(
                f"No FX rate for {trading} on {on_date.isoformat()} for security "
                f"{security_id} ({context}); skipped"
            )
            mark_unavailable(on_date)
            return None
        return quote.value

    def _process_security_split(
        split: RawSplit,
        tx: RawTransaction,
        tx_date: date,
        fxtx: Fraction,
        kind: TxKind,
    ) -> None:
        account = accounts.get(split.account_id)
        if account is None:
            return
        security_id = _security_id_for_account(account)
        account_name = account.name
        if not security_id:
            warn(
                f"Security account {account.id} ({account_name}) has no security "
                f"currency in transaction {tx.id}; skipped"
            )
            mark_unavailable(tx_date)
            return
        key = (account.id, security_id)

        if kind is TxKind.BUY:
            qty = split.shares
            if qty <= 0:
                warn(
                    f"Buy in transaction {tx.id} for security {security_id} in "
                    f"account {account.id} ({account_name}) has non-positive shares; skipped"
                )
                mark_unavailable(tx_date)
                return
            fx_buy = _trade_fx(
                security_id, tx_date, f"account {account.id} ({account_name}), transaction {tx.id}"
            )
            if fx_buy is None:
                return
            cost_base = split.value * fxtx
            price_ccy = cost_base / (qty * fx_buy)
            security_lots.setdefault(key, []).append(
                _SecurityLot(
                    account_id=account.id,
                    security_id=security_id,
                    qty=qty,
                    price_ccy=price_ccy,
                    fx_buy=fx_buy,
                    date=tx_date,
                    tx_id=tx.id,
                )
            )
            return

        if kind is TxKind.SELL:
            qty_sold = abs(split.shares)
            if qty_sold == 0:
                warn(
                    f"Sell in transaction {tx.id} for security {security_id} in "
                    f"account {account.id} ({account_name}) has zero shares; skipped"
                )
                mark_unavailable(tx_date)
                return
            fx_sell = _trade_fx(
                security_id, tx_date, f"account {account.id} ({account_name}), transaction {tx.id}"
            )
            if fx_sell is None:
                return
            proceeds_base = -split.value * fxtx
            price_sell = proceeds_base / (qty_sold * fx_sell)
            lots = security_lots.setdefault(key, [])
            if not lots:
                warn(
                    f"No FIFO lots for sale of {security_id} in account {account.id} "
                    f"({account_name}) on {tx_date.isoformat()} (transaction {tx.id})"
                )
                mark_unavailable(tx_date)
                return
            remaining = qty_sold
            for lot in list(lots):
                if remaining <= 0:
                    break
                if lot.qty <= 0:
                    continue
                take = min(lot.qty, remaining)
                lot.qty -= take
                remaining -= take
                realized_price = take * (price_sell - lot.price_ccy) * lot.fx_buy
                fx_piece = take * price_sell * (fx_sell - lot.fx_buy)
                cumulative_components["realized_pnl"] += realized_price
                if realized_price != 0:
                    all_rows["realized_pnl"].append(
                        ComponentRow(
                            date=tx_date,
                            tx_id=tx.id,
                            account_id=account.id,
                            entity_type="security",
                            entity_id=security_id,
                            operation_type="Sell",
                            label=(
                                f"Sell {take} of {security_id} from lot {lot.tx_id} "
                                f"in account {account.id} ({account_name})"
                            ),
                            amount=realized_price,
                            shares=take,
                            price=price_sell,
                        )
                    )
                cumulative_components["fx_effect"] += fx_piece
                if fx_piece != 0:
                    all_rows["fx_effect"].append(
                        ComponentRow(
                            date=tx_date,
                            tx_id=tx.id,
                            account_id=account.id,
                            entity_type="security",
                            entity_id=security_id,
                            operation_type="Sell",
                            label=(
                                f"FX on sale of {security_id} from lot {lot.tx_id} "
                                f"in account {account.id} ({account_name})"
                            ),
                            amount=fx_piece,
                            shares=take,
                            price=price_sell,
                        )
                    )
            lots[:] = [lot for lot in lots if lot.qty > 0]
            if remaining > 0:
                warn(
                    f"Sale of {security_id} in account {account.id} ({account_name}) on "
                    f"{tx_date.isoformat()} exceeds available FIFO lots by {remaining}"
                )
                mark_unavailable(tx_date)
            return

        if kind is TxKind.CORPORATE_SPLIT:
            lots = security_lots.setdefault(key, [])
            old_qty = sum((lot.qty for lot in lots), Fraction(0))
            delta = split.shares
            new_qty = old_qty + delta
            if old_qty <= 0 or new_qty <= 0:
                warn(
                    f"Split in transaction {tx.id} for security {security_id} in "
                    f"account {account.id} ({account_name}) cannot change quantity "
                    f"from {old_qty} by {delta}; skipped"
                )
                return
            ratio = new_qty / old_qty
            for lot in lots:
                if lot.qty == 0:
                    continue
                lot.qty *= ratio
                lot.price_ccy /= ratio
            return

        if kind is TxKind.CORPORATE_ADD:
            delta = split.shares
            lots = security_lots.setdefault(key, [])
            old_qty = sum((lot.qty for lot in lots), Fraction(0))
            if delta == 0:
                warn(
                    f"Add in transaction {tx.id} for security {security_id} in "
                    f"account {account.id} ({account_name}) has zero shares; skipped"
                )
                return
            if delta < 0:
                new_qty = old_qty + delta
                if new_qty == 0 and old_qty > 0:
                    for lot in list(lots):
                        if lot.qty <= 0:
                            continue
                        qty = lot.qty
                        realized_price = -qty * lot.price_ccy * lot.fx_buy
                        lot.qty = Fraction(0)
                        cumulative_components["realized_pnl"] += realized_price
                        if realized_price != 0:
                            all_rows["realized_pnl"].append(
                                ComponentRow(
                                    date=tx_date,
                                    tx_id=tx.id,
                                    account_id=account.id,
                                    entity_type="security",
                                    entity_id=security_id,
                                    operation_type="Add",
                                    label=(
                                        f"Write-off of {qty} {security_id} in "
                                        f"account {account.id} ({account_name})"
                                    ),
                                    amount=realized_price,
                                    shares=qty,
                                    price=Fraction(0),
                                )
                            )
                    lots.clear()
                    return
                if new_qty < 0:
                    warn(
                        f"Add in transaction {tx.id} for security {security_id} in "
                        f"account {account.id} ({account_name}) would create a "
                        f"negative position; skipped"
                    )
                    return
                if new_qty < old_qty and old_qty > 0:
                    memo = f"{split.memo} {tx.memo}".casefold()
                    is_consolidation = any(
                        marker in memo for marker in _CONSOLIDATION_MARKERS
                    )
                    if not is_consolidation:
                        warn(
                            f"Ambiguous negative Add for security {security_id} in "
                            f"account {account.id} ({account_name}) on {tx_date.isoformat()}; "
                            f"changing quantity while preserving total cost"
                        )
                    ratio = new_qty / old_qty
                    for lot in lots:
                        if lot.qty == 0:
                            continue
                        lot.qty *= ratio
                        lot.price_ccy /= ratio
                    return
                warn(
                    f"Add in transaction {tx.id} for security {security_id} in "
                    f"account {account.id} ({account_name}) has no position to adjust; skipped"
                )
                return

            # Positive Add.
            fx_buy = _trade_fx(
                security_id,
                tx_date,
                f"account {account.id} ({account_name}), transaction {tx.id}",
            )
            if fx_buy is None:
                return
            if split.value != 0:
                value_base = split.value * fxtx
                price_ccy = value_base / (delta * fx_buy)
                lots.append(
                    _SecurityLot(
                        account_id=account.id,
                        security_id=security_id,
                        qty=delta,
                        price_ccy=price_ccy,
                        fx_buy=fx_buy,
                        date=tx_date,
                        tx_id=tx.id,
                    )
                )
                return
            new_qty = old_qty + delta
            if old_qty > 0 and new_qty > 0:
                warn(
                    f"Ambiguous positive Add for security {security_id} in account "
                    f"{account.id} ({account_name}) on {tx_date.isoformat()}: split value "
                    f"is zero; redistributing quantity while preserving total cost"
                )
                ratio = new_qty / old_qty
                for lot in lots:
                    if lot.qty == 0:
                        continue
                    lot.qty *= ratio
                    lot.price_ccy /= ratio
            else:
                warn(
                    f"Ambiguous positive Add for security {security_id} in account "
                    f"{account.id} ({account_name}) on {tx_date.isoformat()}: split value "
                    f"is zero; creating lot with zero cost"
                )
                lots.append(
                    _SecurityLot(
                        account_id=account.id,
                        security_id=security_id,
                        qty=delta,
                        price_ccy=Fraction(0),
                        fx_buy=fx_buy,
                        date=tx_date,
                        tx_id=tx.id,
                    )
                )
            return

    def process_transaction(tx: RawTransaction, tx_date: date) -> None:
        nonlocal cumulative_contributions, cumulative_withdrawals

        splits = tx.splits
        if not any(split.account_id in scope_assets for split in splits):
            return

        classification = classify_transaction(tx, accounts, roles)
        for message in classification.warnings:
            warn(message)
        kind = classification.kind

        commodity = tx.commodity or base_currency
        fx_tx = price_book.fx_quote(commodity, tx_date)
        if fx_tx is None:
            warn(
                f"No FX rate for {commodity} on {tx_date.isoformat()} "
                f"(transaction {tx.id}); skipped"
            )
            mark_unavailable(tx_date)
            return
        fxtx = fx_tx.value

        outside_asset_sum = Fraction(0)
        has_outside_asset = False
        for split in splits:
            account = accounts.get(split.account_id)
            if (
                account is not None
                and split.account_id not in scope_assets
                and classify_category(account) == "asset"
            ):
                has_outside_asset = True
                outside_asset_sum += split.value * fxtx
        if has_outside_asset:
            # Net value entering the scope is the negative of the value
            # posted to outside asset accounts. Non-asset splits (fees,
            # taxes, income/expense categories) are result components, not
            # part of the external flow itself.
            net_external = -outside_asset_sum
            if net_external > 0:
                cumulative_contributions += net_external
                all_external_flows.append(
                    FlowRow(tx_date, tx.id, net_external, "contribution")
                )
            elif net_external < 0:
                amount = -net_external
                cumulative_withdrawals += amount
                all_external_flows.append(
                    FlowRow(tx_date, tx.id, amount, "withdrawal")
                )

        income_gross = Fraction(0)
        expense_gross = Fraction(0)
        withheld_tax = Fraction(0)
        withheld_fee = Fraction(0)
        for split in splits:
            account = accounts.get(split.account_id)
            if account is None:
                continue
            category = classify_category(account)
            if category == "asset":
                continue
            value_base = split.value * fxtx
            if category == "income":
                income_gross -= value_base
            elif category == "tax":
                withheld_tax += value_base
            elif category == "fee":
                withheld_fee += value_base
            elif category == "expense":
                expense_gross += value_base

        gross = income_gross - expense_gross
        entity_type, entity_id, row_account_id = _resolve_entity(tx, classification)
        operation_label = _kind_operation_label(kind)
        if gross != 0:
            if kind is TxKind.DIVIDEND:
                component, operation = "dividends", "Dividend"
            elif kind is TxKind.COUPON:
                component, operation = "dividends", "IntIncome"
            elif kind is TxKind.DEPOSIT_INTEREST:
                component, operation = "deposit_interest", "DepositInterest"
            else:
                component, operation = "other_income", operation_label
            detail = f": {tx.memo}" if tx.memo else ""
            cumulative_components[component] += gross
            all_rows[component].append(
                ComponentRow(
                    date=tx_date,
                    tx_id=tx.id,
                    account_id=row_account_id,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    operation_type=operation,
                    label=f"{operation} {entity_id}{detail}",
                    amount=gross,
                    tax=withheld_tax,
                    fee=withheld_fee,
                )
            )
        if withheld_tax != 0:
            cumulative_components["taxes"] -= withheld_tax
            all_rows["taxes"].append(
                ComponentRow(
                    date=tx_date,
                    tx_id=tx.id,
                    account_id=row_account_id,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    operation_type="Tax",
                    label=f"Tax {entity_id}",
                    amount=-withheld_tax,
                    tax=withheld_tax,
                )
            )
        if withheld_fee != 0:
            cumulative_components["fees"] -= withheld_fee
            all_rows["fees"].append(
                ComponentRow(
                    date=tx_date,
                    tx_id=tx.id,
                    account_id=row_account_id,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    operation_type="Fee",
                    label=f"Fee {entity_id}",
                    amount=-withheld_fee,
                    fee=withheld_fee,
                )
            )

        # Security lots.
        for split in splits:
            account = accounts.get(split.account_id)
            if (
                account is None
                or split.account_id not in scope_assets
                or account.type_code != _SECURITY_ACCOUNT_TYPE
            ):
                continue
            action_kind = _split_action_kind(split)
            if action_kind is None or action_kind is not kind:
                continue
            _process_security_split(
                split, tx, tx_date, fxtx, action_kind
            )

        # Cash / deposit lots.
        for split in splits:
            account = accounts.get(split.account_id)
            if (
                account is None
                or split.account_id not in scope_assets
                or account.type_code == _SECURITY_ACCOUNT_TYPE
            ):
                continue
            currency = account.currency or base_currency
            if split.shares != 0:
                qty_native = split.shares
            else:
                if split.value == 0:
                    continue
                if not tx.commodity or tx.commodity == currency:
                    qty_native = split.value
                else:
                    fx_account = price_book.fx_quote(currency, tx_date)
                    if fx_account is None or fx_account.value == 0:
                        warn(
                            f"No FX rate for {currency} on {tx_date.isoformat()} in "
                            f"account {account.id} ({account.name}) "
                            f"(transaction {tx.id}); skipped"
                        )
                        mark_unavailable(tx_date)
                        continue
                    qty_native = (split.value * fxtx) / fx_account.value
            if qty_native == 0:
                continue
            fx_account = price_book.fx_quote(currency, tx_date)
            if fx_account is None or fx_account.value == 0:
                warn(
                    f"No FX rate for {currency} on {tx_date.isoformat()} in account "
                    f"{account.id} ({account.name}) (transaction {tx.id}); skipped"
                )
                mark_unavailable(tx_date)
                continue
            if kind is TxKind.TRANSFER and _is_deposit_account(account, roles):
                if split.shares != 0:
                    principal_base = split.shares * fx_account.value
                else:
                    principal_base = split.value * fxtx
                deposit_principal_totals[split.account_id] = (
                    deposit_principal_totals.get(split.account_id, Fraction(0))
                    + principal_base
                )
            _apply_cash_delta(
                account.id,
                currency,
                qty_native,
                fx_account.value,
                tx_date,
                tx.id,
                kind,
            )

    ordered: list[tuple[date, int, RawTransaction]] = []
    for index, tx in enumerate(raw.transactions):
        if tx.post_date is None:
            if any(split.account_id in scope_assets for split in tx.splits):
                warn(f"Transaction {tx.id} has no post date; skipped")
                has_undated = True
            continue
        if tx.post_date > final_end:
            continue
        ordered.append((tx.post_date, index, tx))
    ordered.sort(key=lambda entry: (entry[0], entry[1]))

    capture_dates_sorted = sorted(set(capture_dates))
    captures: dict[date, _BoundaryCapture] = {}
    capture_index = 0

    def capture_now(on_date: date) -> None:
        captures[on_date] = _BoundaryCapture(
            date=on_date,
            security_lots=copy.deepcopy(security_lots),
            cash_lots=copy.deepcopy(cash_lots),
            contributions=cumulative_contributions,
            withdrawals=cumulative_withdrawals,
            external_flows=list(all_external_flows),
            components=dict(cumulative_components),
            deposit_principal=dict(deposit_principal_totals),
        )

    for tx_date, _, tx in ordered:
        while (
            capture_index < len(capture_dates_sorted)
            and capture_dates_sorted[capture_index] < tx_date
        ):
            capture_now(capture_dates_sorted[capture_index])
            capture_index += 1
        process_transaction(tx, tx_date)
    while capture_index < len(capture_dates_sorted):
        capture_now(capture_dates_sorted[capture_index])
        capture_index += 1

    def snapshot(
        security_lot_map: Mapping[tuple[str, str], list[_SecurityLot]],
        cash_lot_map: Mapping[tuple[str, str], list[_CashLot]],
        on_date: date,
        *,
        is_end: bool,
    ) -> tuple[
        Fraction | None,
        Fraction,
        Fraction,
        list[ComponentRow],
        list[ComponentRow],
        bool,
        dict[tuple[str, str], Fraction | None],
    ]:
        total = Fraction(0)
        complete = True
        price_gain = Fraction(0)
        fx_gain = Fraction(0)
        price_rows: list[ComponentRow] = []
        fx_rows: list[ComponentRow] = []
        entity_values: dict[tuple[str, str], Fraction | None] = {}
        unavailable_entities: set[tuple[str, str]] = set()

        def add_entity_value(key: tuple[str, str], value: Fraction) -> None:
            if key in unavailable_entities:
                return
            entity_values[key] = entity_values.get(key, Fraction(0)) + value

        def mark_entity_unavailable(key: tuple[str, str]) -> None:
            unavailable_entities.add(key)
            entity_values[key] = None

        for (account_id, security_id), lots in security_lot_map.items():
            active = [lot for lot in lots if lot.qty != 0]
            if not active:
                continue
            account = accounts.get(account_id)
            account_name = account.name if account is not None else account_id
            entity_key = ("security", security_id)
            security = securities.get(security_id)
            if security is None:
                warn(
                    f"No security metadata for {security_id} in account {account_id} "
                    f"({account_name}) on {on_date.isoformat()}; position is unvalued"
                )
                complete = False
                mark_entity_unavailable(entity_key)
                continue
            price_quote = price_book.security_quote(security, on_date)
            if price_quote is None:
                warn(
                    f"No price for security {security.id} ({security.name}) in account "
                    f"{account_id} ({account_name}) on {on_date.isoformat()}; "
                    f"position is unvalued"
                )
                complete = False
                mark_entity_unavailable(entity_key)
                continue
            trading_currency = security.trading_currency or base_currency
            fx_quote = price_book.fx_quote(trading_currency, on_date)
            if fx_quote is None:
                warn(
                    f"No FX rate for {trading_currency} for security {security.id} "
                    f"({security.name}) in account {account_id} ({account_name}) on "
                    f"{on_date.isoformat()}; position is unvalued"
                )
                complete = False
                mark_entity_unavailable(entity_key)
                continue
            if is_end:
                if price_book.stale(price_quote):
                    warn(
                        f"Stale price for security {security.id} ({security.name}) in "
                        f"account {account_id} ({account_name}): last price on "
                        f"{price_quote.date.isoformat()} (as of "
                        f"{price_book.as_of.isoformat()})"
                    )
                if price_book.stale(fx_quote):
                    warn(
                        f"Stale FX rate for {trading_currency}: last rate on "
                        f"{fx_quote.date.isoformat()} (as of "
                        f"{price_book.as_of.isoformat()})"
                    )
            total_qty = sum((lot.qty for lot in active), Fraction(0))
            position_value = total_qty * price_quote.value * fx_quote.value
            total += position_value
            add_entity_value(entity_key, position_value)
            for lot in active:
                price_gain_piece = (
                    lot.qty * (price_quote.value - lot.price_ccy) * lot.fx_buy
                )
                fx_piece = (
                    lot.qty * price_quote.value * (fx_quote.value - lot.fx_buy)
                )
                price_gain += price_gain_piece
                fx_gain += fx_piece
                if price_gain_piece != 0:
                    price_rows.append(
                        ComponentRow(
                            date=on_date,
                            tx_id=lot.tx_id,
                            account_id=account_id,
                            entity_type="security",
                            entity_id=security_id,
                            operation_type="Unrealized",
                            label=(
                                f"Unrealized price change for security {security_id} "
                                f"({security.name}) in account {account_id} "
                                f"({account_name})"
                            ),
                            amount=price_gain_piece,
                            shares=lot.qty,
                            price=price_quote.value,
                        )
                    )
                if fx_piece != 0:
                    fx_rows.append(
                        ComponentRow(
                            date=on_date,
                            tx_id=lot.tx_id,
                            account_id=account_id,
                            entity_type="security",
                            entity_id=security_id,
                            operation_type="FX",
                            label=(
                                f"Unrealized FX change for security {security_id} "
                                f"({security.name}) in account {account_id} "
                                f"({account_name})"
                            ),
                            amount=fx_piece,
                            shares=lot.qty,
                            price=price_quote.value,
                        )
                    )

        for (account_id, currency), lots in cash_lot_map.items():
            active = [lot for lot in lots if lot.qty != 0]
            if not active:
                continue
            account = accounts.get(account_id)
            account_name = account.name if account is not None else account_id
            entity_type = _asset_entity_type(account, roles)
            entity_key = (entity_type, account_id)
            fx_quote = price_book.fx_quote(currency, on_date)
            if fx_quote is None:
                warn(
                    f"No FX rate for {currency} in account {account_id} "
                    f"({account_name}) on {on_date.isoformat()}; position is unvalued"
                )
                complete = False
                mark_entity_unavailable(entity_key)
                continue
            if is_end and price_book.stale(fx_quote):
                warn(
                    f"Stale FX rate for {currency} in account {account_id} "
                    f"({account_name}): last rate on {fx_quote.date.isoformat()} "
                    f"(as of {price_book.as_of.isoformat()})"
                )
            total_qty = sum((lot.qty for lot in active), Fraction(0))
            position_value = total_qty * fx_quote.value
            total += position_value
            add_entity_value(entity_key, position_value)
            for lot in active:
                fx_piece = lot.qty * (fx_quote.value - lot.fx_buy)
                fx_gain += fx_piece
                if fx_piece != 0:
                    fx_rows.append(
                        ComponentRow(
                            date=on_date,
                            tx_id=lot.tx_id,
                            account_id=account_id,
                            entity_type=entity_type,
                            entity_id=account_id,
                            operation_type="FX",
                            label=(
                                f"Unrealized FX change for {currency} in account "
                                f"{account_id} ({account_name})"
                            ),
                            amount=fx_piece,
                            shares=lot.qty,
                            price=fx_quote.value,
                        )
                    )

        return (
            total if complete else None,
            price_gain,
            fx_gain,
            price_rows,
            fx_rows,
            complete,
            entity_values,
        )

    def derive(
        start_exclusive: date | None,
        end: date,
    ) -> LedgerResult:
        end_capture = captures[end]

        def _start_row(row: ComponentRow) -> ComponentRow:
            return ComponentRow(
                date=start_exclusive,
                tx_id=row.tx_id,
                account_id=row.account_id,
                entity_type=row.entity_type,
                entity_id=row.entity_id,
                operation_type=row.operation_type,
                label=f"Start snapshot: {row.label}",
                amount=-row.amount,
                tax=row.tax,
                fee=row.fee,
                shares=row.shares,
                price=row.price,
            )

        unavailable_up_to_end = has_undated or any(
            d <= end for d in unavailable_dates
        )
        unavailable_up_to_start = (start_exclusive is not None) and (
            has_undated or any(d <= start_exclusive for d in unavailable_dates)
        )

        if start_exclusive is None:
            v_start = Fraction(0)
            start_price_gain = Fraction(0)
            start_fx_gain = Fraction(0)
            start_price_rows: list[ComponentRow] = []
            start_fx_rows: list[ComponentRow] = []
            start_entity_values: dict[tuple[str, str], Fraction | None] = {}
            flow_components_start = {
                key: Fraction(0) for key in LEDGER_COMPONENT_KEYS
            }
            contributions_start = Fraction(0)
            withdrawals_start = Fraction(0)
        else:
            start_capture = captures[start_exclusive]
            flow_components_start = start_capture.components
            contributions_start = start_capture.contributions
            withdrawals_start = start_capture.withdrawals
            (
                v_start_raw,
                start_price_gain,
                start_fx_gain,
                start_price_rows,
                start_fx_rows,
                start_complete,
                start_entity_values,
            ) = snapshot(
                start_capture.security_lots,
                start_capture.cash_lots,
                start_exclusive,
                is_end=False,
            )
            v_start = (
                v_start_raw
                if start_complete and not unavailable_up_to_start
                else None
            )

        (
            v_end_raw,
            end_price_gain,
            end_fx_gain,
            end_price_rows,
            end_fx_rows,
            end_complete,
            end_entity_values,
        ) = snapshot(
            end_capture.security_lots,
            end_capture.cash_lots,
            end,
            is_end=True,
        )
        v_end = v_end_raw if end_complete and not unavailable_up_to_end else None

        components = {
            key: end_capture.components[key] - flow_components_start[key]
            for key in LEDGER_COMPONENT_KEYS
        }
        components["unrealized_pnl"] += end_price_gain - start_price_gain
        components["fx_effect"] += end_fx_gain - start_fx_gain

        component_rows: dict[str, list[ComponentRow]] = {
            key: [
                row
                for row in all_rows[key]
                if (
                    start_exclusive is None
                    or (row.date is not None and row.date > start_exclusive)
                )
                and row.date is not None
                and row.date <= end
            ]
            for key in LEDGER_COMPONENT_KEYS
        }
        component_rows["unrealized_pnl"].extend(end_price_rows)
        component_rows["fx_effect"].extend(end_fx_rows)
        if start_exclusive is not None:
            component_rows["unrealized_pnl"].extend(
                _start_row(row) for row in start_price_rows
            )
            component_rows["fx_effect"].extend(
                _start_row(row) for row in start_fx_rows
            )
        for rows in component_rows.values():
            rows.sort(key=lambda row: row.date or date.min)

        contributions = end_capture.contributions - contributions_start
        withdrawals = end_capture.withdrawals - withdrawals_start
        external_flows = [
            flow
            for flow in all_external_flows
            if (start_exclusive is None or flow.date > start_exclusive)
            and flow.date <= end
        ]

        security_cost_basis: dict[str, Fraction] = {}
        for (_, security_id), lots in end_capture.security_lots.items():
            active = [lot for lot in lots if lot.qty > 0]
            if not active:
                continue
            piece = sum(
                (lot.qty * lot.price_ccy * lot.fx_buy for lot in active),
                Fraction(0),
            )
            security_cost_basis[security_id] = (
                security_cost_basis.get(security_id, Fraction(0)) + piece
            )

        return LedgerResult(
            start=start_exclusive,
            end=end,
            v_start=v_start,
            v_end=v_end,
            contributions=contributions,
            withdrawals=withdrawals,
            external_flows=external_flows,
            components=components,
            component_rows=component_rows,
            warnings=list(warnings),
            entity_v_start=start_entity_values,
            entity_v_end=end_entity_values,
            open_cost_basis=security_cost_basis,
            deposit_principal=dict(end_capture.deposit_principal),
        )

    return derive


def calculate_ledger(
    raw: RawFile,
    roles: Mapping[str, AccountRole | str],
    price_book: PriceBook,
    scope: ScopeMode,
    start_exclusive: date | None,
    end: date,
) -> LedgerResult:
    """Calculate FIFO positions, valuation snapshots, flows and result components."""
    capture_dates = [start_exclusive] if start_exclusive is not None else []
    capture_dates.append(end)
    derive = _calculate_ledger_core(
        raw, roles, price_book, scope, capture_dates, end
    )
    return derive(start_exclusive, end)


def calculate_yearly(
    raw: RawFile,
    roles: Mapping[str, AccountRole | str],
    price_book: PriceBook,
    scope: ScopeMode,
    start_exclusive: date | None,
    ends: list[date],
) -> list[LedgerResult]:
    """Compute a contiguous series of ledger windows in a single chronological sweep.

    ``ends`` is sorted ascending; the first window spans ``(start_exclusive,
    ends[0])`` and every following window spans ``(ends[k - 1], ends[k])``.
    """
    if not ends:
        return []
    capture_dates = [start_exclusive] if start_exclusive is not None else []
    capture_dates.extend(ends)
    final_end = ends[-1]
    derive = _calculate_ledger_core(
        raw, roles, price_book, scope, capture_dates, final_end
    )
    results: list[LedgerResult] = []
    previous = start_exclusive
    for end in ends:
        results.append(derive(previous, end))
        previous = end
    return results


def _latest_raw_date(raw: RawFile) -> date:
    candidates = [
        tx.post_date for tx in raw.transactions if tx.post_date is not None
    ]
    for pair in raw.prices:
        for price in pair.prices:
            if price.date is not None:
                candidates.append(price.date)
    if candidates:
        return max(candidates)
    if raw.data_max is not None:
        return raw.data_max
    return EMPTY_DATA_ANCHOR


def _is_deposit_account(
    account: RawAccount, roles: Mapping[str, AccountRole | str]
) -> bool:
    role = _role_value(roles.get(account.id))
    if role == AccountRole.DEPOSIT.value:
        return True
    if role is not None:
        return False
    return account.type_code == _DEPOSIT_ACCOUNT_TYPE


def open_cost_basis(
    raw: RawFile,
    roles: Mapping[str, AccountRole | str],
    price_book: PriceBook,
    scope: ScopeMode,
    end: date | None = None,
    *,
    as_of: date | None = None,
) -> dict[str, Fraction]:
    """Return open FIFO security cost basis in base currency as of ``end``."""
    if end is None:
        end = as_of
    if end is None:
        end = _latest_raw_date(raw)
    ledger = calculate_ledger(raw, roles, price_book, scope, None, end)
    return dict(ledger.open_cost_basis)


def deposit_principal(
    raw: RawFile,
    roles: Mapping[str, AccountRole | str],
    price_book: PriceBook,
    scope: ScopeMode,
    end: date | None = None,
    *,
    as_of: date | None = None,
) -> dict[str, Fraction]:
    """Return net external principal contributed to deposit accounts in scope."""
    if end is None:
        end = as_of
    if end is None:
        end = _latest_raw_date(raw)
    ledger = calculate_ledger(raw, roles, price_book, scope, None, end)
    return dict(ledger.deposit_principal)


__all__ = [
    "EMPTY_DATA_ANCHOR",
    "calculate_ledger",
    "calculate_yearly",
    "deposit_principal",
    "open_cost_basis",
]
