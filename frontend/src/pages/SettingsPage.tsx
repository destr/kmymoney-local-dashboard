import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { AccountRoleEditor } from "../components/AccountRoleEditor";
import type { AccountItem, PageProps } from "../types";

function errorText(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

export function SettingsPage({ reload }: PageProps) {
  const [accounts, setAccounts] = useState<AccountItem[]>([]);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [accountsError, setAccountsError] = useState<string | null>(null);
  const [loadingAccounts, setLoadingAccounts] = useState(true);
  const [busy, setBusy] = useState<"clear" | "reset" | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const accountsRequest = useRef(0);

  const loadAccounts = useCallback(async () => {
    const id = ++accountsRequest.current;
    try {
      const pending = api.accounts() as
        | ReturnType<typeof api.accounts>
        | undefined;
      if (!pending) {
        if (id === accountsRequest.current) {
          setLoadingAccounts(false);
        }
        return;
      }
      const response = await Promise.resolve(pending);
      if (id !== accountsRequest.current) {
        return;
      }
      if (response) {
        setAccounts(response.accounts ?? []);
        setWarnings(response.warnings ?? []);
      }
      setAccountsError(null);
    } catch (err) {
      if (id !== accountsRequest.current) {
        return;
      }
      setAccountsError(
        errorText(err, "Не удалось загрузить список счетов."),
      );
    } finally {
      if (id === accountsRequest.current) {
        setLoadingAccounts(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadAccounts();
    return () => {
      accountsRequest.current += 1;
    };
  }, [loadAccounts]);

  const triggerReload = async (): Promise<void> => {
    try {
      await Promise.resolve(reload?.());
    } catch (err) {
      setActionError(
        errorText(err, "Не удалось обновить состояние приложения."),
      );
    }
  };

  const clearSession = async (): Promise<void> => {
    const confirmed = window.confirm(
      "Очистить текущую сессию? Загруженный файл будет удалён из памяти.",
    );
    if (!confirmed) {
      return;
    }
    setBusy("clear");
    setMessage(null);
    setActionError(null);
    try {
      await Promise.resolve(api.clearSession());
      setAccounts([]);
      setWarnings([]);
      setAccountsError(null);
      setMessage("Сессия очищена.");
      await triggerReload();
    } catch (err) {
      setActionError(errorText(err, "Не удалось очистить сессию."));
    } finally {
      setBusy(null);
    }
  };

  const resetSettings = async (): Promise<void> => {
    const confirmed = window.confirm(
      "Сбросить настройки? Роли счетов и параметры вкладов будут удалены.",
    );
    if (!confirmed) {
      return;
    }
    setBusy("reset");
    setMessage(null);
    setActionError(null);
    try {
      const response = await Promise.resolve(api.resetConfig());
      if (response) {
        setAccounts((previous) =>
          previous.map((account) => {
            const role = response.roles?.[account.id];
            if (
              role === "portfolio" ||
              role === "deposit" ||
              role === "other"
            ) {
              return { ...account, role };
            }
            return account;
          }),
        );
        setWarnings(response.warnings ?? []);
        setAccountsError(null);
      }
      setMessage("Настройки сброшены.");
      await triggerReload();
    } catch (err) {
      setActionError(errorText(err, "Не удалось сбросить настройки."));
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="page settings-page">
      <h2>Настройки</h2>

      {loadingAccounts ? (
        <p role="status">Загрузка счетов…</p>
      ) : null}
      {accountsError ? <p role="alert">{accountsError}</p> : null}
      {!loadingAccounts ? (
        <AccountRoleEditor accounts={accounts} warnings={warnings} />
      ) : null}

      <section className="privacy-note" aria-labelledby="privacy-heading">
        <h3 id="privacy-heading">Приватность</h3>
        <p>
          На диске хранится только config.json с правами 0600: роли счетов,
          параметры вкладов и пользовательские настройки. Суммы, описания
          операций и персональные данные не сохраняются.
        </p>
      </section>

      <section
        className="danger-actions"
        aria-labelledby="danger-actions-heading"
      >
        <h3 id="danger-actions-heading">Опасные действия</h3>
        <button
          type="button"
          onClick={() => void clearSession()}
          disabled={busy !== null}
        >
          {busy === "clear" ? "Очистка…" : "Очистить сессию"}
        </button>
        <button
          type="button"
          onClick={() => void resetSettings()}
          disabled={busy !== null}
        >
          {busy === "reset" ? "Сброс…" : "Сбросить настройки"}
        </button>
      </section>

      {message ? <p role="status">{message}</p> : null}
      {actionError ? <p role="alert">{actionError}</p> : null}
    </section>
  );
}

export default SettingsPage;
