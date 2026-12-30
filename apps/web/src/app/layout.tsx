import type { Metadata } from "next";
import { Montserrat } from "next/font/google";
import type { ReactNode } from "react";

import { Nav } from "@/components/Nav";
import { SITE } from "@/lib/site";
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
              <div className="footer-credit">
                <span>
                  Built by{" "}
                  <a href={SITE.linkedinUrl} target="_blank" rel="noopener noreferrer">
                    {SITE.authorName}
                  </a>
                </span>
                <span className="footer-sep" aria-hidden="true">
                  ·
                </span>
                <a href={SITE.repoUrl} target="_blank" rel="noopener noreferrer">
                  Source on GitHub ↗
                </a>
                <span className="footer-sep" aria-hidden="true">
                  ·
                </span>
                <a href={SITE.linkedinUrl} target="_blank" rel="noopener noreferrer">
                  LinkedIn ↗
                </a>
              </div>
              <p className="footer-note">
                Scope &amp; Revenue is a demo project. Replies are saved as drafts for the owner to
                review — nothing is sent to clients automatically. Prices are calculated in code
                from the contract and rate card.
              </p>
            </footer>
          </div>
        </div>
      </body>
    </html>
  );
}
