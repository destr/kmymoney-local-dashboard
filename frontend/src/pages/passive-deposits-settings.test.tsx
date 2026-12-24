import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DepositsPage } from "./DepositsPage";
import { PassiveIncomePage } from "./PassiveIncomePage";
import { SettingsPage } from "./SettingsPage";
import type {
  AccountItem,
  AccountsResponse,
  DepositRow,
  DrilldownResponse,
  PassiveIncomeResponse,
} from "../types";

const { mockApi, ApiErrorMock } = vi.hoisted(() => {
  class ApiErrorMock extends Error {
    status: number;

    constructor(message: string, status: number) {
      super(message);
      this.name = "ApiError";
      this.status = status;
    }
  }
  return {
    ApiErrorMock,
    mockApi: {
      status: vi.fn(),
      accounts: vi.fn(),
      importFile: vi.fn(),
      saveRoles: vi.fn(),
      result: vi.fn(),
      resultDrilldown: vi.fn(),
      passiveIncome: vi.fn(),
      passiveDrilldown: vi.fn(),
      deposits: vi.fn(),
      saveDeposit: vi.fn(),
      deleteDeposit: vi.fn(),
      clearSession: vi.fn(),
      resetConfig: vi.fn(),
    },
  };
});

vi.mock("../api", () => ({ api: mockApi, ApiError: ApiErrorMock }));

const passiveReportFixture: PassiveIncomeResponse = {
  as_of: "2026-12-23",
  fact_window_start: "2025-12-24",
  forecast_window_end: "2027-12-23",
  facts: {
    trailing_gross: "144000.00",
    trailing_net: "130000.00",
    trailing_tax: "14000.00",
    trailing_fees: "0.00",
    dividends_gross: "72000.00",
    coupons_gross: "36000.00",
    deposit_interest_gross: "36000.00",
    monthly_average_gross: "12000.00",
    monthly: [
      {
        month: "2025-12",
        gross: "12000.00",
        net: "11000.00",
        tax: "1000.00",
        status: "fact",
      },
      {
        month: "2026-01",
        gross: "15000.00",
        net: "14000.00",
        tax: "1000.00",
        status: "fact",
      },
    ],
  },
  forecast: {
    gross_total: "180000.00",
    monthly: [
      {
        month: "2027-01",
        gross: "20000.00",
        net: null,
        tax: "0.00",
        status: "estimate",
      },
      {
        month: "2027-02",
        gross: "22000.00",
        net: null,
        tax: "0.00",
        status: "estimate",
      },
    ],
    calendar: [
      {
        date: "2027-02-10",
        kind: "dividend",
        entity_type: "security",
        entity_id: "E_LATE",
        name: "Лукойл",
        amount: "5000.00",
        status: "estimate",
        source: "history",
      },
      {
        date: "2027-01-15",
        kind: "deposit_interest",
        entity_type: "deposit",
        entity_id: "A_DEP",
        name: "Вклад",
        amount: "1200.00",
        status: "estimate",
        source: "params",
      },
      {
        date: "2027-03-01",
        kind: "deposit_end",
        entity_type: "deposit",
        entity_id: "A_DEP",
        name: "Вклад",
        amount: "100000.00",
        status: "estimate",
        source: "params",
      },
      {
        date: "2026-12-30",
        kind: "coupon",
        entity_type: "security",
        entity_id: "E_BOND",
        name: "ОФЗ",
        amount: "800.00",
        status: "estimate",
        source: "history",
      },
    ],
  },
  items: [
    {
      entity_type: "security",
      entity_id: "E_DIV",
      name: "Газпром",
      kind: "dividend",
      payments_per_year: 4,
      last_payment_date: "2026-10-01",
      last_payment_gross: "5000.00",
      trailing_gross: "20000.00",
      trailing_net: "18000.00",
      trailing_tax: "2000.00",
      yield_on_cost: "0.125",
      next_expected_date: "2027-01-01",
      next_expected_gross: "5500.00",
      forecast_12m_gross: "20000.00",
      status: "estimate_by_history",
    },
    {
      entity_type: "security",
      entity_id: "E_NEW",
      name: "Новая бумага",
      kind: "none",
      payments_per_year: null,
      last_payment_date: null,
      last_payment_gross: null,
      trailing_gross: "0.00",
      trailing_net: "0.00",
      trailing_tax: "0.00",
      yield_on_cost: null,
      next_expected_date: null,
      next_expected_gross: null,
      forecast_12m_gross: "0.00",
      status: "no_history",
    },
    {
      entity_type: "deposit",
      entity_id: "A_DEP",
      name: "Накопительный вклад",
      kind: "deposit_interest",
      payments_per_year: 12,
      last_payment_date: "2026-12-01",
      last_payment_gross: "1000.00",
      trailing_gross: "12000.00",
      trailing_net: "12000.00",
      trailing_tax: "0.00",
      yield_on_cost: null,
      next_expected_date: null,
      next_expected_gross: null,
      forecast_12m_gross: "0.00",
      status: "no_params",
    },
    {
      entity_type: "deposit",
      entity_id: "A_OLD",
      name: "Старый вклад",
      kind: "deposit_interest",
      payments_per_year: 1,
      last_payment_date: "2025-12-01",
      last_payment_gross: "1000.00",
      trailing_gross: "0.00",
      trailing_net: "0.00",
      trailing_tax: "0.00",
      yield_on_cost: "0.1",
      next_expected_date: null,
      next_expected_gross: null,
      forecast_12m_gross: "0.00",
      status: "matured",
    },
  ],
  warnings: ["Предупреждение пассивного дохода"],
};

