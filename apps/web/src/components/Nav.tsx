import Link from "next/link";

import { GitHubIcon, LinkedInIcon, LogOutIcon } from "@/components/Icons";
import { NavLinks } from "@/components/NavLinks";
import { getSessionRole } from "@/lib/auth";
import { SITE } from "@/lib/site";

export async function Nav() {
  const role = await getSessionRole();
  const authed = role !== null;
  return (
    <aside className="sidebar">
      <Link href="/" className="side-brand" aria-label="Scope and Revenue home">
        <span className="brand-mark" aria-hidden="true">
          S
        </span>
        <span className="brand-text">
          <strong>Scope &amp; Revenue</strong>
          <span>Demo · add-on quote checker</span>
        </span>
      </Link>

      <nav className="side-nav" aria-label="Primary">
        <span className="side-label">Menu</span>
        <NavLinks authed={authed} />
      </nav>

      <div className="side-footer">
        <div className="side-status">
          <span className="status-dot" aria-hidden="true" />
          <span>Demo · replies stay as drafts</span>
        </div>
        <div className="side-credit">
          <span className="side-author">Built by {SITE.authorName}</span>
          <a
            className="side-ext"
            href={SITE.repoUrl}
            target="_blank"
            rel="noopener noreferrer"
          >
            <GitHubIcon size={14} />
            <span>Source on GitHub</span>
          </a>
          <a
            className="side-ext"
            href={SITE.linkedinUrl}
            target="_blank"
            rel="noopener noreferrer"
          >
            <LinkedInIcon size={14} />
            <span>LinkedIn</span>
          </a>
        </div>
        {authed ? (
          <form action="/api/auth/logout" method="post" className="side-account">
            <span className="owner-chip">{role === "owner" ? "Owner" : "Demo visitor"}</span>
            <button type="submit" className="side-signout">
              <LogOutIcon size={15} />
              <span>{role === "owner" ? "Sign out" : "Exit demo"}</span>
            </button>
          </form>
        ) : null}
      </div>
    </aside>
  );
}
