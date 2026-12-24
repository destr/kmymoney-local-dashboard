import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { formatMoney, formatPercent } from "./format";

const { mockApi } = vi.hoisted(() => ({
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
}));

vi.mock("./api", () => ({ api: mockApi }));

describe("App shell", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockApi.status.mockResolvedValue({
      loaded: true,
      report: { base_currency: "RUB", counts: {} },
      data_min: "2024-01-01",
      data_max: "2026-12-23",
      base_currency: "RUB",
    });
  });

  it("shows shell and keeps the selected scope across Result and Passive pages", async () => {
    render(<App />);
    const resultTab = await screen.findByRole("tab", { name: "Результат" });
    fireEvent.click(resultTab);
    expect(screen.getByRole("button", { name: "Портфель" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    fireEvent.click(screen.getByRole("button", { name: "Вклады" }));
    expect(screen.getByRole("button", { name: "Вклады" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    fireEvent.click(screen.getByRole("tab", { name: "Пассивный доход" }));
    expect(screen.getByRole("button", { name: "Вклады" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: "Общее" })).toBeInTheDocument();
  });

  it("shows the Russian loading and error states when status fails", async () => {
    mockApi.status.mockRejectedValueOnce(new Error("Сервер недоступен"));
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Не удалось загрузить состояние",
    );
    expect(screen.getByRole("button", { name: "Повторить" })).toBeInTheDocument();
  });

  it("renders all navigation tabs and hides the scope switch on the Import page", async () => {
    render(<App />);
    await screen.findByRole("tab", { name: "Результат" });
    for (const name of [
      "Импорт",
      "Результат",
      "Пассивный доход",
      "Вклады",
      "Настройки",
    ]) {
      expect(screen.getByRole("tab", { name })).toBeInTheDocument();
    }
    expect(screen.queryByRole("button", { name: "Портфель" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Импорт" })).toBeInTheDocument();
  });

  it("keeps all navigation tabs keyboard-focusable without dangling aria-controls", async () => {
    const user = userEvent.setup();
    render(<App />);
    const importTab = await screen.findByRole("tab", { name: "Импорт" });
    const names = [
      "Импорт",
      "Результат",
      "Пассивный доход",
      "Вклады",
      "Настройки",
    ];
    for (const name of names) {
      const tab = screen.getByRole("tab", { name });
      expect(tab).not.toHaveAttribute("aria-controls");
      expect(tab.tabIndex).toBeGreaterThanOrEqual(0);
    }
    importTab.focus();
    expect(importTab).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("tab", { name: "Результат" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("tab", { name: "Пассивный доход" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("tab", { name: "Вклады" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("tab", { name: "Настройки" })).toHaveFocus();
  });

  it("shows reload errors and progress while keeping the loaded shell", async () => {
    const user = userEvent.setup();
    render(<App />);
    const resultTab = await screen.findByRole("tab", { name: "Результат" });
    fireEvent.click(resultTab);
    let rejectReload: (reason?: unknown) => void = () => {};
    mockApi.status.mockImplementationOnce(
      () =>
        new Promise((_resolve, reject) => {
          rejectReload = reject;
        }),
    );

    await user.click(screen.getByRole("button", { name: "Обновить статус" }));
    expect(screen.getByText("Обновление…")).toBeInTheDocument();

    await act(async () => {
      rejectReload(new Error("Сервер недоступен при обновлении"));
    });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Не удалось загрузить состояние приложения: Сервер недоступен при обновлении.",
    );
    expect(screen.getByRole("tab", { name: "Результат" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.getByRole("button", { name: "Портфель" })).toBeInTheDocument();
  });

  it("passes the base currency from status into report pages", async () => {
    mockApi.status.mockResolvedValue({
      loaded: true,
      report: { base_currency: "USD", counts: {}, warnings: [] },
      data_min: "2024-01-01",
      data_max: "2026-12-23",
      base_currency: "USD",
    });
    mockApi.accounts.mockResolvedValue({ accounts: [], warnings: [] });
    mockApi.result.mockResolvedValue({
      scope: "portfolio",
      start: null,
      end: "2026-12-23",
      window: {
        start_exclusive: null,
        end: "2026-12-23",
        start_label: null,
        end_requested: null,
      },
      v_start: null,
      v_end: "100.00",
      contributions: "0.00",
      withdrawals: "0.00",
      absolute_result: "40.00",
      xirr: null,
      components: {},
      positions: [],
      yearly: [],
      warnings: [],
    });

    render(<App />);
    fireEvent.click(await screen.findByRole("tab", { name: "Результат" }));
    expect(await screen.findByText("100,00 USD")).toBeInTheDocument();
    expect(screen.getByText("40,00 USD")).toBeInTheDocument();
    expect(screen.queryByText(/₽/)).not.toBeInTheDocument();
  });
});

describe("format helpers", () => {
  it("formats money in Russian rubles", () => {
    const text = formatMoney("1234.50").replace(/[\u00A0\u202F]/g, " ");
    expect(text).toBe("1 234,50 ₽");
    expect(formatMoney(null)).toBe("—");
  });

  it("formats percentages and renders missing values as a dash", () => {
    expect(formatPercent(null)).toBe("—");
    expect(formatPercent(undefined)).toBe("—");
    const text = formatPercent(0.125).replace(/[\u00A0\u202F]/g, " ");
    expect(text).toBe("12,50 %");
  });
});

describe("ApiError", () => {
  it("surfaces the server detail and status", async () => {
    const actual = await vi.importActual<typeof import("./api")>("./api");
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 409,
      json: async () => ({ detail: "Данные не загружены. Импортируйте файл .kmy." }),
    });
    vi.stubGlobal("fetch", fetchMock);
    try {
      await expect(actual.api.status()).rejects.toMatchObject({
        name: "ApiError",
        message: "Данные не загружены. Импортируйте файл .kmy.",
        status: 409,
      });
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/status",
        expect.objectContaining({ cache: "no-store" }),
      );
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
