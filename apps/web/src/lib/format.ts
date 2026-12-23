// Client-safe formatting helpers. All money math uses integer cents only.

import type { RequestStatus } from "./types";

export function formatCents(cents: number, currency = "USD"): string {
  const safe = Number.isFinite(cents) ? Math.trunc(cents) : 0;
  const negative = safe < 0;
  const absolute = Math.abs(safe);
  const whole = Math.floor(absolute / 100);
  const fraction = String(absolute % 100).padStart(2, "0");
  const grouped = String(whole).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const prefix = currency === "USD" ? "$" : `${currency} `;
  return `${negative ? "-" : ""}${prefix}${grouped}.${fraction}`;
}

/**
 * Parse a dollar string such as "600", "600.5", or "$1,250.00" into integer cents.
 * Uses string/integer arithmetic (no float multiplication). Returns null when invalid.
 */
export function parseDollarsToCents(input: string): number | null {
  const cleaned = input.trim().replace(/,/g, "").replace(/^\$/, "").trim();
  const match = /^(\d{1,9})(?:\.(\d{1,2}))?$/.exec(cleaned);
  if (!match) {
    return null;
  }
  const whole = Number(match[1]);
  const fraction = (match[2] ?? "").padEnd(2, "0");
  const cents = whole * 100 + Number(fraction);
  return Number.isSafeInteger(cents) && cents >= 0 ? cents : null;
}

export function statusLabel(status: string): string {
  const labels: Record<string, string> = {
    pending_analysis: "Analyzing",
    pending_decision: "Needs decision",
    draft_staged: "Draft staged",
    awaiting_client: "Awaiting client",
    client_approved: "Client approved",
    client_declined: "Client declined",
    closed: "Closed",
  };
  return labels[status] ?? status;
}

export type Tone = "neutral" | "green" | "amber" | "red" | "blue" | "violet";

export function statusTone(status: string): Tone {
  const tones: Record<string, Tone> = {
    pending_analysis: "neutral",
    pending_decision: "amber",
    draft_staged: "blue",
    awaiting_client: "violet",
    client_approved: "green",
    client_declined: "red",
    closed: "neutral",
  };
  return tones[status] ?? "neutral";
}

export function pricingStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    included: "Included in retainer",
    priced: "Rate card",
    manual_priced: "Human priced",
    manual_pricing_required: "Manual pricing required",
  };
  return labels[status] ?? status;
}

export function pricingTone(status: string): Tone {
  const tones: Record<string, Tone> = {
    included: "green",
    priced: "blue",
    manual_priced: "violet",
    manual_pricing_required: "red",
  };
  return tones[status] ?? "neutral";
}

export function decisionLabel(decision: string | null): string {
  const labels: Record<string, string> = {
    quote: "Quote at list price",
    absorb: "Absorb as goodwill",
    park: "Park for later",
  };
  return decision ? (labels[decision] ?? decision) : "No decision yet";
}

export function eventLabel(eventType: string): string {
  const labels: Record<string, string> = {
    request_audited: "Request audited",
    decision_quote: "Quoted",
    decision_absorb: "Absorbed as goodwill",
    decision_park: "Parked for later",
    client_approved: "Client approved",
    client_declined: "Client declined",
    reminder_sent: "Follow-up staged",
  };
  return labels[eventType] ?? eventType;
}

export function eventTone(category: string | null): Tone {
  const tones: Record<string, Tone> = {
    quoted: "blue",
    approved: "green",
    absorbed_goodwill: "violet",
    parked: "amber",
    declined: "red",
    revenue_at_risk: "neutral",
  };
  if (!category) {
    return "neutral";
  }
  return tones[category] ?? "neutral";
}

export function formatDateTime(iso: string | null): string {
  if (!iso) {
    return "—";
  }
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(date);
}

export function formatBusinessHours(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) {
    return "No deadline";
  }
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return `${hours}h ${String(minutes).padStart(2, "0")}m`;
}

export function isOpenStatus(status: RequestStatus): boolean {
  return status === "pending_decision" || status === "draft_staged" || status === "awaiting_client";
}

export function isDecidable(status: RequestStatus): boolean {
  return status === "pending_decision" || status === "draft_staged";
}
