import type { Metadata } from "next";

import { RevenueClient } from "@/components/RevenueClient";

export const metadata: Metadata = {
  title: "Revenue Tracker — Scope & Revenue",
};

export default function RevenuePage() {
  return <RevenueClient />;
}
