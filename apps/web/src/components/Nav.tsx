import Link from "next/link";

import { LogOutIcon } from "@/components/Icons";
import { NavLinks } from "@/components/NavLinks";
import { isOwnerAuthenticated } from "@/lib/auth";

export async function Nav() {
  const authed = await isOwnerAuthenticated();
  return (
    <aside className="sidebar">
      <Link href="/playground" className="side-brand" aria-label="Scope and Revenue home">
        <span className="brand-mark" aria-hidden="true">
          S
        </span>
        <span className="brand-text">
          <strong>Scope &amp; Revenue</strong>
          <span>Out-of-scope request desk</span>
        </span>
      </Link>

      <nav className="side-nav" aria-label="Primary">
        <span className="side-label">Workspace</span>
        <NavLinks authed={authed} />
      </nav>

      <div className="side-footer">
        <div className="side-status">
          <span className="status-dot" aria-hidden="true" />
          <span>Draft-only · never auto-sends</span>
        </div>
        {authed ? (
          <form action="/api/auth/logout" method="post" className="side-account">
            <span className="owner-chip">Owner desk</span>
            <button type="submit" className="side-signout">
              <LogOutIcon size={15} />
              <span>Sign out</span>
            </button>
          </form>
        ) : null}
      </div>
    </aside>
  );
}
