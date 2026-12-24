export type Scope = "portfolio" | "deposits" | "combined";

export type PageId =
  | "import"
  | "result"
  | "passive"
  | "deposits"
  | "settings";

export type PeriodPreset = "all" | "current_year" | "custom";

export type RoleName = "portfolio" | "deposit" | "other";

export type DepositFrequency = "monthly" | "quarterly" | "semiannual" | "end";

export type PassiveKind = "dividend" | "coupon" | "deposit_interest";

export type ResultComponent =
  | "dividends"
  | "deposit_interest"
  | "realized_pnl"
  | "unrealized_pnl"
  | "fx_effect"
  | "other_income"
  | "fees"
  | "taxes"
  | "unexplained";

export interface ImportReport {
  source_format: string;
  file_version: string;
  base_currency: string;
  data_min: string | null;
  data_max: string | null;
  counts: Record<string, number>;
  action_counts: Record<string, number>;
  warnings: string[];
}

export interface StatusResponse {
  loaded: boolean;
  report: ImportReport | null;
  data_min: string | null;
  data_max: string | null;
  base_currency: string | null;
}

export interface AccountItem {
  id: string;
  name: string;
  parent_id: string;
  type_code: string;
  currency: string;
  opened: string | null;
  role: RoleName;
  hint: RoleName;
}

export interface AccountsResponse {
  accounts: AccountItem[];
  warnings: string[];
}

export interface RolesUpdateResponse {
  roles: Record<string, RoleName>;
  warnings: string[];
}

export interface DepositParams {
  rate_annual: string;
  start_date: string;
  end_date: string;
  frequency: DepositFrequency;
  capitalization: boolean;
  note: string;
}

export type DepositParamsInput = DepositParams;

export interface DepositItem {
  account_id: string;
  name: string;
  balance: string | null;
  actual_trailing_gross: string;
  forecast_12m_gross: string;
  params: DepositParams | null;
  status: string;
}

export type DepositRow = DepositItem;

export interface DepositsResponse {
  as_of: string;
  items: DepositRow[];
}

export interface OkResponse {
  ok: boolean;
}

export interface ConfigResetResponse {
  ok: boolean;
  roles: Record<string, string>;
  warnings: string[];
}

export interface WindowResponse {
  start_exclusive: string | null;
  end: string;
  start_label: string | null;
  end_requested: string | null;
}

export interface PositionRow {
  entity_id: string;
  entity_type: string;
  name: string;
  v_start: string | null;
  v_end: string | null;
  dividends: string;
  deposit_interest: string;
  realized_pnl: string;
  unrealized_pnl: string;
  fx_effect: string;
  fees: string;
  taxes: string;
  other: string;
  result: string;
  share_of_result: string | null;
}

export interface PeriodRow {
  period_start: string;
  period_end: string;
  v_start: string | null;
  v_end: string | null;
  contributions: string;
  withdrawals: string;
  result: string | null;
  xirr: number | null;
}

export interface ResultResponse {
  scope: Scope;
  start: string | null;
  end: string;
  window: WindowResponse;
  v_start: string | null;
  v_end: string | null;
  contributions: string;
  withdrawals: string;
  absolute_result: string | null;
  xirr: number | null;
  components: Record<string, string | null>;
  positions: PositionRow[];
  yearly: PeriodRow[];
  warnings: string[];
}

export interface ComponentRow {
  date: string | null;
  account_id: string;
  entity_type: string;
  entity_id: string;
  operation_type: string;
  label: string;
  shares: string | null;
  price: string | null;
  amount: string;
  fee: string;
  tax: string;
  tx_id: string | null;
}

export interface DrilldownResponse {
  rows: ComponentRow[];
  total: string;
}

export interface MonthlyPassiveRow {
  month: string;
  gross: string;
  net: string | null;
  tax: string;
  status: string;
}

export interface PassiveFacts {
  trailing_gross: string;
  trailing_net: string;
  trailing_tax: string;
  trailing_fees: string;
  dividends_gross: string;
  coupons_gross: string;
  deposit_interest_gross: string;
  monthly_average_gross: string;
  monthly: MonthlyPassiveRow[];
}

export interface CalendarEvent {
  date: string;
  kind: string;
  entity_type: string;
  entity_id: string;
  name: string;
  amount: string;
  status: string;
  source: string;
}

export interface PassiveForecast {
  gross_total: string;
  monthly: MonthlyPassiveRow[];
  calendar: CalendarEvent[];
}

export interface PassiveItem {
  entity_type: string;
  entity_id: string;
  name: string;
  kind: string;
  payments_per_year: number | null;
  last_payment_date: string | null;
  last_payment_gross: string | null;
  trailing_gross: string;
  trailing_net: string;
  trailing_tax: string;
  yield_on_cost: string | null;
  next_expected_date: string | null;
  next_expected_gross: string | null;
  forecast_12m_gross: string;
  status: string;
}

export type PassiveItemRow = PassiveItem;

export interface PassiveIncomeResponse {
  as_of: string;
  fact_window_start: string;
  forecast_window_end: string;
  facts: PassiveFacts;
  forecast: PassiveForecast;
  items: PassiveItem[];
  warnings: string[];
}

export interface ResultParams {
  scope: Scope;
  preset: PeriodPreset;
  start?: string | null;
  end?: string | null;
}

export interface ResultDrilldownParams extends ResultParams {
  component: string;
  entity_id?: string | null;
}

export interface PassiveDrilldownParams {
  scope: Scope;
  start: string;
  end: string;
  kind?: string | null;
  entity_id?: string | null;
}

export interface PageProps {
  scope: Scope;
  onScopeChange: (scope: Scope) => void;
  reload: () => void | Promise<void>;
  baseCurrency?: string | null;
}
