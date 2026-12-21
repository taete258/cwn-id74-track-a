"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import type { Role } from "@/lib/rules";

type HeaderUser = {
  username: string;
  role: Role;
  unit_code: string | null;
};

const ROLE_LABELS: Record<Role, string> = {
  staff: "ผู้ส่งงาน",
  reviewer: "ผู้ตรวจทาน",
  admin: "ผู้ดูแลระบบ",
};

const NAV_ITEMS: Array<{ href: string; label: string; roles: Role[] }> = [
  { href: "/submit", label: "ส่งงาน", roles: ["staff"] },
  { href: "/results", label: "ผลการตรวจ", roles: ["staff", "reviewer"] },
  { href: "/report", label: "รายงานรายวัน", roles: ["reviewer"] },
  { href: "/telemetry", label: "สถานะระบบ", roles: ["admin"] },
];

export function AppHeader({ user }: { user: HeaderUser }) {
  const pathname = usePathname();
  const router = useRouter();
  const [loggingOut, setLoggingOut] = useState(false);

  const visibleLinks = NAV_ITEMS.filter((item) => item.roles.includes(user.role));

  const handleLogout = async () => {
    setLoggingOut(true);
    try {
      await fetch("/api/logout", { method: "POST" });
    } finally {
      router.push("/login");
      router.refresh();
    }
  };

  return (
    <header className="site-header">
      <div className="header-inner">
        <Link href="/" className="brand-link">
          <img src="/logo.png" alt="SiteGate" className="brand-logo" />
          <span>SiteGate</span>
        </Link>

        <nav className="nav-links" aria-label="เมนูหลัก">
          {visibleLinks.map((item) => {
            const active = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`nav-link${active ? " nav-link-active" : ""}`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>

        <div className="user-bar">
          <span className="user-badge">
            {user.username} ({ROLE_LABELS[user.role]}
            {user.unit_code ? ` · ${user.unit_code}` : ""})
          </span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={handleLogout}
            disabled={loggingOut}
          >
            {loggingOut ? "กำลังออก..." : "ออกจากระบบ"}
          </button>
        </div>
      </div>
    </header>
  );
}
