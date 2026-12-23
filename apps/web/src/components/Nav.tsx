import Link from "next/link";

import { isOwnerAuthenticated } from "@/lib/auth";

export async function Nav() {
  const authed = await isOwnerAuthenticated();
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <Link href="/playground" className="brand" aria-label="Scope and Revenue home">
          <span className="brand-mark" aria-hidden="true">
            S
          </span>
          <span className="brand-name">
            <strong>Scope &amp; Revenue</strong>
            <span>out-of-scope request desk</span>
          </span>
        </Link>
        <nav className="nav-links" aria-label="Primary">
          <Link href="/playground" className="nav-link">
            Playground
          </Link>
          {authed ? (
            <>
              <Link href="/queue" className="nav-link">
                Review Queue
              </Link>
              <Link href="/revenue" className="nav-link">
                Revenue Tracker
              </Link>
            </>
          ) : null}
        </nav>
        <div className="nav-actions">
          {authed ? (
            <>
              <span className="owner-chip">Owner desk</span>
              <form action="/api/auth/logout" method="post">
                <button type="submit" className="btn btn-ghost">
                  Sign out
                </button>
              </form>
            </>
          ) : (
            <Link href="/login" className="btn btn-ghost">
              Owner sign in
            </Link>
          )}
        </div>
      </div>
    </header>
  );
}
