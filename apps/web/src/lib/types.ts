// Shared DTO types mirroring the backend's Pydantic response schemas.

export type RequestStatus =
  | "pending_analysis"
  | "pending_decision"
  | "draft_staged"
  | "awaiting_client"
  | "client_approved"
  | "client_declined"
  | "closed";

export type PricingStatus =
  | "included"
  | "priced"
  | "manual_priced"
  | "manual_pricing_required";

export type Decision = "quote" | "absorb" | "park";

export interface ApiEnvelope<T> {
  success: boolean;
  data: T | null;
  error: string | null;
  meta?: Record<string, unknown> | null;
}

export interface RequestItem {
  id: string;
  line_no: number;
  sku: string | null;
  description: string;
  quantity: number;
  unit_price_cents: number | null;
  line_total_cents: number | null;
  pricing_status: PricingStatus;
  in_scope: boolean;
  clause_ref: string | null;
}

export interface ClauseCitation {
  ref: string;
  heading: string;
  category: "in_scope" | "out_of_scope" | "not_included" | "process";
  body: string;
}

export interface ScopeRequest {
  id: string;
  client_id: string;
  client_name: string;
  client_slug: string;
  is_demo: boolean;
  contract_id: string;
  contract_title: string;
  status: RequestStatus;
  requested_deadline: string | null;
  sender_mismatch: boolean;
  sender_mismatch_detail: string | null;
  summary: string | null;
  has_manual_items: boolean;
  subtotal_cents: number;
  rush_fee_cents: number;
  rush_applied: boolean;
  total_cents: number;
  currency: string;
  decision: Decision | null;
  decided_by: string | null;
  decided_at: string | null;
  draft_subject: string | null;
  draft_body: string | null;
  draft_provider_id: string | null;
  draft_staged_at: string | null;
  reminder_due_at: string | null;
  reminder_sent_at: string | null;
  workflow_id: string | null;
  created_at: string;
  updated_at: string;
  items: RequestItem[];
  clauses_cited: ClauseCitation[];
  email_subject: string;
  email_from: string;
  email_from_name: string | null;
  email_body: string;
  email_received_at: string;
}

export interface ScenarioSummary {
  id: string;
  label: string;
  description: string;
}

export interface ScenarioRunResult {
  run_id: string;
  scenario_id: string;
  request: ScopeRequest;
  steps: string[];
}

export interface RevenueSummary {
  currency: string;
  revenue_protected_cents: number;
  quoted_cents: number;
  approved_cents: number;
  absorbed_goodwill_cents: number;
  parked_cents: number;
  declined_cents: number;
  protected_request_count: number;
}

export interface RevenueEvent {
  id: string;
  entry_no: number;
  client_name: string;
  scope_request_id: string;
  event_type: string;
  category: string | null;
  list_value_cents: number;
  quoted_cents: number;
  rush_fee_cents: number;
  currency: string;
  actor: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface RevenueTracker {
  summary: RevenueSummary;
  events: RevenueEvent[];
}

export interface DecisionResult {
  request: ScopeRequest;
  revenue: RevenueSummary;
}

export interface ReminderResult {
  request_id: string;
  reminded: boolean;
  reminder_sent_at: string | null;
  reason: string | null;
}

export interface DispatchResult {
  reminded: number;
  request_ids: string[];
}

export interface AppMeta {
  agency_name: string;
  owner_name: string;
  owner_email: string;
  demo_client_slug: string;
  llm_mode: string;
  email_provider: string;
  reminder_delay_seconds: number;
  dbos_enabled: boolean;
  draft_only: boolean;
}
