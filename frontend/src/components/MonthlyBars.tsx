import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { DASH, formatMoney, formatNumber } from "../format";
import type { MonthlyPassiveRow } from "../types";

function formatMonthLabel(month: string): string {
  const match = /^(\d{4})-(\d{2})$/.exec(month);
  if (!match) {
    return month;
  }
  return `${match[2]}.${match[1]}`;
}

function toNumber(value: string | null | undefined): number | null {
  if (value === null || value === undefined || value === "") {
    return null;
  }
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric : null;
}

interface MonthlyChartRow {
  month: string;
  label: string;
  fact: number | null;
  forecast: number | null;
  factRow: MonthlyPassiveRow | null;
  forecastRow: MonthlyPassiveRow | null;
  status: string;
}

function buildRows(
  factRows: MonthlyPassiveRow[],
  forecastRows: MonthlyPassiveRow[],
): MonthlyChartRow[] {
  const factByMonth = new Map<string, MonthlyPassiveRow>();
  const forecastByMonth = new Map<string, MonthlyPassiveRow>();
  const months = new Set<string>();
  for (const row of factRows) {
    factByMonth.set(row.month, row);
    months.add(row.month);
  }
  for (const row of forecastRows) {
    forecastByMonth.set(row.month, row);
    months.add(row.month);
  }
  return Array.from(months)
    .sort()
    .map((month) => {
      const factRow = factByMonth.get(month) ?? null;
      const forecastRow = forecastByMonth.get(month) ?? null;
      let status = "empty";
      if (factRow && forecastRow) {
        status = `${factRow.status}+${forecastRow.status}`;
      } else if (factRow) {
        status = factRow.status;
      } else if (forecastRow) {
        status = forecastRow.status;
      }
      return {
        month,
        label: formatMonthLabel(month),
        fact: factRow ? toNumber(factRow.gross) : null,
        forecast: forecastRow ? toNumber(forecastRow.gross) : null,
        factRow,
        forecastRow,
        status,
      };
    });
}

export interface MonthlyBarsProps {
  facts: MonthlyPassiveRow[];
  forecast: MonthlyPassiveRow[];
  currency?: string;
}

export function MonthlyBars({
  facts,
  forecast,
  currency = "RUB",
}: MonthlyBarsProps) {
  const factRows = Array.isArray(facts) ? facts : [];
  const forecastRows = Array.isArray(forecast) ? forecast : [];
  const rows = buildRows(factRows, forecastRows);
  const chartAvailable = typeof ResizeObserver !== "undefined";

  return (
    <section className="monthly-bars" aria-labelledby="monthly-bars-heading">
      <h3 id="monthly-bars-heading">Доход по месяцам</h3>
      {rows.length === 0 ? (
        <p>Нет месячных данных для графика.</p>
      ) : (
        <>
          <div
            className="monthly-chart"
            data-testid="monthly-bars-chart"
            aria-hidden="true"
          >
            {chartAvailable ? (
              <ResponsiveContainer width="100%" height={280}>
                <BarChart data={rows}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="label" />
                  <YAxis
                    tickFormatter={(value: number) => formatNumber(value)}
                  />
                  <Tooltip
                    formatter={(value: number | string) =>
                      formatMoney(value, currency)
                    }
                  />
                  <Legend />
                  <Bar
                    dataKey="fact"
                    name="Факт"
                    fill="#2f7d5b"
                    isAnimationActive={false}
                  />
                  <Bar
                    dataKey="forecast"
                    name="Прогноз (оценка)"
                    fill="#b7791f"
                    isAnimationActive={false}
                  />
                </BarChart>
              </ResponsiveContainer>
            ) : null}
          </div>
          <div className="monthly-table-wrapper">
            <table>
              <caption>Факт и прогноз по месяцам раздельно</caption>
              <thead>
                <tr>
                  <th>Месяц</th>
                  <th>Факт</th>
                  <th>Прогноз (оценка)</th>
                  <th>Статус</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr
                    key={row.month}
                    data-month={row.month}
                    data-status={row.status}
                  >
                    <td>{row.label}</td>
                    <td>
                      {row.factRow
                        ? formatMoney(row.factRow.gross, currency)
                        : DASH}
                    </td>
                    <td>
                      {row.forecastRow
                        ? formatMoney(row.forecastRow.gross, currency)
                        : DASH}
                    </td>
                    <td>
                      {row.factRow && row.forecastRow
                        ? "Факт и оценка"
                        : row.factRow
                          ? "Факт"
                          : "Оценка"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

export default MonthlyBars;
