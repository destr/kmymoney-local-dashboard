import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { DrilldownDrawer } from "../components/DrilldownDrawer";
import { EventCalendar, eventKindLabel } from "../components/EventCalendar";
import { MonthlyBars } from "../components/MonthlyBars";
import {
  DASH,
  formatDate,
  formatMoney,
  formatNumber,
  formatPercent,
} from "../format";
import type {
  PageProps,
  PassiveFacts,
  PassiveIncomeResponse,
  PassiveItem,
  PassiveKind,
} from "../types";

const BREAKDOWN_ITEMS: ReadonlyArray<{
  kind: PassiveKind;
  label: string;
  field: keyof Pick<
    PassiveFacts,
    "dividends_gross" | "coupons_gross" | "deposit_interest_gross"
  >;
}> = [
  {
    kind: "dividend",
    label: "Дивиденды",
    field: "dividends_gross",
  },
  {
    kind: "coupon",
    label: "Купоны",
    field: "coupons_gross",
  },
  {
    kind: "deposit_interest",
    label: "Проценты по вкладам",
    field: "deposit_interest_gross",
  },
];

const ITEM_STATUS_LABELS: Record<string, string> = {
  ok: "Актуально",
  estimate_by_history: "Оценка по истории",
  no_history: "Нет данных",
  no_params: "Нет параметров",
  matured: "Срок истёк",
};

