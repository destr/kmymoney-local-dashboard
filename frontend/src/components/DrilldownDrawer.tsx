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
  PeriodPreset,
  ResultComponent,
  ResultDrilldownParams,
  Scope,
} from "../types";
import { componentLabel } from "./DecompositionCards";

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

export interface DrilldownDrawerProps {
  scope: Scope;
  preset: PeriodPreset;
  start?: string | null;
  end?: string | null;
  component: ResultComponent;
  entityId?: string | null;
  expectedTotal?: string | null;
  onClose: () => void;
}

export function DrilldownDrawer({
  scope,
  preset,
  start,
  end,
  component,
  entityId,
  expectedTotal,
  onClose,
}: DrilldownDrawerProps) {
  const [data, setData] = useState<DrilldownResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const requestId = useRef(0);

  useEffect(() => {
    const id = ++requestId.current;
    let active = true;
    setLoading(true);
    setError(null);
    setData(null);
    const params: ResultDrilldownParams = { scope, preset, component };
    if (preset === "custom") {
      params.start = start ?? null;
      params.end = end ?? null;
    }
    if (entityId) {
      params.entity_id = entityId;
    }
    Promise.resolve(api.resultDrilldown(params))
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
  }, [scope, preset, start, end, component, entityId]);

  const expected = toNumeric(expectedTotal);
  const actual = data ? toNumeric(data.total) : null;
  const warnings: string[] = [];
  if (
    data &&
    component === "unexplained" &&
    expected !== null &&
    Math.abs(expected) > 0.005
  ) {
    warnings.push(`Неразнесённый остаток: ${formatMoney(expectedTotal)}.`);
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
      )}.`,
    );
  }

  return (
    <aside
      className="drilldown-drawer"
      role="dialog"
      aria-modal="true"
      aria-labelledby="drilldown-title"
    >
      <div className="drawer-header">
        <h3 id="drilldown-title">Разложение: {componentLabel(component)}</h3>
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
                  <td>{formatMoney(row.price)}</td>
                  <td>{formatMoney(row.amount)}</td>
                  <td>{formatMoney(row.fee)}</td>
                  <td>{formatMoney(row.tax)}</td>
                  <td>{row.tx_id ?? DASH}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th colSpan={6}>Итого</th>
                <td>{formatMoney(data.total)}</td>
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
