import { useState } from "react";
import type { ChangeEvent, DragEvent } from "react";
import { api } from "../api";
import { formatDate, formatNumber } from "../format";
import type { ImportReport } from "../types";

const COUNT_LABELS: Record<string, string> = {
  accounts: "Счетов",
  securities: "Бумаг",
  transactions: "Операций",
  prices: "Котировок",
  payees: "Контрагентов",
  currencies: "Валют",
  categories: "Категорий",
};

function errorText(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

function periodText(report: ImportReport): string {
  if (!report.data_min && !report.data_max) {
    return "Нет датированных данных";
  }
  return `${formatDate(report.data_min)} — ${formatDate(report.data_max)}`;
}

export interface ImportPanelProps {
  report: ImportReport | null;
  onImported: (report: ImportReport) => void | Promise<void>;
}

export function ImportPanel({ report, onImported }: ImportPanelProps) {
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const upload = async (file: File | undefined) => {
    if (!file) {
      return;
    }
    if (!file.name.toLowerCase().endsWith(".kmy")) {
      setError("Выберите файл с расширением .kmy.");
      return;
    }
    setUploading(true);
    setError(null);
    try {
      const next = await Promise.resolve(api.importFile(file));
      if (!next) {
        return;
      }
      await onImported(next);
    } catch (err) {
      setError(
        errorText(err, "Не удалось импортировать файл. Проверьте формат .kmy."),
      );
    } finally {
      setUploading(false);
    }
  };

  const onInputChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    void upload(file);
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    const files = Array.from(event.dataTransfer?.files ?? []);
    void upload(files[0]);
  };

  return (
    <section className="import-panel" aria-labelledby="import-panel-heading">
      <h3 id="import-panel-heading">Загрузка файла</h3>
      <div
        className="drop-zone"
        onDragOver={(event) => event.preventDefault()}
        onDrop={onDrop}
      >
        <p>Перетащите файл .kmy сюда или выберите файл кнопкой ниже.</p>
        <label htmlFor="kmy-file-input">Файл KMyMoney .kmy</label>
        <input
          id="kmy-file-input"
          type="file"
          accept=".kmy"
          onChange={onInputChange}
          disabled={uploading}
        />
      </div>
      {uploading ? (
        <p role="status">Загрузка файла…</p>
      ) : null}
      {error ? <p role="alert">{error}</p> : null}

      {report ? (
        <section
          className="import-summary"
          aria-labelledby="import-summary-heading"
        >
          <h3 id="import-summary-heading">Сводка импорта</h3>
          <dl>
            <div>
              <dt>Период данных</dt>
              <dd>{periodText(report)}</dd>
            </div>
            <div>
              <dt>Базовая валюта</dt>
              <dd>
                <span>{report.base_currency}</span>
              </dd>
            </div>
          </dl>
          <h4>Счётчики</h4>
          <ul className="count-list">
            {Object.entries(report.counts).map(([key, value]) => (
              <li key={key}>
                <span>{COUNT_LABELS[key] ?? key}</span>{" "}
                <span>{formatNumber(value)}</span>
              </li>
            ))}
          </ul>
          <h4>Действия</h4>
          <ul className="action-list">
            {Object.entries(report.action_counts).map(([key, value]) => (
              <li key={key}>
                <span>{key}</span>{" "}
                <span>{formatNumber(value)}</span>
              </li>
            ))}
          </ul>
          {report.warnings.length > 0 ? (
            <div className="warnings" role="status">
              <h4>Предупреждения</h4>
              <ul>
                {report.warnings.map((warning, index) => (
                  <li key={`${index}-${warning}`}>{warning}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </section>
      ) : null}
    </section>
  );
}

export default ImportPanel;