const emptyPassiveReport: PassiveIncomeResponse = {
  ...passiveReportFixture,
  facts: {
    ...passiveReportFixture.facts,
    trailing_gross: "0.00",
    trailing_net: "0.00",
    trailing_tax: "0.00",
    trailing_fees: "0.00",
    dividends_gross: "0.00",
    coupons_gross: "0.00",
    deposit_interest_gross: "0.00",
    monthly_average_gross: "0.00",
    monthly: [],
  },
  forecast: {
    gross_total: "0.00",
    monthly: [],
    calendar: [],
  },
  items: [],
  warnings: [],
};

const passiveDrilldownFixture: DrilldownResponse = {
  rows: [
    {
      date: "2026-05-15",
      account_id: "A_BROKER",
      entity_type: "security",
      entity_id: "E_DIV",
      operation_type: "Dividend",
      label: "Dividend E_DIV",
      shares: "10",
      price: "100.00",
      amount: "5000.00",
      fee: "0.00",
      tax: "500.00",
      tx_id: "T_DIV",
    },
  ],
  total: "5000.00",
};

const depositRowFixture: DepositRow = {
  account_id: "A_DEPOSIT",
  name: "Вклад Плюс",
  balance: "500000.00",
  actual_trailing_gross: "45000.00",
  forecast_12m_gross: "70000.00",
  params: {
    rate_annual: "12",
    start_date: "2026-01-01",
    end_date: "2027-12-23",
    frequency: "quarterly",
    capitalization: true,
    note: "Основной",
  },
  status: "ok",
};

const noParamsDepositRow: DepositRow = {
  account_id: "A_EMPTY",
  name: "Копилка",
  balance: "10000.00",
  actual_trailing_gross: "0.00",
  forecast_12m_gross: "0.00",
  params: null,
  status: "no_params",
};

const maturedDepositRow: DepositRow = {
  account_id: "A_OLD",
  name: "Закрытый вклад",
  balance: "0.00",
  actual_trailing_gross: "1500.00",
  forecast_12m_gross: "0.00",
  params: {
    rate_annual: "8",
    start_date: "2025-01-01",
    end_date: "2025-12-31",
    frequency: "end",
    capitalization: false,
    note: "",
  },
  status: "matured",
};

const accountsFixture: AccountItem[] = [
  {
    id: "A_SAVINGS",
    name: "Накопительный",
    parent_id: "",
    type_code: "2",
    currency: "RUB",
    opened: "2024-01-01",
    role: "portfolio",
    hint: "deposit",
  },
  {
    id: "A_BROKER",
    name: "Брокерский",
    parent_id: "",
    type_code: "7",
    currency: "RUB",
    opened: "2024-01-01",
    role: "portfolio",
    hint: "portfolio",
  },
];

