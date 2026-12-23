import type { Metadata } from "next";
import type { ReactNode } from "react";

import { Nav } from "@/components/Nav";
import "./globals.css";

export const metadata: Metadata = {
  title: "Scope & Revenue — out-of-scope request desk",
  description:
    "Catch out-of-scope client requests, audit them against the contract, price them deterministically, and stage draft replies for the owner.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Nav />
        <main className="page">{children}</main>
        <footer className="footer">
          Draft-only by design — replies are staged for owner review and never sent automatically. All
          prices are computed in pure Python from the signed rate card.
        </footer>
      </body>
    </html>
  );
}
