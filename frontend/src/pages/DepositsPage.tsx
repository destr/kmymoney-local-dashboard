import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import {
  DEPOSIT_FREQUENCY_LABELS,
  DepositEditor,
} from "../components/DepositEditor";
import { DASH, formatDate, formatMoney, formatNumber } from "../format";
import type {
  DepositParams,
  DepositParamsInput,
  DepositRow,
  DepositsResponse,
  PageProps,
} from "../types";

const STATUS_LABELS: Record<string, string> = {
  ok: "Актуально",
  estimate_by_history: "Оценка по истории",
  no_history: "Нет данных",
  no_params: "Нет параметров",
  matured: "Срок истёк",
};

function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status;
}

function errorText(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

function daysUntil(asOf: string, endDate: string): number | null {
  const start = Date.parse(`${asOf}T00:00:00Z`);
  const end = Date.parse(`${endDate}T00:00:00Z`);
  if (!Number.isFinite(start) || !Number.isFinite(end)) {
    return null;
  }
  return Math.round((end - start) / 86_400_000);
}

interface EditorState {
  accountId: string;
  value: DepositParams | null;
}

function DepositCard({
  item,
  asOf,
  currency,
  deleting,
  onEdit,
  onDelete,
}: {
  item: DepositRow;
  asOf: string;
  currency: string;
  deleting: boolean;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const params = item.params;
  const rawDays = params ? daysUntil(asOf, params.end_date) : null;
  const days = rawDays === null ? null : Math.max(0, rawDays);
  const headingId = `deposit-${item.account_id}-heading`;

  return (
    <article className="card deposit-card" aria-labelledby={headingId}>
      <header className="deposit-header">
        <h3 id={headingId}>{item.name}</h3>
        <span className="muted">{item.account_id}</span>
        <span className="badge">{statusLabel(item.status)}</span>
      </header>
      <dl className="deposit-fields">
        <div>
          <dt>Баланс</dt>
          <dd>{formatMoney(item.balance, currency)}</dd>
        </div>
        <div>
          <dt>Ставка</dt>
          <dd>{params ? `${params.rate_annual} % годовых` : DASH}</dd>
        </div>
        <div>
          <dt>Срок</dt>
          <dd>
            {params
              ? `${formatDate(params.start_date)} — ${formatDate(params.end_date)}`
              : DASH}
          </dd>
        </div>
        <div>
          <dt>Периодичность выплаты</dt>
          <dd>
            {params ? DEPOSIT_FREQUENCY_LABELS[params.frequency] : DASH}
          </dd>
        </div>
        <div>
          <dt>Капитализация</dt>
          <dd>
            {params ? (params.capitalization ? "Да" : "Нет") : DASH}
          </dd>
        </div>
        <div>
          <dt>Заметка</dt>
          <dd>{params && params.note ? params.note : DASH}</dd>
        </div>
        <div>
          <dt>Дней до окончания</dt>
          <dd>{days === null ? DASH : formatNumber(days)}</dd>
        </div>
        <div>
          <dt>Фактические проценты за 12 месяцев</dt>
          <dd>{formatMoney(item.actual_trailing_gross, currency)}</dd>
        </div>
        <div>
          <dt>Прогноз процентов на 12 месяцев (оценка)</dt>
          <dd>{formatMoney(item.forecast_12m_gross, currency)}</dd>
        </div>
      </dl>
      <div className="deposit-actions">
        <button type="button" onClick={onEdit}>
          {params ? "Изменить параметры" : "Добавить параметры"}
        </button>
        {params ? (
          <button type="button" onClick={onDelete} disabled={deleting}>
            {deleting ? "Удаление…" : "Удалить параметры"}
          </button>
        ) : null}
      </div>
    </article>
  );
}

export function DepositsPage({ reload, baseCurrency }: PageProps) {
  const currency = baseCurrency ?? "RUB";
  const [data, setData] = useState<DepositsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const requestId = useRef(0);

  const loadDeposits = useCallback(async () => {
    const id = ++requestId.current;
    setLoading(true);
    try {
      const pending = api.deposits() as
        | ReturnType<typeof api.deposits>
        | undefined;
      if (!pending) {
        if (id === requestId.current) {
          setLoading(false);
        }
        return;
      }
      const response = await Promise.resolve(pending);
      if (id !== requestId.current) {
        return;
      }
      if (response) {
        setData(response);
      }
      setError(null);
    } catch (err) {
      if (id !== requestId.current) {
        return;
      }
      setError(errorText(err, "Не удалось загрузить вклады."));
    } finally {
      if (id === requestId.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadDeposits();
    return () => {
      requestId.current += 1;
    };
  }, [loadDeposits]);

  const refreshAll = async (): Promise<void> => {
    await loadDeposits();
    try {
      await Promise.resolve(reload?.());
    } catch (err) {
      setActionError(
        errorText(err, "Не удалось обновить состояние приложения."),
      );
    }
  };

  const handleSubmit = async (
    accountId: string,
    params: DepositParamsInput,
  ): Promise<void> => {
    await Promise.resolve(api.saveDeposit(accountId, params));
    setEditor(null);
    setActionError(null);
    await refreshAll();
  };

  const handleDelete = async (item: DepositRow): Promise<void> => {
    const confirmed = window.confirm(
      `Удалить параметры вклада «${item.name}»?`,
    );
    if (!confirmed) {
      return;
    }
    setDeletingId(item.account_id);
    setActionError(null);
    try {
      await Promise.resolve(api.deleteDeposit(item.account_id));
      if (editor?.accountId === item.account_id) {
        setEditor(null);
      }
      await refreshAll();
    } catch (err) {
      setActionError(
        errorText(err, "Не удалось удалить параметры вклада."),
      );
    } finally {
      setDeletingId(null);
    }
  };

  const items = data?.items ?? [];

  return (
    <section className="page deposits-page">
      <h2>Вклады</h2>
      {data ? (
        <p className="muted">Данные на {formatDate(data.as_of)}</p>
      ) : null}
      {loading ? <p role="status">Загрузка вкладов…</p> : null}
      {error ? <p role="alert">{error}</p> : null}
      {actionError ? <p role="alert">{actionError}</p> : null}

      {data ? (
        items.length === 0 ? (
          <p>Нет вкладов — отметьте счёт как «Вклад» в настройках</p>
        ) : (
          <ul className="deposits-list">
            {items.map((item) => (
              <li key={item.account_id}>
                <DepositCard
                  item={item}
                  asOf={data.as_of}
                  currency={currency}
                  deleting={deletingId === item.account_id}
                  onEdit={() =>
                    setEditor({
                      accountId: item.account_id,
                      value: item.params,
                    })
                  }
                  onDelete={() => void handleDelete(item)}
                />
              </li>
            ))}
          </ul>
        )
      ) : null}

      {editor ? (
        <DepositEditor
          key={editor.accountId}
          accountId={editor.accountId}
          value={editor.value}
          onSubmit={(params) => handleSubmit(editor.accountId, params)}
          onCancel={() => setEditor(null)}
        />
      ) : null}
    </section>
  );
}

export default DepositsPage;
