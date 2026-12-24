import type { Scope } from "../types";

const OPTIONS: Array<{ value: Scope; label: string }> = [
  { value: "portfolio", label: "Портфель" },
  { value: "deposits", label: "Вклады" },
  { value: "combined", label: "Общее" },
];

export interface ScopeSwitchProps {
  value: Scope;
  onChange: (scope: Scope) => void;
}

export function ScopeSwitch({ value, onChange }: ScopeSwitchProps) {
  return (
    <div className="scope-switch" role="group" aria-label="Охват отчёта">
      {OPTIONS.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            className={active ? "scope-button active" : "scope-button"}
            aria-pressed={active}
            onClick={() => onChange(option.value)}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

export default ScopeSwitch;
