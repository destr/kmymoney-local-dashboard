import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { formatMoney, formatNumber, formatQuantity, formatSignedMoney } from "../format";
import { ImportPage } from "./ImportPage";
import { ResultPage } from "./ResultPage";
import type {
  AccountItem,
  AccountsResponse,
  DepositRow,
  DepositsResponse,
  DrilldownResponse,
  ImportReport,
  PositionRow,
  ResultResponse,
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

const importReportFixture: ImportReport = {
  source_format: "xml",
  file_version: "1.0.0",
  base_currency: "RUB",
  data_min: "2024-01-01",
  data_max: "2026-12-23",
  counts: {
    accounts: 45,
    securities: 87,
    transactions: 32791,
  },
  action_counts: {
    Buy: 457,
    Dividend: 409,
  },
  warnings: ["Неизвестный тип операции Foo"],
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
  {
    id: "A_OTHER",
    name: "Прочий",
    parent_id: "",
    type_code: "9",
    currency: "RUB",
    opened: "2024-01-01",
    role: "other",
    hint: "other",
  },
];

const accountsResponseFixture: AccountsResponse = {
  accounts: accountsFixture,
  warnings: ["Счёт A_OTHER не удалось классифицировать"],
};

const positionsFixture: PositionRow[] = [
  {
    entity_id: "E_DIV",
    entity_type: "security",
    name: "Газпром",
    v_start: "1000.00",
    v_end: "1200.00",
    dividends: "1234.50",
    deposit_interest: "0.00",
    realized_pnl: "0.00",
    unrealized_pnl: "200.00",
    fx_effect: "0.00",
    fees: "-10.00",
    taxes: "-20.00",
    other: "0.00",
    result: "1404.50",
    share_of_result: "0.5",
  },
  {
    entity_id: "E_NULL",
    entity_type: "security",
    name: "Без котировки",
    v_start: null,
    v_end: null,
    dividends: "0.00",
    deposit_interest: "0.00",
    realized_pnl: "0.00",
    unrealized_pnl: "-10.00",
    fx_effect: "0.00",
    fees: "0.00",
    taxes: "0.00",
    other: "0.00",
    result: "-10.00",
    share_of_result: null,
  },
];

const resultFixture: ResultResponse = {
  scope: "portfolio",
  start: "2024-01-01",
  end: "2026-12-23",
  window: {
    start_exclusive: null,
    end: "2026-12-23",
    start_label: "2024-01-01",
    end_requested: null,
  },
  v_start: "100000.00",
  v_end: "150000.00",
  contributions: "10000.00",
  withdrawals: "5000.00",
  absolute_result: "35000.00",
  xirr: 0.1234,
  components: {
    dividends: "1234.50",
    deposit_interest: "0.00",
    realized_pnl: "500.00",
    unrealized_pnl: "20000.00",
    fx_effect: "-100.00",
    other_income: "0.00",
    fees: "-50.00",
    taxes: "-200.00",
    unexplained: "0.00",
  },
  positions: positionsFixture,
  yearly: [
    {
      period_start: "2024-01-01",
      period_end: "2024-12-31",
      v_start: "100000.00",
      v_end: "120000.00",
      contributions: "10000.00",
      withdrawals: "0.00",
      result: "10000.00",
      xirr: 0.1,
    },
    {
      period_start: "2025-01-01",
      period_end: "2025-12-31",
      v_start: "120000.00",
      v_end: "150000.00",
      contributions: "0.00",
      withdrawals: "5000.00",
      result: "25000.00",
      xirr: null,
    },
  ],
  warnings: [],
};

const drilldownFixture: DrilldownResponse = {
  rows: [
    {
      date: "2024-05-15",
      account_id: "A_BROKER",
      entity_type: "security",
      entity_id: "E_DIV",
      operation_type: "Dividend",
      label: "Dividend E_DIV",
      shares: "10",
      price: "100.00",
      amount: "1234.50",
      fee: "0.00",
      tax: "100.00",
      tx_id: "T_DIV",
    },
  ],
  total: "1234.50",
};

const depositFixture: DepositRow = {
  account_id: "A_SAVINGS",
  name: "Накопительный",
  balance: "50000.00",
  actual_trailing_gross: "2500.00",
  forecast_12m_gross: "999999.00",
  params: null,
  status: "no_params",
};

const depositsFixture: DepositsResponse = {
  as_of: "2026-12-23",
  items: [depositFixture],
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

function makeFile(name = "sample.kmy", content = "x"): File {
  return new File([content], name);
}

beforeEach(() => {
  vi.clearAllMocks();
  mockApi.accounts.mockResolvedValue(accountsResponseFixture);
  mockApi.importFile.mockResolvedValue(importReportFixture);
  mockApi.saveRoles.mockResolvedValue({
    roles: { A_SAVINGS: "deposit", A_BROKER: "portfolio", A_OTHER: "other" },
    warnings: [],
  });
  mockApi.clearSession.mockResolvedValue({ ok: true });
  mockApi.result.mockResolvedValue(resultFixture);
  mockApi.resultDrilldown.mockResolvedValue(drilldownFixture);
  mockApi.deposits.mockResolvedValue(depositsFixture);
});

describe("ImportPage and account mapping", () => {
  it("imports, shows report, edits account roles", async () => {
    const onReload = vi.fn();
    render(<ImportPage onReload={onReload} />);
    const input = screen.getByLabelText("Файл KMyMoney .kmy");
    expect(input).toHaveAttribute("accept", ".kmy");
    fireEvent.change(input, { target: { files: [makeFile()] } });
    await screen.findByText("32 791");
    expect(screen.getByText("RUB")).toBeInTheDocument();
    expect(screen.getByText("01.01.2024 — 23.12.2026")).toBeInTheDocument();
    expect(screen.getByText("457")).toBeInTheDocument();
    expect(screen.getByText("409")).toBeInTheDocument();
    expect(screen.getByText("Неизвестный тип операции Foo")).toBeInTheDocument();
    expect(mockApi.importFile).toHaveBeenCalledWith(expect.any(File));
    await waitFor(() => expect(onReload).toHaveBeenCalled());

    const select = screen.getByLabelText("Роль счёта A_SAVINGS");
    fireEvent.change(select, { target: { value: "deposit" } });
    expect(select).toHaveValue("deposit");
    mockApi.saveRoles.mockResolvedValueOnce({
      roles: { A_SAVINGS: "deposit", A_BROKER: "portfolio", A_OTHER: "other" },
      warnings: ["Предупреждение разметки"],
    });
    fireEvent.click(screen.getByRole("button", { name: "Сохранить разметку" }));
    await waitFor(() =>
      expect(mockApi.saveRoles).toHaveBeenCalledWith(
        expect.objectContaining({ A_SAVINGS: "deposit" }),
      ),
    );
    expect(await screen.findByText("Разметка сохранена")).toBeInTheDocument();
    expect(screen.getByText("Предупреждение разметки")).toBeInTheDocument();
  });

  it("shows hints and all three role options in the accounts table", async () => {
    render(<ImportPage onReload={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Файл KMyMoney .kmy"), {
      target: { files: [makeFile()] },
    });
    await screen.findByText("32 791");
    const select = await screen.findByLabelText("Роль счёта A_SAVINGS");
    const options = within(select)
      .getAllByRole("option")
      .map((option) => option.textContent);
    expect(options).toEqual(["Портфель", "Вклады", "Прочее"]);
    expect(screen.getByText("Подсказка: Вклады")).toBeInTheDocument();
    expect(select).toHaveValue("portfolio");
    fireEvent.change(select, { target: { value: "other" } });
    expect(select).toHaveValue("other");
    fireEvent.change(select, { target: { value: "portfolio" } });
    expect(select).toHaveValue("portfolio");
  });

  it("accepts drag and drop and rejects non-kmy files", async () => {
    render(<ImportPage onReload={vi.fn()} />);
    const zone = screen.getByText(/Перетащите файл .kmy/);
    await act(async () => {
      fireEvent.drop(zone, {
        dataTransfer: { files: [makeFile("other.txt", "x")] },
      });
    });
    expect(mockApi.importFile).not.toHaveBeenCalled();
    expect(
      await screen.findByText("Выберите файл с расширением .kmy."),
    ).toBeInTheDocument();

    await act(async () => {
      fireEvent.drop(zone, {
        dataTransfer: { files: [makeFile("dropped.kmy", "x")] },
      });
    });
    await waitFor(() =>
      expect(mockApi.importFile).toHaveBeenCalledWith(
        expect.objectContaining({ name: "dropped.kmy" }),
      ),
    );
  });

  it("shows upload loading and an ApiError while keeping the previous report", async () => {
    const pending = deferred<ImportReport>();
    mockApi.importFile.mockImplementationOnce(() => pending.promise);
    render(<ImportPage onReload={vi.fn()} />);
    const input = screen.getByLabelText("Файл KMyMoney .kmy");
    fireEvent.change(input, { target: { files: [makeFile("first.kmy")] } });
    expect(await screen.findByText("Загрузка файла…")).toBeInTheDocument();
    await act(async () => {
      pending.resolve(importReportFixture);
    });
    await screen.findByText("32 791");

    mockApi.importFile.mockRejectedValueOnce(
      new ApiErrorMock("Файл повреждён", 400),
    );
    fireEvent.change(input, { target: { files: [makeFile("broken.kmy")] } });
    expect(await screen.findByText("Файл повреждён")).toBeInTheDocument();
    expect(screen.getByText("32 791")).toBeInTheDocument();
    expect(screen.getByLabelText("Роль счёта A_SAVINGS")).toBeInTheDocument();
  });

  it("shows a role save error and keeps the edited draft", async () => {
    mockApi.saveRoles.mockRejectedValueOnce(
      new ApiErrorMock("Конфигурация недоступна", 500),
    );
    render(<ImportPage onReload={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Файл KMyMoney .kmy"), {
      target: { files: [makeFile()] },
    });
    await screen.findByText("32 791");
    const select = screen.getByLabelText("Роль счёта A_SAVINGS");
    fireEvent.change(select, { target: { value: "deposit" } });
    fireEvent.click(screen.getByRole("button", { name: "Сохранить разметку" }));
    expect(await screen.findByText("Конфигурация недоступна")).toBeInTheDocument();
    expect(select).toHaveValue("deposit");
  });

  it("clears the session and reloads status", async () => {
    const onReload = vi.fn();
    render(<ImportPage onReload={onReload} />);
    fireEvent.change(screen.getByLabelText("Файл KMyMoney .kmy"), {
      target: { files: [makeFile()] },
    });
    await screen.findByText("32 791");
    fireEvent.click(screen.getByRole("button", { name: "Очистить сессию" }));
    await waitFor(() => expect(mockApi.clearSession).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("Сессия очищена.")).toBeInTheDocument();
    expect(onReload).toHaveBeenCalled();
  });
});

describe("ResultPage", () => {
  it("renders result cards, all nine decomposition components, positions and yearly rows", async () => {
    render(<ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />);
    await screen.findByRole("button", { name: /^Дивиденды:/ });

    expect(
      screen.getByRole("heading", { name: "Стоимость на конец" }),
    ).toBeInTheDocument();
    expect(screen.getAllByText("150 000,00 ₽").length).toBeGreaterThan(0);
    expect(screen.getByText("Внешние потоки")).toBeInTheDocument();
    expect(screen.getAllByText("10 000,00 ₽").length).toBeGreaterThan(0);
    expect(screen.getAllByText("5 000,00 ₽").length).toBeGreaterThan(0);
    expect(screen.getByText("Абсолютный результат")).toBeInTheDocument();
    expect(screen.getByText("35 000,00 ₽")).toBeInTheDocument();
    expect(screen.getByText("XIRR")).toBeInTheDocument();
    expect(screen.getByText("12,34 %")).toBeInTheDocument();

    const labels = [
      "Дивиденды",
      "Проценты по вкладам",
      "Реализованная прибыль/убыток",
      "Нереализованное изменение стоимости",
      "Валютный эффект",
      "Прочие доходы/расходы",
      "Комиссии",
      "Налоги",
      "Прочее/неразнесённое",
    ];
    for (const label of labels) {
      expect(
        screen.getByRole("button", { name: new RegExp(`^${label}:`) }),
      ).toBeInTheDocument();
    }
    expect(screen.getByText("+1 234,50 ₽")).toBeInTheDocument();
    expect(screen.getByText("-100,00 ₽")).toBeInTheDocument();
    expect(screen.getByText("-50,00 ₽")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Дивиденды: \+1 234,50 ₽/ }),
    ).toBeInTheDocument();

    expect(screen.getByRole("heading", { name: "Кто дал/отнял" })).toBeInTheDocument();
    expect(screen.getByText("Газпром")).toBeInTheDocument();
    expect(screen.getByText("1 404,50 ₽")).toBeInTheDocument();
    expect(screen.getByText("50,00 %")).toBeInTheDocument();
    expect(screen.getByText("Без котировки")).toBeInTheDocument();

    expect(screen.getByRole("heading", { name: "По годам" })).toBeInTheDocument();
    expect(screen.getByText("2024")).toBeInTheDocument();
    expect(screen.getByText("2025")).toBeInTheDocument();
    expect(screen.getByText("25 000,00 ₽")).toBeInTheDocument();
    expect(screen.getByText("10,00 %")).toBeInTheDocument();
  });

  it("renders result decomposition and opens drilldown with exact rows", async () => {
    render(<ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />);
    await screen.findByRole("button", { name: /^Дивиденды:/ });
    fireEvent.click(screen.getByRole("button", { name: /Дивиденды/ }));
    await waitFor(() =>
      expect(mockApi.resultDrilldown).toHaveBeenCalledWith(
        expect.objectContaining({ scope: "portfolio", component: "dividends" }),
      ),
    );
    expect(mockApi.resultDrilldown).toHaveBeenCalledWith(
      expect.objectContaining({ preset: "all" }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("T_DIV")).toBeInTheDocument();
    expect(within(dialog).getAllByText(/1 234,50/).length).toBeGreaterThan(0);
    expect(within(dialog).getByText("15.05.2024")).toBeInTheDocument();
    expect(within(dialog).getByText("A_BROKER")).toBeInTheDocument();
    expect(within(dialog).getByText("E_DIV")).toBeInTheDocument();
    expect(within(dialog).getByText("Dividend")).toBeInTheDocument();
    expect(within(dialog).getByText("10")).toBeInTheDocument();
    expect(within(dialog).getAllByText("100,00 ₽").length).toBeGreaterThan(0);
    expect(within(dialog).getByText("0,00 ₽")).toBeInTheDocument();
    expect(within(dialog).getByText("Итого")).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: "Закрыть" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByText("T_DIV")).not.toBeInTheDocument();
  });

  it("shows — for unavailable result and an explicit warning", async () => {
    mockApi.result.mockResolvedValue({
      ...resultFixture,
      absolute_result: null,
      xirr: null,
      warnings: ["Нет цены E_MISSING на 2026-12-23"],
    });
    render(<ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />);
    expect(
      await screen.findByText("Нет цены E_MISSING на 2026-12-23"),
    ).toBeInTheDocument();
    expect(screen.getAllByText("—").length).toBeGreaterThan(0);
    const warning = screen.getByText("Нет цены E_MISSING на 2026-12-23");
    const cardHeading = screen.getByRole("heading", { name: "Стоимость на конец" });
    expect(
      warning.compareDocumentPosition(cardHeading) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("switches period presets and validates custom dates before fetching", async () => {
    render(<ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />);
    await screen.findByRole("button", { name: /^Дивиденды:/ });
    expect(mockApi.result).toHaveBeenCalledWith({
      scope: "portfolio",
      preset: "all",
    });

    fireEvent.click(screen.getByRole("button", { name: "Текущий год" }));
    await waitFor(() =>
      expect(mockApi.result).toHaveBeenCalledWith({
        scope: "portfolio",
        preset: "current_year",
      }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Произвольный период" }));
    expect(
      await screen.findByText("Укажите обе даты периода."),
    ).toBeInTheDocument();
    expect(mockApi.result).not.toHaveBeenCalledWith(
      expect.objectContaining({ preset: "custom" }),
    );

    fireEvent.change(screen.getByLabelText("С"), {
      target: { value: "2025-03-01" },
    });
    fireEvent.change(screen.getByLabelText("По"), {
      target: { value: "2025-02-01" },
    });
    expect(
      await screen.findByText("Дата начала не может быть позже даты окончания."),
    ).toBeInTheDocument();
    expect(mockApi.result).not.toHaveBeenCalledWith(
      expect.objectContaining({ preset: "custom" }),
    );

    fireEvent.change(screen.getByLabelText("По"), {
      target: { value: "2025-12-31" },
    });
    await waitFor(() =>
      expect(mockApi.result).toHaveBeenCalledWith({
        scope: "portfolio",
        preset: "custom",
        start: "2025-03-01",
        end: "2025-12-31",
      }),
    );
    expect(screen.queryByText("Дата начала не может быть позже даты окончания.")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Дивиденды:/ }));
    await waitFor(() =>
      expect(mockApi.resultDrilldown).toHaveBeenCalledWith({
        scope: "portfolio",
        preset: "custom",
        component: "dividends",
        start: "2025-03-01",
        end: "2025-12-31",
      }),
    );
  });

  it("warns about a non-zero unexplained residual in the drilldown drawer", async () => {
    mockApi.result.mockResolvedValue({
      ...resultFixture,
      components: { ...resultFixture.components, unexplained: "15.00" },
    });
    mockApi.resultDrilldown.mockResolvedValue({
      rows: [
        {
          date: "2026-12-23",
          account_id: "",
          entity_type: "other",
          entity_id: "other",
          operation_type: "Unexplained",
          label: "Unexplained result residual: 15",
          shares: null,
          price: null,
          amount: "15.00",
          fee: "0.00",
          tax: "0.00",
          tx_id: null,
        },
      ],
      total: "15.00",
    });
    render(<ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />);
    const component = await screen.findByRole("button", {
      name: /^Прочее\/неразнесённое:/,
    });
    fireEvent.click(component);
    const dialog = await screen.findByRole("dialog");
    expect(
      await within(dialog).findByText(/Неразнесённый остаток: 15,00 ₽/),
    ).toBeInTheDocument();
  });

  it("ignores stale result responses when scope changes", async () => {
    const first = deferred<ResultResponse>();
    const second = deferred<ResultResponse>();
    mockApi.result
      .mockImplementationOnce(() => first.promise)
      .mockImplementationOnce(() => second.promise);

    const { rerender } = render(
      <ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />,
    );
    expect(mockApi.result).toHaveBeenCalledTimes(1);
    rerender(
      <ResultPage scope="deposits" onScopeChange={vi.fn()} reload={vi.fn()} />,
    );
    await waitFor(() => expect(mockApi.result).toHaveBeenCalledTimes(2));

    await act(async () => {
      second.resolve({
        ...resultFixture,
        scope: "deposits",
        v_end: "222000.00",
      });
    });
    expect(await screen.findByText("222 000,00 ₽")).toBeInTheDocument();

    await act(async () => {
      first.resolve({
        ...resultFixture,
        scope: "portfolio",
        v_end: "111000.00",
      });
    });
    expect(screen.queryByText("111 000,00 ₽")).not.toBeInTheDocument();
    expect(screen.getByText("222 000,00 ₽")).toBeInTheDocument();
    expect(mockApi.deposits).toHaveBeenCalled();
  });

  it("shows deposits only for deposits and combined scopes and never forecast", async () => {
    const { rerender, unmount } = render(
      <ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />,
    );
    await screen.findByRole("button", { name: /^Дивиденды:/ });
    expect(screen.queryByRole("heading", { name: "Вклады" })).not.toBeInTheDocument();
    expect(mockApi.deposits).not.toHaveBeenCalled();

    rerender(
      <ResultPage scope="deposits" onScopeChange={vi.fn()} reload={vi.fn()} />,
    );
    expect(
      await screen.findByRole("heading", { name: "Вклады" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("Накопительный")).toBeInTheDocument();
    expect(screen.getByText("50 000,00 ₽")).toBeInTheDocument();
    expect(screen.getByText("2 500,00 ₽")).toBeInTheDocument();
    expect(screen.queryByText("999 999,00 ₽")).not.toBeInTheDocument();
    expect(screen.queryByText(/прогноз/i)).not.toBeInTheDocument();
    expect(mockApi.deposits).toHaveBeenCalledTimes(1);

    rerender(
      <ResultPage scope="combined" onScopeChange={vi.fn()} reload={vi.fn()} />,
    );
    await waitFor(() => expect(mockApi.deposits).toHaveBeenCalledTimes(2));
    expect(
      await screen.findByRole("heading", { name: "Вклады" }),
    ).toBeInTheDocument();
    unmount();
  });

  it("shows a result loading error", async () => {
    mockApi.result.mockRejectedValueOnce(new ApiErrorMock("Данные не загружены.", 409));
    render(<ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />);
    expect(await screen.findByText("Данные не загружены.")).toBeInTheDocument();
  });

  it("closes the drawer and does not fetch drilldown for invalid custom dates", async () => {
    render(<ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />);
    const trigger = await screen.findByRole("button", { name: /^Дивиденды:/ });
    fireEvent.click(trigger);
    const firstDialog = await screen.findByRole("dialog");
    await within(firstDialog).findByText("T_DIV");
    mockApi.resultDrilldown.mockClear();

    fireEvent.click(screen.getByRole("button", { name: "Произвольный период" }));
    expect(
      await screen.findByText("Укажите обе даты периода."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(mockApi.resultDrilldown).not.toHaveBeenCalled();

    mockApi.result.mockClear();
    fireEvent.change(screen.getByLabelText("С"), {
      target: { value: "2025-01-01" },
    });
    fireEvent.change(screen.getByLabelText("По"), {
      target: { value: "2025-12-31" },
    });
    await waitFor(() =>
      expect(mockApi.result).toHaveBeenCalledWith({
        scope: "portfolio",
        preset: "custom",
        start: "2025-01-01",
        end: "2025-12-31",
      }),
    );
    const customTrigger = await screen.findByRole("button", {
      name: /^Дивиденды:/,
    });
    fireEvent.click(customTrigger);
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText("T_DIV");
    expect(mockApi.resultDrilldown).toHaveBeenCalledWith({
      scope: "portfolio",
      preset: "custom",
      component: "dividends",
      start: "2025-01-01",
      end: "2025-12-31",
    });

    mockApi.resultDrilldown.mockClear();
    mockApi.result.mockClear();
    fireEvent.change(screen.getByLabelText("С"), {
      target: { value: "2026-01-01" },
    });
    expect(
      await screen.findByText("Дата начала не может быть позже даты окончания."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(mockApi.resultDrilldown).not.toHaveBeenCalled();
    expect(mockApi.result).not.toHaveBeenCalled();
  });

  it("uses base currency for results, decomposition, tables, deposits and drilldown", async () => {
    const { rerender } = render(
      <ResultPage
        scope="portfolio"
        baseCurrency="USD"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    await screen.findByRole("button", { name: /^Дивиденды:/ });
    expect(screen.getAllByText("150 000,00 USD").length).toBeGreaterThan(0);
    expect(screen.getByText("+1 234,50 USD")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("₽");
    expect(
      screen.queryByRole("columnheader", { name: /₽/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Результат" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Результат за период" }),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Дивиденды:/ }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText("T_DIV");
    expect(within(dialog).getAllByText(/USD/).length).toBeGreaterThan(0);
    expect(dialog.textContent).not.toContain("₽");

    rerender(
      <ResultPage
        scope="deposits"
        baseCurrency="USD"
        onScopeChange={vi.fn()}
        reload={vi.fn()}
      />,
    );
    expect(
      await screen.findByRole("heading", { name: "Вклады" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("50 000,00 USD")).toBeInTheDocument();
    expect(screen.getByText("2 500,00 USD")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("₽");
  });

  it("clears stale results after a failed scope switch and on invalid custom ranges", async () => {
    const { rerender } = render(
      <ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />,
    );
    await screen.findByText("Газпром");
    expect(screen.getAllByText("150 000,00 ₽").length).toBeGreaterThan(0);

    mockApi.result.mockRejectedValueOnce(
      new ApiErrorMock("Ошибка загрузки результата", 500),
    );
    rerender(
      <ResultPage scope="deposits" onScopeChange={vi.fn()} reload={vi.fn()} />,
    );
    expect(screen.queryByText("Газпром")).not.toBeInTheDocument();
    expect(screen.queryByText("150 000,00 ₽")).not.toBeInTheDocument();
    expect(
      await screen.findByText("Ошибка загрузки результата"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Газпром")).not.toBeInTheDocument();

    rerender(
      <ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />,
    );
    await screen.findByText("Газпром");
    fireEvent.click(screen.getByRole("button", { name: "Произвольный период" }));
    expect(
      await screen.findByText("Укажите обе даты периода."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Газпром")).not.toBeInTheDocument();
    expect(screen.queryByText("150 000,00 ₽")).not.toBeInTheDocument();
  });

  it("moves focus into the drawer, traps Tab, closes on Escape and restores focus", async () => {
    render(<ResultPage scope="portfolio" onScopeChange={vi.fn()} reload={vi.fn()} />);
    const trigger = await screen.findByRole("button", { name: /^Дивиденды:/ });
    trigger.focus();
    expect(trigger).toHaveFocus();
    fireEvent.click(trigger);

    const dialog = await screen.findByRole("dialog");
    const close = within(dialog).getByRole("button", { name: "Закрыть" });
    expect(close).toHaveFocus();

    const user = userEvent.setup();
    await user.tab();
    expect(dialog.contains(document.activeElement)).toBe(true);
    await user.tab({ shift: true });
    expect(dialog.contains(document.activeElement)).toBe(true);

    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(trigger).toHaveFocus();

    fireEvent.click(trigger);
    const secondDialog = await screen.findByRole("dialog");
    const secondClose = within(secondDialog).getByRole("button", {
      name: "Закрыть",
    });
    expect(secondClose).toHaveFocus();
    fireEvent.click(secondClose);
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(trigger).toHaveFocus();
  });
});

describe("extended format helpers", () => {
  it("formats signed money, counts and quantities without non-breaking spaces", () => {
    expect(formatSignedMoney("1234.50")).toBe("+1 234,50 ₽");
    expect(formatSignedMoney("-1234.50")).toBe("-1 234,50 ₽");
    expect(formatSignedMoney(null)).toBe("—");
    expect(formatNumber(32791)).toBe("32 791");
    expect(formatQuantity("10.5")).toBe("10,5");
    expect(formatQuantity(null)).toBe("—");
    expect(formatMoney("-100")).toBe("-100,00 ₽");
  });
});
