import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { AppShell } from "./components/AppShell";
import { DepositsPage } from "./pages/DepositsPage";
import { ImportPage } from "./pages/ImportPage";
import { PassiveIncomePage } from "./pages/PassiveIncomePage";
import { ResultPage } from "./pages/ResultPage";
import { SettingsPage } from "./pages/SettingsPage";
import type { PageId, Scope, StatusResponse } from "./types";

export type { PageId, Scope } from "./types";

export default function App() {
  const [status, setStatus] = useState<StatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [scope, setScope] = useState<Scope>("portfolio");
  const [page, setPage] = useState<PageId>("import");

  const loadStatus = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const next = await api.status();
      setStatus(next);
      if (!next.loaded) {
        setPage("import");
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Не удалось загрузить состояние сервера.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  if (status === null) {
    if (loading) {
      return (
        <main className="app-loading" role="status">
          Загрузка…
        </main>
      );
    }
    return (
      <main className="app-error" role="alert">
        <p>Не удалось загрузить состояние приложения: {error ?? "неизвестная ошибка"}.</p>
        <button type="button" onClick={() => void loadStatus()}>
          Повторить
        </button>
      </main>
    );
  }

  const baseCurrency =
    status.base_currency ?? status.report?.base_currency ?? "RUB";
  const pageProps = {
    scope,
    onScopeChange: setScope,
    reload: loadStatus,
    baseCurrency,
  };

  let content;
  switch (page) {
    case "import":
      content = <ImportPage {...pageProps} />;
      break;
    case "result":
      content = <ResultPage {...pageProps} />;
      break;
    case "passive":
      content = <PassiveIncomePage {...pageProps} />;
      break;
    case "deposits":
      content = <DepositsPage {...pageProps} />;
      break;
    case "settings":
      content = <SettingsPage {...pageProps} />;
      break;
  }

  const hasWarnings = Boolean(status.report && status.report.warnings?.length);

  return (
    <AppShell
      page={page}
      onPage={setPage}
      loaded={status.loaded}
      scope={scope}
      onScope={setScope}
      hasWarnings={hasWarnings}
      onReload={loadStatus}
    >
      {error ? (
        <div className="app-error-banner" role="alert">
          <p>Не удалось загрузить состояние приложения: {error}.</p>
          <button type="button" onClick={() => void loadStatus()}>
            Повторить
          </button>
        </div>
      ) : null}
      {loading ? (
        <p className="app-refreshing" role="status">
          Обновление…
        </p>
      ) : null}
      {content}
    </AppShell>
  );
}