function errorText(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

function itemStatusLabel(status: string): string {
  return ITEM_STATUS_LABELS[status] ?? status;
}

function itemKindLabel(kind: string): string {
  if (kind === "none") {
    return DASH;
  }
  return eventKindLabel(kind);
}

function averageMonthGross(facts: PassiveFacts): string | number | null {
  const gross = Number(facts.trailing_gross);
  if (
    facts.trailing_gross !== "" &&
    Number.isFinite(gross)
  ) {
    return gross / 12;
  }
  if (facts.monthly_average_gross) {
    return facts.monthly_average_gross;
  }
  return null;
}

function frequencyLabel(paymentsPerYear: number | null): string {
  if (paymentsPerYear === null || paymentsPerYear === undefined) {
    return DASH;
  }
  return `${formatNumber(paymentsPerYear)} в год`;
}

function LastPayment({ item, currency }: { item: PassiveItem; currency: string }) {
  if (!item.last_payment_date) {
    return <>{DASH}</>;
  }
  return (
    <>
      <div>{formatDate(item.last_payment_date)}</div>
      {item.last_payment_gross !== null ? (
        <div className="muted">
          {formatMoney(item.last_payment_gross, currency)}
        </div>
      ) : null}
    </>
  );
}

function PassiveItemsTable({
  items,
  currency,
}: {
  items: PassiveItem[];
  currency: string;
}) {
  return (
    <section className="passive-items" aria-labelledby="passive-items-heading">
      <h3 id="passive-items-heading">Элементы пассивного дохода</h3>
      {items.length === 0 ? (
        <p>Нет элементов пассивного дохода.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Сущность</th>
              <th>Тип</th>
              <th>Частота</th>
              <th>Последняя выплата</th>
              <th>Доходность на вложенное (yield on cost)</th>
              <th>Следующая дата</th>
              <th>Следующая сумма (оценка)</th>
              <th>Статус</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={`${item.entity_type}-${item.entity_id}`}>
                <td>
                  <div>{item.name}</div>
                  <div className="muted">{item.entity_id}</div>
                </td>
                <td>{itemKindLabel(item.kind)}</td>
                <td>{frequencyLabel(item.payments_per_year)}</td>
                <td>
                  <LastPayment item={item} currency={currency} />
                </td>
                <td>{formatPercent(item.yield_on_cost)}</td>
                <td>{formatDate(item.next_expected_date)}</td>
                <td>{formatMoney(item.next_expected_gross, currency)}</td>
                <td>
                  <span className="badge">{itemStatusLabel(item.status)}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export function PassiveIncomePage({ scope, baseCurrency }: PageProps) {
  const currency = baseCurrency ?? "RUB";
  const [resultState, setResultState] = useState<{
    scope: typeof scope;
    data: PassiveIncomeResponse;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [drilldown, setDrilldown] = useState<{
    kind: PassiveKind;
    label: string;
    total: string;
  } | null>(null);
  const requestId = useRef(0);

  const data =
    resultState && resultState.scope === scope ? resultState.data : null;

  useEffect(() => {
    const id = ++requestId.current;
    let active = true;
    setResultState(null);
    setDrilldown(null);
    setLoading(true);
    setError(null);
    const pending = api.passiveIncome(scope) as
      | Promise<PassiveIncomeResponse>
      | undefined;
    if (!pending) {
      setLoading(false);
      return () => {
        active = false;
      };
    }
    Promise.resolve(pending)
      .then((response) => {
        if (!active || id !== requestId.current) {
          return;
        }
        if (response) {
          setResultState({ scope, data: response });
        }
        setLoading(false);
      })
      .catch((err) => {
        if (!active || id !== requestId.current) {
          return;
        }
        setResultState(null);
        setError(errorText(err, "Не удалось загрузить пассивный доход."));
        setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [scope]);

  return (
    <section className="page passive-page">
      <h2>Пассивный доход</h2>
      {loading ? <p role="status">Загрузка пассивного дохода…</p> : null}
      {error ? <p role="alert">{error}</p> : null}

      {data ? (
        <>
          <p className="muted">
            Данные на {formatDate(data.as_of)}; окно факта:{" "}
            {formatDate(data.fact_window_start)} — {formatDate(data.as_of)}.
          </p>
          {(data.warnings ?? []).length > 0 ? (
            <div className="warnings" role="status">
              <ul>
                {(data.warnings ?? []).map((warning, index) => (
                  <li key={`${index}-${warning}`}>{warning}</li>
                ))}
              </ul>
            </div>
          ) : null}

          <section
            className="passive-facts"
            aria-labelledby="passive-facts-heading"
          >
            <h3 id="passive-facts-heading">Факт</h3>
            <div className="result-cards">
              <article className="card">
                <h4>Факт за 12 месяцев (gross)</h4>
                <p className="card-value">
                  {formatMoney(data.facts.trailing_gross, currency)}
                </p>
                <p className="muted">
                  {formatDate(data.fact_window_start)} —{" "}
                  {formatDate(data.as_of)}
                </p>
              </article>
              <article className="card">
                <h4>На руки (net)</h4>
                <p className="card-value">
                  {formatMoney(data.facts.trailing_net, currency)}
                </p>
              </article>
              <article className="card">
                <h4>Удержанный налог</h4>
                <p className="card-value">
                  {formatMoney(data.facts.trailing_tax, currency)}
                </p>
                <p className="muted">
                  Комиссии:{" "}
                  {formatMoney(data.facts.trailing_fees, currency)}
                </p>
              </article>
              <article className="card">
                <h4>Средний месяц (gross)</h4>
                <p className="card-value">
                  {formatMoney(averageMonthGross(data.facts), currency)}
                </p>
              </article>
              <article className="card forecast-card">
                <h4>Прогноз на 12 месяцев (оценка)</h4>
                <p className="card-value">
                  {formatMoney(data.forecast.gross_total, currency)}
                </p>
                <p className="muted">
                  Оценка не входит в фактические итоги.
                </p>
              </article>
            </div>
          </section>

          <section
            className="passive-breakdown"
            aria-labelledby="passive-breakdown-heading"
          >
            <h3 id="passive-breakdown-heading">Разбивка факта</h3>
            <div className="breakdown-buttons">
              {BREAKDOWN_ITEMS.map(({ kind, label, field }) => {
                const value = formatMoney(data.facts[field], currency);
                return (
                  <button
                    key={kind}
                    type="button"
                    className="component-card"
                    aria-label={`${label}: ${value}`}
                    onClick={() =>
                      setDrilldown({
                        kind,
                        label,
                        total: data.facts[field],
                      })
                    }
                  >
                    <span className="component-label">{label}</span>
                    <span className="component-value">{value}</span>
                  </button>
                );
              })}
            </div>
          </section>

          <MonthlyBars
            facts={data.facts.monthly ?? []}
            forecast={data.forecast.monthly ?? []}
            currency={currency}
          />

          <EventCalendar
            events={data.forecast.calendar ?? []}
            currency={currency}
          />

          <PassiveItemsTable
            items={data.items ?? []}
            currency={currency}
          />

          {drilldown ? (
            <DrilldownDrawer
              scope={scope}
              mode="passive"
              start={data.fact_window_start}
              end={data.as_of}
              kind={drilldown.kind}
              expectedTotal={drilldown.total}
              currency={currency}
              title={`Разбивка факта: ${drilldown.label}`}
              onClose={() => setDrilldown(null)}
            />
          ) : null}
        </>
      ) : null}
    </section>
  );
}

export default PassiveIncomePage;