const accountsResponseFixture: AccountsResponse = {
  accounts: accountsFixture,
  warnings: ["Предупреждение разметки"],
};

function deferred<T>() {
  let resolve: (value: T) => void = () => {};
  let reject: (reason?: unknown) => void = () => {};
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

beforeEach(() => {
  vi.clearAllMocks();
  mockApi.passiveIncome.mockResolvedValue(passiveReportFixture);
  mockApi.passiveDrilldown.mockResolvedValue(passiveDrilldownFixture);
  mockApi.deposits.mockResolvedValue({
    as_of: "2026-12-23",
    items: [depositRowFixture],
  });
  mockApi.saveDeposit.mockResolvedValue(depositRowFixture);
  mockApi.deleteDeposit.mockResolvedValue({ ok: true });
  mockApi.accounts.mockResolvedValue(accountsResponseFixture);
  mockApi.saveRoles.mockResolvedValue({
    roles: { A_SAVINGS: "portfolio", A_BROKER: "portfolio" },
    warnings: [],
  });
  mockApi.clearSession.mockResolvedValue({ ok: true });
  mockApi.resetConfig.mockResolvedValue({
    ok: true,
    roles: { A_SAVINGS: "other", A_BROKER: "other" },
    warnings: [],
  });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("PassiveIncomePage", () => {
  it("separates fact and forecast and drills down fact totals", async () => {
    render(
      <PassiveIncomePage
        scope="combined"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    expect(
      await screen.findByText("Факт за 12 месяцев (gross)"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Прогноз на 12 месяцев (оценка)"),
    ).toBeInTheDocument();
    expect(screen.getByText("Оценка по истории")).toBeInTheDocument();
    expect(screen.getAllByText("Оценка").length).toBeGreaterThan(0);

    const factCard = screen
      .getByText("Факт за 12 месяцев (gross)")
      .closest("article");
    const forecastCard = screen
      .getByText("Прогноз на 12 месяцев (оценка)")
      .closest("article");
    expect(factCard).not.toBeNull();
    expect(forecastCard).not.toBeNull();
    expect(within(factCard as HTMLElement).getByText("144 000,00 ₽")).toBeInTheDocument();
    expect(within(factCard as HTMLElement).queryByText("180 000,00 ₽")).not.toBeInTheDocument();
    expect(within(forecastCard as HTMLElement).getByText("180 000,00 ₽")).toBeInTheDocument();
    expect(within(forecastCard as HTMLElement).queryByText("144 000,00 ₽")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Дивиденды/ }));
    await waitFor(() =>
      expect(mockApi.passiveDrilldown).toHaveBeenCalledWith(
        expect.objectContaining({
          scope: "combined",
          start: "2025-12-24",
          end: "2026-12-23",
          kind: "dividend",
        }),
      ),
    );
    expect(mockApi.resultDrilldown).not.toHaveBeenCalled();
    expect(await screen.findByText("T_DIV")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Купоны/ }));
    await waitFor(() =>
      expect(mockApi.passiveDrilldown).toHaveBeenCalledWith(
        expect.objectContaining({ kind: "coupon" }),
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: /Проценты по вкладам/ }));
    await waitFor(() =>
      expect(mockApi.passiveDrilldown).toHaveBeenCalledWith(
        expect.objectContaining({ kind: "deposit_interest" }),
      ),
    );
  });

  it("renders fact breakdown, average month, warnings and item statuses", async () => {
    render(
      <PassiveIncomePage
        scope="portfolio"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    expect(
      await screen.findByText("Факт за 12 месяцев (gross)"),
    ).toBeInTheDocument();
    expect(screen.getByText("На руки (net)")).toBeInTheDocument();
    expect(screen.getByText("Удержанный налог")).toBeInTheDocument();
    const averageCard = screen
      .getByText("Средний месяц (gross)")
      .closest("article");
    expect(averageCard).not.toBeNull();
    expect(
      within(averageCard as HTMLElement).getByText("12 000,00 ₽"),
    ).toBeInTheDocument();
    expect(screen.getByText("130 000,00 ₽")).toBeInTheDocument();
    expect(screen.getByText("14 000,00 ₽")).toBeInTheDocument();
    expect(screen.getByText("Предупреждение пассивного дохода")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Дивиденды:/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Купоны:/ })).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /^Проценты по вкладам:/ }),
    ).toBeInTheDocument();

    const dividendRow = screen.getByText("Газпром").closest("tr");
    expect(dividendRow).not.toBeNull();
    expect(within(dividendRow as HTMLElement).getByText("12,50 %")).toBeInTheDocument();
    expect(within(dividendRow as HTMLElement).getByText("4 в год")).toBeInTheDocument();
    expect(within(dividendRow as HTMLElement).getByText("01.10.2026")).toBeInTheDocument();
    expect(within(dividendRow as HTMLElement).getByText("01.01.2027")).toBeInTheDocument();
    expect(within(dividendRow as HTMLElement).getByText("5 000,00 ₽")).toBeInTheDocument();
    expect(within(dividendRow as HTMLElement).getByText("Оценка по истории")).toBeInTheDocument();

    const newRow = screen.getByText("Новая бумага").closest("tr");
    expect(newRow).not.toBeNull();
    expect(within(newRow as HTMLElement).getByText("Нет данных")).toBeInTheDocument();
    expect(within(newRow as HTMLElement).getAllByText("—").length).toBeGreaterThan(0);

    expect(screen.getByText("Нет параметров")).toBeInTheDocument();
    expect(screen.getByText("Срок истёк")).toBeInTheDocument();
  });

  it("renders accessible monthly fact and forecast rows separately", async () => {
    render(
      <PassiveIncomePage
        scope="combined"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    await screen.findByText("Факт за 12 месяцев (gross)");
    const monthly = screen.getByRole("region", { name: "Доход по месяцам" });
    const monthlyTable = within(monthly).getByRole("table", {
      name: "Факт и прогноз по месяцам раздельно",
    });
    expect(
      within(monthlyTable).getByRole("columnheader", { name: "Факт" }),
    ).toBeInTheDocument();
    expect(
      within(monthlyTable).getByRole("columnheader", {
        name: "Прогноз (оценка)",
      }),
    ).toBeInTheDocument();

    const rows = within(monthly)
      .getAllByRole("row")
      .filter((row) => row.hasAttribute("data-status"));
    const factRows = rows.filter((row) => row.getAttribute("data-status") === "fact");
    const forecastRows = rows.filter(
      (row) => row.getAttribute("data-status") === "estimate",
    );
    expect(factRows).toHaveLength(2);
    expect(forecastRows).toHaveLength(2);

    expect(within(factRows[0]).getByText("12.2025")).toBeInTheDocument();
    expect(within(factRows[0]).getByText("12 000,00 ₽")).toBeInTheDocument();
    expect(within(factRows[0]).queryByText("20 000,00 ₽")).not.toBeInTheDocument();
    expect(within(factRows[1]).getByText("15 000,00 ₽")).toBeInTheDocument();

    expect(within(forecastRows[0]).getByText("01.2027")).toBeInTheDocument();
    expect(within(forecastRows[0]).getByText("20 000,00 ₽")).toBeInTheDocument();
    expect(within(forecastRows[0]).queryByText("12 000,00 ₽")).not.toBeInTheDocument();
    expect(within(forecastRows[1]).getByText("22 000,00 ₽")).toBeInTheDocument();
  });

  it("sorts calendar events with type labels, source and estimate status", async () => {
    render(
      <PassiveIncomePage
        scope="combined"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    await screen.findByText("Факт за 12 месяцев (gross)");
    const calendar = screen.getByRole("region", { name: "Календарь событий" });
    const bodyRows = within(calendar)
      .getAllByRole("row")
      .slice(1);
    expect(bodyRows).toHaveLength(4);
    expect(bodyRows.map((row) => row.querySelector("td")?.textContent)).toEqual([
      "30.12.2026",
      "15.01.2027",
      "10.02.2027",
      "01.03.2027",
    ]);
    expect(within(bodyRows[0]).getByText("Купон")).toBeInTheDocument();
    expect(within(bodyRows[0]).getByText("ОФЗ")).toBeInTheDocument();
    expect(within(bodyRows[0]).getByText("800,00 ₽")).toBeInTheDocument();
    expect(within(bodyRows[0]).getByText("История")).toBeInTheDocument();
    expect(within(bodyRows[0]).getByText("Оценка")).toBeInTheDocument();

    expect(within(bodyRows[1]).getByText("Проценты по вкладу")).toBeInTheDocument();
    expect(within(bodyRows[1]).getByText("Параметры")).toBeInTheDocument();
    expect(within(bodyRows[2]).getByText("Дивиденд")).toBeInTheDocument();
    expect(within(bodyRows[2]).getByText("10.02.2027")).toBeInTheDocument();
    expect(within(bodyRows[2]).getByText("Лукойл")).toBeInTheDocument();
    expect(within(bodyRows[2]).getByText("5 000,00 ₽")).toBeInTheDocument();
    expect(within(bodyRows[3]).getByText("Окончание вклада")).toBeInTheDocument();
    expect(within(bodyRows[3]).getByText("100 000,00 ₽")).toBeInTheDocument();
    expect(within(calendar).getAllByText("Оценка")).toHaveLength(4);
  });

  it("fetches on scope change and ignores stale responses", async () => {
    const first = deferred<PassiveIncomeResponse>();
    const second = deferred<PassiveIncomeResponse>();
    mockApi.passiveIncome
      .mockImplementationOnce(() => first.promise)
      .mockImplementationOnce(() => second.promise);

    const { rerender } = render(
      <PassiveIncomePage
        scope="portfolio"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    expect(mockApi.passiveIncome).toHaveBeenCalledWith("portfolio");
    rerender(
      <PassiveIncomePage
        scope="deposits"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    await waitFor(() =>
      expect(mockApi.passiveIncome).toHaveBeenCalledWith("deposits"),
    );

    await act(async () => {
      second.resolve({
        ...passiveReportFixture,
        facts: {
          ...passiveReportFixture.facts,
          trailing_gross: "222000.00",
        },
      });
    });
    expect(await screen.findByText("222 000,00 ₽")).toBeInTheDocument();

    await act(async () => {
      first.resolve({
        ...passiveReportFixture,
        facts: {
          ...passiveReportFixture.facts,
          trailing_gross: "111000.00",
        },
      });
    });
    expect(screen.queryByText("111 000,00 ₽")).not.toBeInTheDocument();
    expect(screen.getByText("222 000,00 ₽")).toBeInTheDocument();
  });

  it("renders empty states for items, monthly bars and calendar", async () => {
    mockApi.passiveIncome.mockResolvedValue(emptyPassiveReport);
    render(
      <PassiveIncomePage
        scope="combined"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    expect(
      await screen.findByText("Нет элементов пассивного дохода."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Нет месячных данных для графика."),
    ).toBeInTheDocument();
    expect(screen.getByText("Событий в календаре нет.")).toBeInTheDocument();
  });

  it("shows a passive income API error", async () => {
    mockApi.passiveIncome.mockRejectedValueOnce(
      new ApiErrorMock("Данные не загружены.", 409),
    );
    render(
      <PassiveIncomePage
        scope="portfolio"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    expect(await screen.findByText("Данные не загружены.")).toBeInTheDocument();
    expect(screen.queryByText("Факт за 12 месяцев (gross)")).not.toBeInTheDocument();
  });

  it("uses baseCurrency for passive cards, tables and drilldown", async () => {
    render(
      <PassiveIncomePage
        scope="combined"
        baseCurrency="USD"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    await screen.findByText("Факт за 12 месяцев (gross)");
    expect(screen.getAllByText(/USD/).length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toContain("₽");

    fireEvent.click(screen.getByRole("button", { name: /Дивиденды/ }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText("T_DIV");
    expect(within(dialog).getAllByText(/USD/).length).toBeGreaterThan(0);
    expect(dialog.textContent).not.toContain("₽");
  });
});

describe("DepositsPage", () => {
  it("edits deposit params and keeps actual vs forecast labels", async () => {
    const reload = vi.fn();
    mockApi.deposits
      .mockResolvedValueOnce({ as_of: "2026-12-23", items: [depositRowFixture] })
      .mockResolvedValueOnce({
        as_of: "2026-12-23",
        items: [
          {
            ...depositRowFixture,
            params: { ...depositRowFixture.params!, rate_annual: "14" },
          },
        ],
      });
    mockApi.saveDeposit.mockResolvedValue({
      ...depositRowFixture,
      params: { ...depositRowFixture.params!, rate_annual: "14" },
    });
    render(
      <DepositsPage
        scope="deposits"
        onScopeChange={vi.fn()}
        reload={reload}
      />,
    );
    expect(await screen.findByText("Вклад Плюс")).toBeInTheDocument();
    expect(
      screen.getByText("Фактические проценты за 12 месяцев"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Прогноз процентов на 12 месяцев (оценка)"),
    ).toBeInTheDocument();
    expect(screen.getByText("500 000,00 ₽")).toBeInTheDocument();
    expect(screen.getByText("45 000,00 ₽")).toBeInTheDocument();
    expect(screen.getByText("70 000,00 ₽")).toBeInTheDocument();
    expect(screen.getByText("365")).toBeInTheDocument();

    fireEvent.click(
      await screen.findByRole("button", { name: "Изменить параметры" }),
    );
    fireEvent.change(screen.getByLabelText("Ставка, % годовых"), {
      target: { value: "14" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    await waitFor(() =>
      expect(mockApi.saveDeposit).toHaveBeenCalledWith(
        "A_DEPOSIT",
        expect.objectContaining({
          rate_annual: "14",
          start_date: "2026-01-01",
          end_date: "2027-12-23",
          frequency: "quarterly",
          capitalization: true,
          note: "Основной",
        }),
      ),
    );
    await waitFor(() => expect(mockApi.deposits).toHaveBeenCalledTimes(2));
    expect(reload).toHaveBeenCalled();
    expect(
      screen.queryByRole("button", { name: "Сохранить" }),
    ).not.toBeInTheDocument();
  });

  it("adds params with all frequency options, capitalization and blank note", async () => {
    mockApi.deposits.mockResolvedValue({
      as_of: "2026-12-23",
      items: [noParamsDepositRow],
    });
    const reload = vi.fn();
    render(
      <DepositsPage
        scope="deposits"
        onScopeChange={vi.fn()}
        reload={reload}
      />,
    );
    expect(await screen.findByText("Копилка")).toBeInTheDocument();
    expect(screen.getByText("Нет параметров")).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "Добавить параметры" }),
    );

    const select = screen.getByLabelText("Периодичность выплаты");
    expect(
      within(select)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual([
      "Ежемесячно",
      "Ежеквартально",
      "Раз в полгода",
      "В конце срока",
    ]);
    expect(
      within(select)
        .getAllByRole("option")
        .map((option) => (option as HTMLOptionElement).value),
    ).toEqual(["monthly", "quarterly", "semiannual", "end"]);

    fireEvent.change(screen.getByLabelText("Ставка, % годовых"), {
      target: { value: "12,5" },
    });
    fireEvent.change(screen.getByLabelText("Дата начала"), {
      target: { value: "2027-01-01" },
    });
    fireEvent.change(screen.getByLabelText("Дата окончания"), {
      target: { value: "2028-01-01" },
    });
    fireEvent.change(select, { target: { value: "semiannual" } });
    fireEvent.click(screen.getByLabelText("Капитализация"));
    fireEvent.change(screen.getByLabelText("Заметка"), {
      target: { value: "   " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));

    await waitFor(() =>
      expect(mockApi.saveDeposit).toHaveBeenCalledWith("A_EMPTY", {
        rate_annual: "12.5",
        start_date: "2027-01-01",
        end_date: "2028-01-01",
        frequency: "semiannual",
        capitalization: true,
        note: "",
      }),
    );
    await waitFor(() => expect(reload).toHaveBeenCalled());
  });

  it("validates required rate and dates and end > start", async () => {
    mockApi.deposits.mockResolvedValue({
      as_of: "2026-12-23",
      items: [noParamsDepositRow],
    });
    render(
      <DepositsPage
        scope="deposits"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    await screen.findByText("Копилка");
    fireEvent.click(
      screen.getByRole("button", { name: "Добавить параметры" }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    expect(
      await screen.findByText("Укажите ставку больше 0."),
    ).toBeInTheDocument();
    expect(screen.getByText("Укажите дату начала.")).toBeInTheDocument();
    expect(screen.getByText("Укажите дату окончания.")).toBeInTheDocument();
    expect(mockApi.saveDeposit).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText("Ставка, % годовых"), {
      target: { value: "10" },
    });
    fireEvent.change(screen.getByLabelText("Дата начала"), {
      target: { value: "2027-01-01" },
    });
    fireEvent.change(screen.getByLabelText("Дата окончания"), {
      target: { value: "2027-01-01" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    expect(
      await screen.findByText("Дата окончания должна быть позже даты начала."),
    ).toBeInTheDocument();
    expect(mockApi.saveDeposit).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Отмена" }));
    expect(mockApi.saveDeposit).not.toHaveBeenCalled();
    expect(
      screen.queryByRole("button", { name: "Сохранить" }),
    ).not.toBeInTheDocument();
  });

  it("deletes deposit params only after confirmation and refreshes", async () => {
    const reload = vi.fn();
    render(
      <DepositsPage
        scope="deposits"
        onScopeChange={vi.fn()}
        reload={reload}
      />,
    );
    await screen.findByText("Вклад Плюс");

    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);
    fireEvent.click(
      screen.getByRole("button", { name: "Удалить параметры" }),
    );
    expect(confirmSpy).toHaveBeenCalled();
    expect(mockApi.deleteDeposit).not.toHaveBeenCalled();
    expect(reload).not.toHaveBeenCalled();

    confirmSpy.mockReturnValue(true);
    mockApi.deposits
      .mockResolvedValueOnce({
        as_of: "2026-12-23",
        items: [{ ...depositRowFixture, params: null, status: "no_params" }],
      });
    fireEvent.click(
      screen.getByRole("button", { name: "Удалить параметры" }),
    );
    await waitFor(() =>
      expect(mockApi.deleteDeposit).toHaveBeenCalledWith("A_DEPOSIT"),
    );
    await waitFor(() => expect(mockApi.deposits).toHaveBeenCalledTimes(2));
    expect(reload).toHaveBeenCalled();
    expect(await screen.findByText("Нет параметров")).toBeInTheDocument();
  });

  it("renders empty deposits state and settled statuses", async () => {
    mockApi.deposits.mockResolvedValueOnce({ as_of: "2026-12-23", items: [] });
    const { unmount } = render(
      <DepositsPage
        scope="deposits"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    expect(
      await screen.findByText(
        "Нет вкладов — отметьте счёт как «Вклад» в настройках",
      ),
    ).toBeInTheDocument();
    unmount();

    mockApi.deposits.mockResolvedValueOnce({
      as_of: "2026-12-23",
      items: [noParamsDepositRow, maturedDepositRow],
    });
    render(
      <DepositsPage
        scope="deposits"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    expect(await screen.findByText("Закрытый вклад")).toBeInTheDocument();
    expect(screen.getByText("Нет параметров")).toBeInTheDocument();
    expect(screen.getByText("Срок истёк")).toBeInTheDocument();
    expect(screen.getByText("0")).toBeInTheDocument();
  });

  it("shows load, save and delete API errors without crashing", async () => {
    mockApi.deposits.mockRejectedValueOnce(
      new ApiErrorMock("Не удалось получить вклады", 500),
    );
    const { unmount } = render(
      <DepositsPage
        scope="deposits"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    expect(
      await screen.findByText("Не удалось получить вклады"),
    ).toBeInTheDocument();
    unmount();

    mockApi.deposits.mockResolvedValue({
      as_of: "2026-12-23",
      items: [depositRowFixture],
    });
    mockApi.saveDeposit.mockRejectedValueOnce(
      new ApiErrorMock("Ставка неверна", 422),
    );
    render(
      <DepositsPage
        scope="deposits"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    await screen.findByText("Вклад Плюс");
    fireEvent.click(
      screen.getByRole("button", { name: "Изменить параметры" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));
    expect(await screen.findByText("Ставка неверна")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Сохранить" }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Отмена" }));
    vi.spyOn(window, "confirm").mockReturnValue(true);
    mockApi.deleteDeposit.mockRejectedValueOnce(
      new ApiErrorMock("Удаление запрещено", 409),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Удалить параметры" }),
    );
    expect(
      await screen.findByText("Удаление запрещено"),
    ).toBeInTheDocument();
    expect(screen.getByText("Вклад Плюс")).toBeInTheDocument();
  });

  it("uses baseCurrency for deposits", async () => {
    render(
      <DepositsPage
        scope="deposits"
        baseCurrency="USD"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    expect(await screen.findByText("Вклад Плюс")).toBeInTheDocument();
    expect(screen.getAllByText(/USD/).length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toContain("₽");
  });
});

describe("SettingsPage", () => {
  it("renders account roles, privacy note and cancels dangerous actions", async () => {
    const reload = vi.fn();
    render(
      <SettingsPage
        scope="portfolio"
        onScopeChange={vi.fn()}
        reload={reload}
      />,
    );
    expect(
      await screen.findByRole("heading", { name: "Разметка счетов" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Роль счёта A_SAVINGS")).toBeInTheDocument();
    expect(screen.getByText("Предупреждение разметки")).toBeInTheDocument();

    const privacy = screen.getByText(/config\.json/);
    expect(privacy.textContent).toContain("0600");
    expect(privacy.textContent).toContain("персональные данные");

    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);
    fireEvent.click(screen.getByRole("button", { name: "Очистить сессию" }));
    expect(confirmSpy).toHaveBeenCalledTimes(1);
    expect(mockApi.clearSession).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Сбросить настройки" }));
    expect(confirmSpy).toHaveBeenCalledTimes(2);
    expect(mockApi.resetConfig).not.toHaveBeenCalled();
    expect(reload).not.toHaveBeenCalled();
  });

  it("clears the session and resets settings after confirmation", async () => {
    const reload = vi.fn();
    render(
      <SettingsPage
        scope="portfolio"
        onScopeChange={vi.fn()}
        reload={reload}
      />,
    );
    await screen.findByRole("heading", { name: "Разметка счетов" });
    vi.spyOn(window, "confirm").mockReturnValue(true);

    fireEvent.click(screen.getByRole("button", { name: "Очистить сессию" }));
    await waitFor(() => expect(mockApi.clearSession).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("Сессия очищена.")).toBeInTheDocument();
    expect(reload).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Сбросить настройки" }));
    await waitFor(() => expect(mockApi.resetConfig).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("Настройки сброшены.")).toBeInTheDocument();
    expect(reload).toHaveBeenCalledTimes(2);
  });

  it("applies reset roles from the config reset response", async () => {
    const reload = vi.fn();
    render(
      <SettingsPage
        scope="portfolio"
        onScopeChange={vi.fn()}
        reload={reload}
      />,
    );
    await screen.findByRole("heading", { name: "Разметка счетов" });
    expect(screen.getByLabelText("Роль счёта A_SAVINGS")).toHaveValue(
      "portfolio",
    );
    vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.click(screen.getByRole("button", { name: "Сбросить настройки" }));
    await waitFor(() =>
      expect(screen.getByLabelText("Роль счёта A_SAVINGS")).toHaveValue(
        "other",
      ),
    );
    expect(reload).toHaveBeenCalled();
  });

  it("shows accounts load and reset errors without crashing", async () => {
    mockApi.accounts.mockRejectedValueOnce(
      new ApiErrorMock("Нет загруженной сессии", 409),
    );
    const reload = vi.fn();
    const { unmount } = render(
      <SettingsPage
        scope="portfolio"
        onScopeChange={vi.fn()}
        reload={reload}
      />,
    );
    expect(
      await screen.findByText("Нет загруженной сессии"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Очистить сессию" })).toBeInTheDocument();
    unmount();

    mockApi.accounts.mockResolvedValue(accountsResponseFixture);
    mockApi.resetConfig.mockRejectedValueOnce(
      new ApiErrorMock("Конфигурация недоступна", 500),
    );
    render(
      <SettingsPage
        scope="portfolio"
        onScopeChange={vi.fn()}
        reload={reload}
      />,
    );
    await screen.findByRole("heading", { name: "Разметка счетов" });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.click(screen.getByRole("button", { name: "Сбросить настройки" }));
    expect(
      await screen.findByText("Конфигурация недоступна"),
    ).toBeInTheDocument();
    expect(reload).not.toHaveBeenCalled();
  });
});
