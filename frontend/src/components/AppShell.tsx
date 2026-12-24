import type { ReactNode } from "react";
import type { PageId, Scope } from "../types";
import { ScopeSwitch } from "./ScopeSwitch";

const TABS: Array<{ id: PageId; label: string }> = [
  { id: "import", label: "Импорт" },
  { id: "result", label: "Результат" },
  { id: "passive", label: "Пассивный доход" },
  { id: "deposits", label: "Вклады" },
  { id: "settings", label: "Настройки" },
];

export interface AppShellProps {
  children: ReactNode;
  page: PageId;
  onPage: (page: PageId) => void;
  loaded: boolean;
  scope: Scope;
  onScope: (scope: Scope) => void;
  hasWarnings: boolean;
  onReload?: () => void | Promise<void>;
}

export function AppShell({
  children,
  page,
  onPage,
  loaded,
  scope,
  onScope,
  hasWarnings,
  onReload,
}: AppShellProps) {
  const showScope = loaded && (page === "result" || page === "passive");
  return (
    <div className="app-shell">
      <header className="app-header">
        <h1>KMyMoney — локальный кабинет</h1>
        {hasWarnings ? (
          <span className="warning-badge" role="status">
            Есть предупреждения импорта
          </span>
        ) : null}
        {onReload ? (
          <button
            type="button"
            className="reload-button"
            onClick={() => void onReload()}
          >
            Обновить статус
          </button>
        ) : null}
      </header>
      <nav aria-label="Разделы приложения">
        <div role="tablist" aria-label="Разделы">
          {TABS.map((tab) => {
            const selected = tab.id === page;
            return (
              <button
                key={tab.id}
                id={`tab-${tab.id}`}
                type="button"
                role="tab"
                aria-selected={selected}
                className={selected ? "nav-tab active" : "nav-tab"}
                onClick={() => onPage(tab.id)}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
      </nav>
      {showScope ? (
        <div className="scope-row">
          <ScopeSwitch value={scope} onChange={onScope} />
        </div>
      ) : null}
      <main
        id={`panel-${page}`}
        role="tabpanel"
        aria-labelledby={`tab-${page}`}
      >
        {children}
      </main>
    </div>
  );
}

export default AppShell;
