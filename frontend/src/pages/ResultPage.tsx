import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { DecompositionCards } from "../components/DecompositionCards";
import { DrilldownDrawer } from "../components/DrilldownDrawer";
import { formatDate, formatMoney, formatPercent } from "../format";
import type {
  DepositRow,
  DepositsResponse,
  PageProps,
  PeriodPreset,
  PeriodRow,
  PositionRow,
  ResultComponent,
  ResultParams,
  ResultResponse,
  Scope,
} from "../types";

const PRESETS: Array<{ value: PeriodPreset; label: string }> = [
  { value: "all", label: "Всё время" },
  { value: "current_year", label: "Текущий год" },
  { value: "custom", label: "Произвольный период" },
];

function errorText(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

function customPeriodError(start: string, end: string): string | null {
  if (!start || !end) {
    return "Укажите обе даты периода.";
  }
  if (start > end) {
    return "Дата начала не может быть позже даты окончания.";
  }
  return null;
}

function resultKeyFor(
  scope: Scope,
  preset: PeriodPreset,
  start: string,
  end: string,
): string {
  return preset === "custom"
    ? `${scope}|${preset}|${start}|${end}`
    : `${scope}|${preset}`;
}

function ResultCards({
  result,
  currency,
}: {
  result: ResultResponse;
  currency: string;
}) {
  return (
    <div className="result-cards">
      <article className="card">
        <h3>Стоимость на конец</h3>
        <p className="card-value">{formatMoney(result.v_end, currency)}</p>
      </article>
      <article className="card">
        <h3>Внешние потоки</h3>
        <dl>
          <div>
            <dt>Пополнения (C)</dt>
            <dd>{formatMoney(result.contributions, currency)}</dd>
          </div>
          <div>
            <dt>Выводы (W)</dt>
            <dd>{formatMoney(result.withdrawals, currency)}</dd>
          </div>
        </dl>
      </article>
      <article className="card">
        <h3>Абсолютный результат</h3>
        <p className="card-value">
          {formatMoney(result.absolute_result, currency)}
        </p>
      </article>
      <article className="card">
        <h3>XIRR</h3>
        <p className="card-value">{formatPercent(result.xirr)}</p>
      </article>
    </div>
  );
}

function PositionsTable({
  rows,
  currency,
}: {
  rows: PositionRow[];
  currency: string;
}) {
  return (
    <section className="positions" aria-labelledby="positions-heading">
      <h3 id="positions-heading">Кто дал/отнял</h3>
      {rows.length === 0 ? (
        <p>Нет позиций.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Имя</th>
              <th>Тип</th>
              <th>Результат</th>
              <th>Дивиденды/проценты</th>
              <th>Изменение стоимости</th>
              <th>Доля</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={`${row.entity_type}-${row.entity_id}`}>
                <td>
                  <div>{row.name}</div>
                  <div className="muted">{row.entity_id}</div>
                </td>
                <td>{row.entity_type}</td>
                <td>{formatMoney(row.result, currency)}</td>
                <td>
                  <div>{formatMoney(row.dividends, currency)}</div>
                  <div className="muted">
                    {formatMoney(row.deposit_interest, currency)}
                  </div>
                </td>
                <td>{formatMoney(row.unrealized_pnl, currency)}</td>
                <td>{formatPercent(row.share_of_result)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function YearlyTable({
  rows,
  currency,
}: {
  rows: PeriodRow[];
  currency: string;
}) {
  return (
    <section className="yearly" aria-labelledby="yearly-heading">
      <h3 id="yearly-heading">По годам</h3>
      {rows.length === 0 ? (
        <p>Нет годовых периодов.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Период</th>
              <th>На начало</th>
              <th>На конец</th>
              <th>Пополнения</th>
              <th>Выводы</th>
              <th>Результат за период</th>
              <th>Доходность (XIRR)</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={`${row.period_start}-${row.period_end}`}>
                <td>
                  <div>{row.period_start.slice(0, 4)}</div>
                  <div className="muted">
                    {formatDate(row.period_start)} —{" "}
                    {formatDate(row.period_end)}
                  </div>
                </td>
                <td>{formatMoney(row.v_start, currency)}</td>
                <td>{formatMoney(row.v_end, currency)}</td>
                <td>{formatMoney(row.contributions, currency)}</td>
                <td>{formatMoney(row.withdrawals, currency)}</td>
                <td>{formatMoney(row.result, currency)}</td>
                <td>{formatPercent(row.xirr)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function DepositsList({
  deposits,
  loading,
  error,
  currency,
}: {
  deposits: DepositsResponse | null;
  loading: boolean;
  error: string | null;
  currency: string;
}) {
  return (
    <section className="result-deposits" aria-labelledby="result-deposits-heading">
      <h3 id="result-deposits-heading">Вклады</h3>
      {loading ? <p role="status">Загрузка вкладов…</p> : null}
      {error ? <p role="alert">{error}</p> : null}
      {deposits ? (
        <>
          <p className="muted">Данные на {formatDate(deposits.as_of)}</p>
          {(deposits.items ?? []).length === 0 ? (
            <p>Вкладов нет.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Название</th>
                  <th>Баланс</th>
                  <th>Фактические проценты за 12 месяцев</th>
                </tr>
              </thead>
              <tbody>
                {(deposits.items ?? []).map((item: DepositRow) => (
                  <tr key={item.account_id}>
                    <td>{item.name}</td>
                    <td>{formatMoney(item.balance, currency)}</td>
                    <td>
                      {formatMoney(item.actual_trailing_gross, currency)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      ) : null}
    </section>
  );
}

function depositsForScope(scope: Scope): boolean {
  return scope === "deposits" || scope === "combined";
}

export function ResultPage({ scope, baseCurrency }: PageProps) {
  const currency = baseCurrency ?? "RUB";
  const [preset, setPreset] = useState<PeriodPreset>("all");
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");
  const [resultState, setResultState] = useState<{
    key: string;
    data: ResultResponse;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedComponent, setSelectedComponent] =
    useState<ResultComponent | null>(null);
  const [deposits, setDeposits] = useState<DepositsResponse | null>(null);
  const [depositsLoading, setDepositsLoading] = useState(false);
  const [depositsError, setDepositsError] = useState<string | null>(null);
  const resultRequest = useRef(0);
  const depositsRequest = useRef(0);

  const resultKey = resultKeyFor(scope, preset, customStart, customEnd);
  const result =
    resultState && resultState.key === resultKey ? resultState.data : null;
  const validation =
    preset === "custom" ? customPeriodError(customStart, customEnd) : null;

  useEffect(() => {
    const id = ++resultRequest.current;
    let active = true;
    setSelectedComponent(null);
    if (preset === "custom") {
      const invalid = customPeriodError(customStart, customEnd);
      if (invalid) {
        setResultState(null);
        setLoading(false);
        setError(null);
        return () => {
          active = false;
        };
      }
    }
    const params: ResultParams =
      preset === "custom"
        ? { scope, preset, start: customStart, end: customEnd }
        : { scope, preset };
    setResultState(null);
    setLoading(true);
    setError(null);
    Promise.resolve(api.result(params))
      .then((response) => {
        if (!active || id !== resultRequest.current) {
          return;
        }
        if (response) {
          setResultState({ key: resultKey, data: response });
        }
        setLoading(false);
      })
      .catch((err) => {
        if (!active || id !== resultRequest.current) {
          return;
        }
        setResultState(null);
        setError(errorText(err, "Не удалось загрузить результат."));
        setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [scope, preset, customStart, customEnd, resultKey]);

  useEffect(() => {
    const id = ++depositsRequest.current;
    let active = true;
    if (!depositsForScope(scope)) {
      setDeposits(null);
      setDepositsLoading(false);
      setDepositsError(null);
      return () => {
        active = false;
      };
    }
    setDepositsLoading(true);
    setDepositsError(null);
    Promise.resolve(api.deposits())
      .then((response) => {
        if (!active || id !== depositsRequest.current) {
          return;
        }
        if (response) {
          setDeposits(response);
        }
        setDepositsLoading(false);
      })
      .catch((err) => {
        if (!active || id !== depositsRequest.current) {
          return;
        }
        setDepositsError(errorText(err, "Не удалось загрузить вклады."));
        setDepositsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [scope]);

  return (
    <section className="page result-page">
      <h2>Результат</h2>
      <div className="period-controls">
        <div className="period-presets" role="group" aria-label="Период">
          {PRESETS.map((item) => (
            <button
              key={item.value}
              type="button"
              className={preset === item.value ? "preset active" : "preset"}
              aria-pressed={preset === item.value}
              onClick={() => setPreset(item.value)}
            >
              {item.label}
            </button>
          ))}
        </div>
        {preset === "custom" ? (
          <div className="custom-period">
            <label htmlFor="period-start">С</label>
            <input
              id="period-start"
              type="date"
              value={customStart}
              onChange={(event) => setCustomStart(event.target.value)}
            />
            <label htmlFor="period-end">По</label>
            <input
              id="period-end"
              type="date"
              value={customEnd}
              onChange={(event) => setCustomEnd(event.target.value)}
            />
          </div>
        ) : null}
      </div>
      {validation ? <p role="alert">{validation}</p> : null}
      {loading ? <p role="status">Загрузка…</p> : null}
      {error ? <p role="alert">{error}</p> : null}

      {result ? (
        <>
          {(result.warnings ?? []).length > 0 ? (
            <div className="warnings" role="status">
              <ul>
                {(result.warnings ?? []).map((warning, index) => (
                  <li key={`${index}-${warning}`}>{warning}</li>
                ))}
              </ul>
            </div>
          ) : null}
          <ResultCards result={result} currency={currency} />
          <DecompositionCards
            components={result.components ?? {}}
            currency={currency}
            onSelect={setSelectedComponent}
          />
          <PositionsTable rows={result.positions ?? []} currency={currency} />
          <YearlyTable rows={result.yearly ?? []} currency={currency} />
        </>
      ) : null}

      {depositsForScope(scope) ? (
        <DepositsList
          deposits={deposits}
          loading={depositsLoading}
          error={depositsError}
          currency={currency}
        />
      ) : null}

      {selectedComponent && result && !validation ? (
        <DrilldownDrawer
          scope={scope}
          preset={preset}
          start={preset === "custom" ? customStart : undefined}
          end={preset === "custom" ? customEnd : undefined}
          component={selectedComponent}
          expectedTotal={result.components?.[selectedComponent] ?? null}
          currency={currency}
          onClose={() => setSelectedComponent(null)}
        />
      ) : null}
    </section>
  );
}

export default ResultPage;
