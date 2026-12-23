import type { Metadata } from "next";

import { PlaygroundClient } from "@/components/PlaygroundClient";

export const metadata: Metadata = {
  title: "Playground — Scope & Revenue",
};

export default function PlaygroundPage() {
  return <PlaygroundClient />;
}
