"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { ChartIcon, HomeIcon, InboxIcon, LockIcon, SparklesIcon } from "@/components/Icons";

interface NavItem {
  href: string;
  label: string;
  icon: typeof SparklesIcon;
  match: (pathname: string) => boolean;
}

export function NavLinks({ authed }: { authed: boolean }) {
  const pathname = usePathname();
  const items: NavItem[] = [
    {
      href: "/",
      label: "Home",
      icon: HomeIcon,
      match: (path) => path === "/",
    },
    {
      href: "/playground",
      label: "Playground",
      icon: SparklesIcon,
      match: (path) => path.startsWith("/playground"),
    },
  ];
  if (authed) {
    items.push(
      {
        href: "/queue",
        label: "Review Queue",
        icon: InboxIcon,
        match: (path) => path.startsWith("/queue") || path.startsWith("/requests"),
      },
      {
        href: "/revenue",
        label: "Revenue Tracker",
        icon: ChartIcon,
        match: (path) => path.startsWith("/revenue"),
      },
    );
  } else {
    items.push({
      href: "/login",
      label: "Owner demo",
      icon: LockIcon,
      match: (path) => path.startsWith("/login") || path.startsWith("/queue") || path.startsWith("/revenue") || path.startsWith("/requests"),
    });
  }

  return (
    <div className="side-links">
      {items.map((item) => {
        const Icon = item.icon;
        const active = item.match(pathname);
        return (
          <Link
            key={item.href}
            href={item.href}
            className={`side-link ${active ? "active" : ""}`}
            aria-current={active ? "page" : undefined}
          >
            <Icon size={16} />
            <span>{item.label}</span>
          </Link>
        );
      })}
    </div>
  );
}
