import type { Metadata } from "next";
import { Instrument_Serif, Inter } from "next/font/google";
import type { ReactNode } from "react";

import { Nav } from "@/components/Nav";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});

const instrumentSerif = Instrument_Serif({
  subsets: ["latin"],
  weight: "400",
  style: ["normal", "italic"],
  variable: "--font-instrument-serif",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Scope & Revenue — out-of-scope request desk",
  description:
    "Catch out-of-scope client requests, audit them against the contract, price them deterministically, and stage draft replies for the owner.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={`${inter.variable} ${instrumentSerif.variable}`}>
      <body>
        <div className="app-shell">
          <Nav />
          <div className="app-main">
            <main className="page">{children}</main>
            <footer className="footer">
              Draft-only by design — replies are staged for owner review and never sent automatically.
              All prices are computed in pure Python from the signed rate card.
            </footer>
          </div>
        </div>
      </body>
    </html>
  );
}
