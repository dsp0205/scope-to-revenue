import type { Metadata } from "next";
import { Montserrat } from "next/font/google";
import type { ReactNode } from "react";

import { Nav } from "@/components/Nav";
import "./globals.css";

const montserrat = Montserrat({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-montserrat",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Scope & Revenue — simple scope-to-quote demo",
  description:
    "A working demo that turns out-of-scope client requests into clear quotes: contract check, exact rate-card pricing, owner decision, draft reply, and revenue tracking.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={montserrat.variable}>
      <body>
        <div className="app-shell">
          <Nav />
          <div className="app-main">
            <main className="page">{children}</main>
            <footer className="footer">
              Scope &amp; Revenue is a demo project. Replies are saved as drafts for the owner to
              review — nothing is sent to clients automatically. Prices are calculated in code from
              the contract and rate card.
            </footer>
          </div>
        </div>
      </body>
    </html>
  );
}
