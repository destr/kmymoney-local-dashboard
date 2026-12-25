import { useEffect, useState } from "react";
import { api } from "../api";
import type { AccountItem, RoleName } from "../types";

const ROLE_OPTIONS: Array<{ value: RoleName; label: string }> = [
  { value: "portfolio", label: "Портфель" },
  { value: "deposit", label: "Вклады" },
  { value: "other", label: "Прочее" },
];

const ROLE_LABELS: Record<RoleName, string> = {
  portfolio: "Портфель",
  deposit: "Вклады",
  other: "Прочее",
};

function initialDraft(accounts: AccountItem[]): Record<string, RoleName> {
  const draft: Record<string, RoleName> = {};
  for (const account of accounts) {
    draft[account.id] = account.role;
  }
  return draft;
}

function errorText(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

export interface AccountRoleEditorProps {
  accounts: AccountItem[];
  warnings?: string[];
}

export function AccountRoleEditor({
  accounts,
  warnings = [],
}: AccountRoleEditorProps) {
  const [draft, setDraft] = useState<Record<string, RoleName>>(() =>
    initialDraft(accounts),
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [saveWarnings, setSaveWarnings] = useState<string[]>([]);
  const [filters, setFilters] = useState<{
    id: string;
    name: string;
    hint: RoleName | "";
    role: RoleName | "";
  }>({ id: "", name: "", hint: "", role: "" });

  useEffect(() => {
    setDraft(initialDraft(accounts));
  }, [accounts]);

  const idQuery = filters.id.trim().toLocaleLowerCase("ru-RU");
  const nameQuery = filters.name.trim().toLocaleLowerCase("ru-RU");
  const filteredAccounts = accounts.filter((account) => {
    const currentRole = draft[account.id] ?? account.role;
    const matchesId =
      !idQuery || account.id.toLocaleLowerCase("ru-RU").includes(idQuery);
    const matchesName =
      !nameQuery || account.name.toLocaleLowerCase("ru-RU").includes(nameQuery);
    const matchesHint = !filters.hint || account.hint === filters.hint;
    const matchesRole = !filters.role || currentRole === filters.role;
    return matchesId && matchesName && matchesHint && matchesRole;
  });
  const resetFilters = () =>
    setFilters({ id: "", name: "", hint: "", role: "" });

  const save = async () => {
    setSaving(true);
    setError(null);
    setMessage(null);
    setSaveWarnings([]);
    try {
      const response = await Promise.resolve(api.saveRoles(draft));
      if (response) {
        setDraft((previous) => {
          const next = { ...previous };
          for (const [accountId, role] of Object.entries(response.roles)) {
            if (Object.prototype.hasOwnProperty.call(next, accountId)) {
              next[accountId] = role;
            }
          }
          return next;
        });
        setSaveWarnings(response.warnings ?? []);
      }
      setMessage("Разметка сохранена");
    } catch (err) {
      setError(errorText(err, "Не удалось сохранить разметку."));
    } finally {
      setSaving(false);
    }
  };

  const allWarnings = [...warnings, ...saveWarnings];

  return (
    <section className="account-role-editor" aria-labelledby="roles-heading">
      <h3 id="roles-heading">Разметка счетов</h3>
      {allWarnings.length > 0 ? (
        <div className="warnings" role="status">
          <ul>
            {allWarnings.map((warning, index) => (
              <li key={`${index}-${warning}`}>{warning}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {accounts.length === 0 ? (
        <p>Нет счетов для разметки.</p>
      ) : (
        <>
          <table>
            <thead>
              <tr>
                <th>ID счёта</th>
                <th>Название</th>
                <th>Подсказка</th>
                <th>Роль</th>
              </tr>
              <tr className="account-role-filters">
                <th>
                  <input
                    type="search"
                    aria-label="Фильтр по ID"
                    placeholder="Поиск по ID"
                    value={filters.id}
                    onChange={(event) =>
                      setFilters((previous) => ({
                        ...previous,
                        id: event.target.value,
                      }))
                    }
                  />
                </th>
                <th>
                  <input
                    type="search"
                    aria-label="Фильтр по названию"
                    placeholder="Поиск по названию"
                    value={filters.name}
                    onChange={(event) =>
                      setFilters((previous) => ({
                        ...previous,
                        name: event.target.value,
                      }))
                    }
                  />
                </th>
                <th>
                  <select
                    aria-label="Фильтр по подсказке"
                    value={filters.hint}
                    onChange={(event) =>
                      setFilters((previous) => ({
                        ...previous,
                        hint: event.target.value as RoleName | "",
                      }))
                    }
                  >
                    <option value="">Все</option>
                    {ROLE_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </th>
                <th>
                  <select
                    aria-label="Фильтр по роли"
                    value={filters.role}
                    onChange={(event) =>
                      setFilters((previous) => ({
                        ...previous,
                        role: event.target.value as RoleName | "",
                      }))
                    }
                  >
                    <option value="">Все</option>
                    {ROLE_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>
                        {option.label}
                      </option>
                    ))}
                  </select>
                </th>
              </tr>
            </thead>
            <tbody>
              {filteredAccounts.map((account) => {
                const role = draft[account.id] ?? account.role;
                const selectId = `account-role-${account.id}`;
                return (
                  <tr key={account.id}>
                    <td>{account.id}</td>
                    <td>{account.name}</td>
                    <td>Подсказка: {ROLE_LABELS[account.hint]}</td>
                    <td>
                      <label htmlFor={selectId}>Роль счёта {account.id}</label>
                      <select
                        id={selectId}
                        value={role}
                        onChange={(event) =>
                          setDraft((previous) => ({
                            ...previous,
                            [account.id]: event.target.value as RoleName,
                          }))
                        }
                      >
                        {ROLE_OPTIONS.map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </select>
                    </td>
                  </tr>
                );
              })}
              {filteredAccounts.length === 0 ? (
                <tr>
                  <td colSpan={4}>Нет счетов, подходящих под фильтр.</td>
                </tr>
              ) : null}
            </tbody>
          </table>
          <p className="filter-summary" role="status" aria-live="polite">
            Показано {filteredAccounts.length} из {accounts.length}
          </p>
        </>
      )}
      <div className="role-actions">
        <button
          type="button"
          onClick={() => void save()}
          disabled={saving || accounts.length === 0}
        >
          {saving ? "Сохранение…" : "Сохранить разметку"}
        </button>
        <button
          type="button"
          onClick={resetFilters}
          disabled={accounts.length === 0}
        >
          Сбросить фильтры
        </button>
      </div>
      {message ? <p role="status">{message}</p> : null}
      {error ? <p role="alert">{error}</p> : null}
    </section>
  );
}

export default AccountRoleEditor;
