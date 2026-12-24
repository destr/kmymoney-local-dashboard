import { useEffect, useState } from "react";
import { api } from "../api";
import { AccountRoleEditor } from "../components/AccountRoleEditor";
import { ImportPanel } from "../components/ImportPanel";
import type { AccountItem, ImportReport, Scope } from "../types";

export interface ImportPageProps {
  scope?: Scope;
  onScopeChange?: (scope: Scope) => void;
  reload?: () => void | Promise<void>;
  onReload?: () => void | Promise<void>;
}

function errorText(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

export function ImportPage({ onReload, reload }: ImportPageProps) {
  const reloadStatus = onReload ?? reload;
  const [report, setReport] = useState<ImportReport | null>(null);
  const [accounts, setAccounts] = useState<AccountItem[]>([]);
  const [accountsWarnings, setAccountsWarnings] = useState<string[]>([]);
  const [accountsError, setAccountsError] = useState<string | null>(null);
  const [sessionMessage, setSessionMessage] = useState<string | null>(null);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [clearing, setClearing] = useState(false);

  useEffect(() => {
    let active = true;
    Promise.resolve(api.accounts())
      .then((response) => {
        if (!active || !response) {
          return;
        }
        setAccounts(response.accounts);
        setAccountsWarnings(response.warnings);
        setAccountsError(null);
      })
      .catch(() => {
        // No loaded session yet; accounts appear after a successful import.
      });
    return () => {
      active = false;
    };
  }, []);

  const loadAccounts = async (): Promise<void> => {
    try {
      const response = await Promise.resolve(api.accounts());
      if (!response) {
        return;
      }
      setAccounts(response.accounts);
      setAccountsWarnings(response.warnings);
      setAccountsError(null);
    } catch (err) {
      setAccountsError(
        errorText(err, "Не удалось загрузить список счетов."),
      );
    }
  };

  const triggerReload = async (): Promise<void> => {
    try {
      await reloadStatus?.();
    } catch (err) {
      setSessionError(
        errorText(err, "Не удалось обновить состояние приложения."),
      );
    }
  };

  const handleImported = async (next: ImportReport): Promise<void> => {
    await loadAccounts();
    setReport(next);
    setSessionMessage(null);
    setSessionError(null);
    void triggerReload();
  };

  const clearSession = async (): Promise<void> => {
    setClearing(true);
    setSessionMessage(null);
    setSessionError(null);
    try {
      await Promise.resolve(api.clearSession());
      setReport(null);
      setAccounts([]);
      setAccountsWarnings([]);
      setAccountsError(null);
      setSessionMessage("Сессия очищена.");
      await triggerReload();
    } catch (err) {
      setSessionError(
        errorText(err, "Не удалось очистить сессию."),
      );
    } finally {
      setClearing(false);
    }
  };

  return (
    <section className="page">
      <h2>Импорт</h2>
      <ImportPanel report={report} onImported={handleImported} />
      <div className="session-actions">
        <button
          type="button"
          onClick={() => void clearSession()}
          disabled={clearing}
        >
          {clearing ? "Очистка…" : "Очистить сессию"}
        </button>
      </div>
      {sessionMessage ? <p role="status">{sessionMessage}</p> : null}
      {sessionError ? <p role="alert">{sessionError}</p> : null}
      {accountsError ? <p role="alert">{accountsError}</p> : null}
      {accounts.length > 0 ? (
        <AccountRoleEditor accounts={accounts} warnings={accountsWarnings} />
      ) : null}
    </section>
  );
}

export default ImportPage;
