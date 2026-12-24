import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import {
  DASH,
  formatDate,
  formatMoney,
  formatQuantity,
  formatSignedMoney,
} from "../format";
import type {
  DrilldownResponse,
  PassiveDrilldownParams,
  PeriodPreset,
  ResultComponent,
  ResultDrilldownParams,
  Scope,
} from "../types";
import { componentLabel } from "./DecompositionCards";

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  '[tabindex]:not([tabindex="-1"])',
].join(",");

function errorText(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

function toNumeric(value: string | null | undefined): number | null {
  if (value === null || value === undefined || value === "") {
    return null;
  }
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric : null;
}

function validCustomRange(
  start: string | null | undefined,
  end: string | null | undefined,
): boolean {
  if (!start || !end) {
    return false;
  }
  return start <= end;
}

export interface DrilldownDrawerProps {
  scope: Scope;
  mode?: "result" | "passive";
  preset?: PeriodPreset;
  start?: string | null;
  end?: string | null;
  component?: ResultComponent;
  kind?: string | null;
  entityId?: string | null;
  expectedTotal?: string | null;
  currency?: string;
  title?: string;
  onClose: () => void;
}

export function DrilldownDrawer({
  scope,
  mode = "result",
  preset,
  start,
  end,
  component,
  kind,
  entityId,
  expectedTotal,
  currency = "RUB",
  title,
  onClose,
}: DrilldownDrawerProps) {
  const [data, setData] = useState<DrilldownResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const requestId = useRef(0);
  const drawerRef = useRef<HTMLElement>(null);
  const onCloseRef = useRef(onClose);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    const previous =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    const node = drawerRef.current;
    const getFocusable = (): HTMLElement[] => {
      if (!node) {
        return [];
      }
      return Array.from(
        node.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
      ).filter(
        (element) =>
          element.tabIndex !== -1 &&
          !element.hasAttribute("disabled") &&
          element.getAttribute("aria-hidden") !== "true",
      );
    };
    const first = getFocusable()[0];
    if (first) {
      first.focus();
    } else if (node) {
      node.focus();
    }

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onCloseRef.current();
        return;
      }
      if (event.key !== "Tab" || !node) {
        return;
      }
      const focusable = getFocusable();
      if (focusable.length === 0) {
        event.preventDefault();
        node.focus();
        return;
      }
      const firstElement = focusable[0];
      const lastElement = focusable[focusable.length - 1];
      const active = document.activeElement;
      if (event.shiftKey) {
        if (active === firstElement || !node.contains(active)) {
          event.preventDefault();
          lastElement.focus();
        }
      } else if (active === lastElement || !node.contains(active)) {
        event.preventDefault();
        firstElement.focus();
      }
    };

    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      if (previous && previous.isConnected) {
        previous.focus();
      }
    };
  }, []);

  useEffect(() => {
    const id = ++requestId.current;
    let active = true;
    const passive = mode === "passive";
    if (passive) {
      if (!start || !end) {
        setLoading(false);
        setError(null);
        setData(null);
        return () => {
          active = false;
        };
      }
    } else if (preset === "custom" && !validCustomRange(start, end)) {
      setLoading(false);
      setError(null);
      setData(null);
      return () => {
        active = false;
      };
    }
    setLoading(true);
    setError(null);
    setData(null);
    let request: Promise<DrilldownResponse>;
    if (passive) {
      const params: PassiveDrilldownParams = {
        scope,
        start: start ?? "",
        end: end ?? "",
      };
      if (kind) {
        params.kind = kind;
      }
      if (entityId) {
        params.entity_id = entityId;
      }
      request = Promise.resolve(api.passiveDrilldown(params));
    } else {
      const effectivePreset = preset ?? "all";
      if (!component) {
        setLoading(false);
        return () => {
          active = false;
        };
      }
      const params: ResultDrilldownParams = {
        scope,
        preset: effectivePreset,
        component,
      };
      if (effectivePreset === "custom") {
        params.start = start ?? null;
        params.end = end ?? null;
      }
      if (entityId) {
        params.entity_id = entityId;
      }
      request = Promise.resolve(api.resultDrilldown(params));
    }
    request
      .then((response) => {
        if (!active || id !== requestId.current) {
          return;
        }
        if (response) {
          setData(response);
        }
        setLoading(false);
      })
      .catch((err) => {
        if (!active || id !== requestId.current) {
          return;
        }
        setError(errorText(err, "Не удалось загрузить разложение."));
        setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [scope, mode, preset, start, end, component, kind, entityId]);

  const expected = toNumeric(expectedTotal);
  const actual = data ? toNumeric(data.total) : null;
  const drawerTitle =
    title ??
    (mode === "passive"
      ? "Разложение пассивного дохода"
      : `Разложение: ${component ? componentLabel(component) : ""}`);
  const warnings: string[] = [];
  if (
    data &&
    mode !== "passive" &&
    component === "unexplained" &&
    expected !== null &&
    Math.abs(expected) > 0.005
  ) {
    warnings.push(`Неразнесённый остаток: ${formatMoney(expectedTotal, currency)}.`);
  }
  if (
    data &&
    expected !== null &&
    actual !== null &&
    Math.abs(expected - actual) > 0.005
  ) {
    warnings.push(
      `Итого по операциям не совпадает с разложением; остаток: ${formatSignedMoney(
        expected - actual,
        currency,
      )}.`,
    );
  }

  return (
    <aside
      ref={drawerRef}
      tabIndex={-1}
      className="drilldown-drawer"
      role="dialog"
      aria-modal="true"
      aria-labelledby="drilldown-title"
    >
      <div className="drawer-header">
        <h3 id="drilldown-title">{drawerTitle}</h3>
        <button type="button" onClick={onClose}>
          Закрыть
        </button>
      </div>
      {loading ? <p role="status">Загрузка разложения…</p> : null}
      {error ? <p role="alert">{error}</p> : null}
      {warnings.length > 0 ? (
        <div className="warnings" role="status">
          <ul>
            {warnings.map((warning, index) => (
              <li key={`${index}-${warning}`}>{warning}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {data ? (
        <div className="drilldown-table-wrapper">
          <table>
            <thead>
              <tr>
                <th>Дата</th>
                <th>Счёт</th>
                <th>Сущность/бумага</th>
                <th>Операция</th>
                <th>Количество</th>
                <th>Цена</th>
                <th>Сумма</th>
                <th>Комиссия</th>
                <th>Налог</th>
                <th>ID транзакции</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((row, index) => (
                <tr key={`${row.tx_id ?? "row"}-${index}`}>
                  <td>{formatDate(row.date)}</td>
                  <td>{row.account_id || DASH}</td>
                  <td>
                    <div>{row.entity_id || DASH}</div>
                    {row.label ? (
                      <div className="muted">{row.label}</div>
                    ) : null}
                  </td>
                  <td>{row.operation_type || DASH}</td>
                  <td>{formatQuantity(row.shares)}</td>
                  <td>{formatMoney(row.price, currency)}</td>
                  <td>{formatMoney(row.amount, currency)}</td>
                  <td>{formatMoney(row.fee, currency)}</td>
                  <td>{formatMoney(row.tax, currency)}</td>
                  <td>{row.tx_id ?? DASH}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th colSpan={6}>Итого</th>
                <td>{formatMoney(data.total, currency)}</td>
                <td colSpan={3}></td>
              </tr>
            </tfoot>
          </table>
        </div>
      ) : null}
    </aside>
  );
}

export default DrilldownDrawer;
