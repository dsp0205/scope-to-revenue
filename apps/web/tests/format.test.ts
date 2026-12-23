import { describe, expect, it } from "vitest";

import {
  eventTone,
  formatCents,
  formatDateTime,
  isDecidable,
  isOpenStatus,
  parseDollarsToCents,
  pricingStatusLabel,
  statusLabel,
  statusTone,
} from "@/lib/format";

describe("formatCents", () => {
  it("formats integer cents without floating point drift", () => {
    expect(formatCents(0)).toBe("$0.00");
    expect(formatCents(5)).toBe("$0.05");
    expect(formatCents(35000)).toBe("$350.00");
    expect(formatCents(43750)).toBe("$437.50");
    expect(formatCents(123456789)).toBe("$1,234,567.89");
    expect(formatCents(-250)).toBe("-$2.50");
  });

  it("formats non-USD currencies with a code prefix", () => {
    expect(formatCents(1000, "EUR")).toBe("EUR 10.00");
  });

  it("treats non-finite values as zero", () => {
    expect(formatCents(Number.NaN)).toBe("$0.00");
  });
});

describe("parseDollarsToCents", () => {
  it("parses whole and fractional dollar strings into integer cents", () => {
    expect(parseDollarsToCents("600")).toBe(60000);
    expect(parseDollarsToCents("600.5")).toBe(60050);
    expect(parseDollarsToCents("600.50")).toBe(60050);
    expect(parseDollarsToCents("$1,250.00")).toBe(125000);
    expect(parseDollarsToCents("0")).toBe(0);
  });

  it("rejects negatives, malformed input, and more than two decimals", () => {
    expect(parseDollarsToCents("-5")).toBeNull();
    expect(parseDollarsToCents("abc")).toBeNull();
    expect(parseDollarsToCents("10.999")).toBeNull();
    expect(parseDollarsToCents("")).toBeNull();
    expect(parseDollarsToCents("1e5")).toBeNull();
  });
});

describe("labels and tones", () => {
  it("maps statuses, pricing statuses, and ledger categories", () => {
    expect(statusLabel("pending_decision")).toBe("Needs decision");
    expect(statusTone("pending_decision")).toBe("amber");
    expect(statusLabel("client_approved")).toBe("Client approved");
    expect(pricingStatusLabel("manual_pricing_required")).toBe("Manual pricing required");
    expect(eventTone("absorbed_goodwill")).toBe("violet");
    expect(eventTone(null)).toBe("neutral");
  });

  it("knows which statuses are open or decidable", () => {
    expect(isOpenStatus("pending_decision")).toBe(true);
    expect(isOpenStatus("pending_analysis")).toBe(false);
    expect(isDecidable("pending_decision")).toBe(true);
    expect(isDecidable("draft_staged")).toBe(true);
    expect(isDecidable("client_approved")).toBe(false);
  });

  it("formats missing dates as an em dash", () => {
    expect(formatDateTime(null)).toBe("—");
  });
});
