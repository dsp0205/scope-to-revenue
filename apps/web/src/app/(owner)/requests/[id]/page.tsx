import type { Metadata } from "next";

import { RequestClient } from "@/components/RequestClient";

export const metadata: Metadata = {
  title: "Review request — Scope & Revenue",
};

export default async function RequestPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <RequestClient requestId={id} />;
}
