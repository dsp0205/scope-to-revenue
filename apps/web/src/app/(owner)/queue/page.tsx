import type { Metadata } from "next";

import { QueueClient } from "@/components/QueueClient";
import { getSessionRole } from "@/lib/auth";

export const metadata: Metadata = {
  title: "Review Queue — Scope & Revenue",
};

export default async function QueuePage() {
  const role = await getSessionRole();
  return <QueueClient canReset={role === "owner"} />;
}
