import { formatSignedMoney } from "../format";
import type { ResultComponent } from "../types";

export const RESULT_COMPONENTS: ReadonlyArray<{
  key: ResultComponent;
  label: string;
}> = [
  { key: "dividends", label: "Дивиденды" },
  { key: "deposit_interest", label: "Проценты по вкладам" },
  { key: "realized_pnl", label: "Реализованная прибыль/убыток" },
  { key: "unrealized_pnl", label: "Нереализованное изменение стоимости" },
  { key: "fx_effect", label: "Валютный эффект" },
  { key: "other_income", label: "Прочие доходы/расходы" },
  { key: "fees", label: "Комиссии" },
  { key: "taxes", label: "Налоги" },
  { key: "unexplained", label: "Прочее/неразнесённое" },
];

export function componentLabel(component: ResultComponent): string {
  return (
    RESULT_COMPONENTS.find((item) => item.key === component)?.label ?? component
  );
}

export interface DecompositionCardsProps {
  components: Record<string, string | null>;
  currency?: string;
  onSelect: (component: ResultComponent) => void;
}

export function DecompositionCards({
  components,
  currency = "RUB",
  onSelect,
}: DecompositionCardsProps) {
  return (
    <section
      className="decomposition"
      aria-labelledby="decomposition-heading"
    >
      <h3 id="decomposition-heading">Разложение результата</h3>
      <div className="decomposition-grid">
        {RESULT_COMPONENTS.map(({ key, label }) => {
          const value = formatSignedMoney(components?.[key] ?? null, currency);
          return (
            <button
              key={key}
              type="button"
              className="component-card"
              aria-label={`${label}: ${value}`}
              onClick={() => onSelect(key)}
            >
              <span className="component-label">{label}</span>
              <span className="component-value">{value}</span>
            </button>
          );
        })}
      </div>
    </section>
  );
}

export default DecompositionCards;
