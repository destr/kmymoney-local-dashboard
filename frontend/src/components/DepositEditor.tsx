import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import type {
  DepositFrequency,
  DepositParams,
  DepositParamsInput,
} from "../types";

export const DEPOSIT_FREQUENCY_OPTIONS: ReadonlyArray<{
  value: DepositFrequency;
  label: string;
}> = [
  { value: "monthly", label: "Ежемесячно" },
  { value: "quarterly", label: "Ежеквартально" },
  { value: "semiannual", label: "Раз в полгода" },
  { value: "end", label: "В конце срока" },
];

export const DEPOSIT_FREQUENCY_LABELS: Record<DepositFrequency, string> = {
  monthly: "Ежемесячно",
  quarterly: "Ежеквартально",
  semiannual: "Раз в полгода",
  end: "В конце срока",
};

function errorText(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

interface FormErrors {
  rate?: string;
  start?: string;
  end?: string;
}

function validate(
  rate: string,
  start: string,
  end: string,
): { errors: FormErrors; normalizedRate: string } {
  const errors: FormErrors = {};
  const normalizedRate = rate.trim().replace(",", ".");
  const numericRate = Number(normalizedRate);
  if (
    normalizedRate === "" ||
    !Number.isFinite(numericRate) ||
    numericRate <= 0
  ) {
    errors.rate = "Укажите ставку больше 0.";
  }
  if (!start) {
    errors.start = "Укажите дату начала.";
  }
  if (!end) {
    errors.end = "Укажите дату окончания.";
  }
  if (start && end && end <= start) {
    errors.end = "Дата окончания должна быть позже даты начала.";
  }
  return { errors, normalizedRate };
}

export interface DepositEditorProps {
  accountId: string;
  value: DepositParams | null;
  onSubmit: (params: DepositParamsInput) => void | Promise<void>;
  onCancel: () => void;
}

export function DepositEditor({
  accountId,
  value,
  onSubmit,
  onCancel,
}: DepositEditorProps) {
  const [rate, setRate] = useState(value?.rate_annual ?? "");
  const [startDate, setStartDate] = useState(value?.start_date ?? "");
  const [endDate, setEndDate] = useState(value?.end_date ?? "");
  const [frequency, setFrequency] = useState<DepositFrequency>(
    value?.frequency ?? "monthly",
  );
  const [capitalization, setCapitalization] = useState(
    value?.capitalization ?? false,
  );
  const [note, setNote] = useState(value?.note ?? "");
  const [errors, setErrors] = useState<FormErrors>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    setRate(value?.rate_annual ?? "");
    setStartDate(value?.start_date ?? "");
    setEndDate(value?.end_date ?? "");
    setFrequency(value?.frequency ?? "monthly");
    setCapitalization(value?.capitalization ?? false);
    setNote(value?.note ?? "");
    setErrors({});
    setSubmitError(null);
  }, [accountId, value]);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const { errors: nextErrors, normalizedRate } = validate(
      rate,
      startDate,
      endDate,
    );
    setErrors(nextErrors);
    setSubmitError(null);
    if (Object.keys(nextErrors).length > 0) {
      return;
    }
    setSubmitting(true);
    try {
      await onSubmit({
        rate_annual: normalizedRate,
        start_date: startDate,
        end_date: endDate,
        frequency,
        capitalization,
        note: note.trim(),
      });
    } catch (err) {
      setSubmitError(
        errorText(err, "Не удалось сохранить параметры вклада."),
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form
      className="deposit-editor"
      aria-label={`Параметры вклада ${accountId}`}
      onSubmit={(event) => void handleSubmit(event)}
      noValidate
    >
      <h3>Параметры вклада: {accountId}</h3>
      <div className="form-field">
        <label htmlFor="deposit-rate">Ставка, % годовых</label>
        <input
          id="deposit-rate"
          type="text"
          inputMode="decimal"
          value={rate}
          onChange={(event) => setRate(event.target.value)}
          required
          aria-invalid={Boolean(errors.rate)}
        />
        {errors.rate ? <p role="alert">{errors.rate}</p> : null}
      </div>
      <div className="form-field">
        <label htmlFor="deposit-start">Дата начала</label>
        <input
          id="deposit-start"
          type="date"
          value={startDate}
          onChange={(event) => setStartDate(event.target.value)}
          required
          aria-invalid={Boolean(errors.start)}
        />
        {errors.start ? <p role="alert">{errors.start}</p> : null}
      </div>
      <div className="form-field">
        <label htmlFor="deposit-end">Дата окончания</label>
        <input
          id="deposit-end"
          type="date"
          value={endDate}
          onChange={(event) => setEndDate(event.target.value)}
          required
          aria-invalid={Boolean(errors.end)}
        />
        {errors.end ? <p role="alert">{errors.end}</p> : null}
      </div>
      <div className="form-field">
        <label htmlFor="deposit-frequency">Периодичность выплаты</label>
        <select
          id="deposit-frequency"
          value={frequency}
          onChange={(event) =>
            setFrequency(event.target.value as DepositFrequency)
          }
        >
          {DEPOSIT_FREQUENCY_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </div>
      <div className="form-field checkbox-field">
        <label htmlFor="deposit-capitalization">
          <input
            id="deposit-capitalization"
            type="checkbox"
            checked={capitalization}
            onChange={(event) => setCapitalization(event.target.checked)}
          />
          Капитализация
        </label>
      </div>
      <div className="form-field">
        <label htmlFor="deposit-note">Заметка</label>
        <textarea
          id="deposit-note"
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </div>
      {submitError ? <p role="alert">{submitError}</p> : null}
      <div className="form-actions">
        <button type="submit" disabled={submitting}>
          {submitting ? "Сохранение…" : "Сохранить"}
        </button>
        <button type="button" onClick={onCancel} disabled={submitting}>
          Отмена
        </button>
      </div>
    </form>
  );
}

export default DepositEditor;
