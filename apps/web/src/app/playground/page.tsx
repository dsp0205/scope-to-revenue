import type { Metadata } from "next";

import { PlaygroundClient } from "@/components/PlaygroundClient";
import { isOwnerAuthenticated } from "@/lib/auth";

export const metadata: Metadata = {
  title: "Playground — Scope & Revenue",
};

export default async function PlaygroundPage() {
  const authed = await isOwnerAuthenticated();
  return <PlaygroundClient authed={authed} />;
}
