import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AccountRoleEditor } from "./AccountRoleEditor";
import type { AccountItem } from "../types";

const { mockApi } = vi.hoisted(() => ({
  mockApi: {
    saveRoles: vi.fn(),
  },
}));

vi.mock("../api", () => ({ api: mockApi }));

const accounts: AccountItem[] = [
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

describe("AccountRoleEditor filters", () => {
  beforeEach(() => {
    mockApi.saveRoles.mockReset();
  });

  it("renders filter controls and count", () => {
    render(<AccountRoleEditor accounts={accounts} />);
    expect(screen.getByLabelText("Фильтр по ID")).toBeInTheDocument();
    expect(screen.getByLabelText("Фильтр по названию")).toBeInTheDocument();
    expect(screen.getByLabelText("Фильтр по подсказке")).toBeInTheDocument();
    expect(screen.getByLabelText("Фильтр по роли")).toBeInTheDocument();
    expect(screen.getByText("Показано 3 из 3")).toBeInTheDocument();
  });

  it("filters by ID substring case-insensitively", () => {
    render(<AccountRoleEditor accounts={accounts} />);
    fireEvent.change(screen.getByLabelText("Фильтр по ID"), {
      target: { value: "sAv" },
    });
    expect(screen.getByLabelText("Роль счёта A_SAVINGS")).toBeInTheDocument();
    expect(screen.queryByLabelText("Роль счёта A_BROKER")).not.toBeInTheDocument();
    expect(screen.getByText("Показано 1 из 3")).toBeInTheDocument();
  });

  it("filters by name substring case-insensitively", () => {
    render(<AccountRoleEditor accounts={accounts} />);
    fireEvent.change(screen.getByLabelText("Фильтр по названию"), {
      target: { value: "брок" },
    });
    expect(screen.getByLabelText("Роль счёта A_BROKER")).toBeInTheDocument();
    expect(screen.queryByLabelText("Роль счёта A_SAVINGS")).not.toBeInTheDocument();
    expect(screen.getByText("Показано 1 из 3")).toBeInTheDocument();
  });

  it("filters by hint and by current role, combining filters with AND", () => {
    render(<AccountRoleEditor accounts={accounts} />);
    fireEvent.change(screen.getByLabelText("Фильтр по подсказке"), {
      target: { value: "deposit" },
    });
    expect(screen.getByLabelText("Роль счёта A_SAVINGS")).toBeInTheDocument();
    expect(screen.queryByLabelText("Роль счёта A_BROKER")).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Фильтр по роли"), {
      target: { value: "other" },
    });
    expect(screen.queryByLabelText("Роль счёта A_SAVINGS")).not.toBeInTheDocument();
    expect(screen.getByText("Показано 0 из 3")).toBeInTheDocument();
    expect(screen.getByText("Нет счетов, подходящих под фильтр.")).toBeInTheDocument();
  });

  it("resets filters and restores all rows", () => {
    render(<AccountRoleEditor accounts={accounts} />);
    fireEvent.change(screen.getByLabelText("Фильтр по ID"), {
      target: { value: "no-such-account" },
    });
    expect(screen.getByText("Показано 0 из 3")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Сбросить фильтры" }));
    expect(screen.getByText("Показано 3 из 3")).toBeInTheDocument();
    expect(screen.getByLabelText("Роль счёта A_SAVINGS")).toBeInTheDocument();
    expect(screen.getByLabelText("Фильтр по ID")).toHaveValue("");
  });

  it("keeps hidden rows in draft when saving", async () => {
    mockApi.saveRoles.mockResolvedValue({
      roles: { A_SAVINGS: "portfolio", A_BROKER: "portfolio", A_OTHER: "deposit" },
      warnings: [],
    });
    render(<AccountRoleEditor accounts={accounts} />);

    fireEvent.change(screen.getByLabelText("Роль счёта A_OTHER"), {
      target: { value: "deposit" },
    });
    fireEvent.change(screen.getByLabelText("Фильтр по названию"), {
      target: { value: "брок" },
    });
    expect(screen.queryByLabelText("Роль счёта A_OTHER")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Сохранить разметку" }));
    expect(mockApi.saveRoles).toHaveBeenCalledWith({
      A_SAVINGS: "portfolio",
      A_BROKER: "portfolio",
      A_OTHER: "deposit",
    });
    expect(await screen.findByText("Разметка сохранена")).toBeInTheDocument();
  });
});
