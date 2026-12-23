import type { Metadata } from "next";

import { QueueClient } from "@/components/QueueClient";

export const metadata: Metadata = {
  title: "Review Queue — Scope & Revenue",
};

export default function QueuePage() {
  return <QueueClient />;
}
