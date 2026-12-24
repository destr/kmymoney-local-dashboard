import { DASH, formatDate, formatMoney } from "../format";
import type { CalendarEvent } from "../types";

export const EVENT_KIND_LABELS: Record<string, string> = {
  dividend: "Дивиденд",
  coupon: "Купон",
  deposit_interest: "Проценты по вкладу",
  deposit_end: "Окончание вклада",
};

export function eventKindLabel(kind: string): string {
  return EVENT_KIND_LABELS[kind] ?? kind;
}

function sourceLabel(source: string): string {
  if (source === "history") {
    return "История";
  }
  if (source === "params") {
    return "Параметры";
  }
  return source || DASH;
}

export function eventStatusLabel(status: string): string {
  if (status === "estimate") {
    return "Оценка";
  }
  if (status === "fact") {
    return "Факт";
  }
  return status || DASH;
}

export interface EventCalendarProps {
  events: CalendarEvent[];
  currency?: string;
}

export function EventCalendar({
  events,
  currency = "RUB",
}: EventCalendarProps) {
  const sorted = [...(Array.isArray(events) ? events : [])].sort((left, right) => {
    if (left.date !== right.date) {
      return left.date < right.date ? -1 : 1;
    }
    if (left.kind !== right.kind) {
      return left.kind < right.kind ? -1 : 1;
    }
    if (left.entity_id !== right.entity_id) {
      return left.entity_id < right.entity_id ? -1 : 1;
    }
    return 0;
  });

  return (
    <section className="event-calendar" aria-labelledby="calendar-heading">
      <h3 id="calendar-heading">Календарь событий</h3>
      {sorted.length === 0 ? (
        <p>Событий в календаре нет.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Дата</th>
              <th>Тип</th>
              <th>Сущность</th>
              <th>Сумма</th>
              <th>Источник</th>
              <th>Статус</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((event, index) => (
              <tr
                key={`${event.date}-${event.kind}-${event.entity_type}-${event.entity_id}-${index}`}
                data-status={event.status}
              >
                <td>{formatDate(event.date)}</td>
                <td>{eventKindLabel(event.kind)}</td>
                <td>
                  <div>{event.name}</div>
                  <div className="muted">{event.entity_id}</div>
                </td>
                <td>{formatMoney(event.amount, currency)}</td>
                <td>{sourceLabel(event.source)}</td>
                <td>
                  <span className="badge">{eventStatusLabel(event.status)}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export default EventCalendar;
