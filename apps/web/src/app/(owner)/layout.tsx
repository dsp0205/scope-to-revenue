import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { isOwnerAuthenticated } from "@/lib/auth";

export default async function OwnerLayout({ children }: { children: ReactNode }) {
  if (!(await isOwnerAuthenticated())) {
    redirect("/login");
  }
  return <>{children}</>;
}
