import type {
  AccountsResponse,
  ConfigResetResponse,
  DepositItem,
  DepositParamsInput,
  DepositsResponse,
  DrilldownResponse,
  ImportReport,
  OkResponse,
  PassiveDrilldownParams,
  PassiveIncomeResponse,
  ResultDrilldownParams,
  ResultParams,
  ResultResponse,
  RoleName,
  RolesUpdateResponse,
  Scope,
  StatusResponse,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function errorMessage(response: Response): Promise<string> {
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (payload && typeof payload === "object" && "detail" in payload) {
    const detail = (payload as { detail: unknown }).detail;
    if (typeof detail === "string" && detail.trim() !== "") {
      return detail;
    }
    if (Array.isArray(detail)) {
      const messages = detail
        .map((item) => {
          if (typeof item === "string") {
            return item;
          }
          if (item && typeof item === "object" && "msg" in item) {
            return String((item as { msg: unknown }).msg);
          }
          return "";
        })
        .filter((item) => item !== "");
      if (messages.length > 0) {
        return messages.join("; ");
      }
    } else if (detail !== null && detail !== undefined) {
      return String(detail);
    }
  }
  return `Ошибка запроса (${response.status})`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { cache: "no-store", ...init });
  if (!response.ok) {
    throw new ApiError(await errorMessage(response), response.status);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

function jsonRequest(method: string, body: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

type QueryValue = string | number | null | undefined;

function query(params: Record<string, QueryValue>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined || value === "") {
      continue;
    }
    search.set(key, String(value));
  }
  const text = search.toString();
  return text === "" ? "" : `?${text}`;
}

export const api = {
  status(): Promise<StatusResponse> {
    return request<StatusResponse>("/api/status");
  },

  accounts(): Promise<AccountsResponse> {
    return request<AccountsResponse>("/api/accounts");
  },

  importFile(file: File): Promise<ImportReport> {
    const form = new FormData();
    form.append("file", file);
    return request<ImportReport>("/api/import", {
      method: "POST",
      body: form,
    });
  },

  saveRoles(roles: Record<string, RoleName>): Promise<RolesUpdateResponse> {
    return request<RolesUpdateResponse>(
      "/api/accounts/roles",
      jsonRequest("PUT", { roles }),
    );
  },

  result(params: ResultParams): Promise<ResultResponse> {
    return request<ResultResponse>(
      `/api/result${query({
        scope: params.scope,
        preset: params.preset,
        start: params.start,
        end: params.end,
      })}`,
    );
  },

  resultDrilldown(params: ResultDrilldownParams): Promise<DrilldownResponse> {
    return request<DrilldownResponse>(
      `/api/result/drilldown${query({
        scope: params.scope,
        preset: params.preset,
        component: params.component,
        start: params.start,
        end: params.end,
        entity_id: params.entity_id,
      })}`,
    );
  },

  passiveIncome(scope: Scope): Promise<PassiveIncomeResponse> {
    return request<PassiveIncomeResponse>(
      `/api/passive-income${query({ scope })}`,
    );
  },

  passiveDrilldown(
    params: PassiveDrilldownParams,
  ): Promise<DrilldownResponse> {
    return request<DrilldownResponse>(
      `/api/passive-income/drilldown${query({
        scope: params.scope,
        start: params.start,
        end: params.end,
        kind: params.kind,
        entity_id: params.entity_id,
      })}`,
    );
  },

  deposits(): Promise<DepositsResponse> {
    return request<DepositsResponse>("/api/deposits");
  },

  saveDeposit(
    id: string,
    data: DepositParamsInput,
  ): Promise<DepositItem> {
    return request<DepositItem>(
      `/api/deposits/${encodeURIComponent(id)}`,
      jsonRequest("PUT", data),
    );
  },

  deleteDeposit(id: string): Promise<OkResponse> {
    return request<OkResponse>(
      `/api/deposits/${encodeURIComponent(id)}`,
      { method: "DELETE" },
    );
  },

  clearSession(): Promise<OkResponse> {
    return request<OkResponse>("/api/session/clear", { method: "POST" });
  },

  resetConfig(): Promise<ConfigResetResponse> {
    return request<ConfigResetResponse>("/api/config", { method: "DELETE" });
  },
};
