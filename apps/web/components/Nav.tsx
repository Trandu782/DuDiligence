"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { DataFreshnessBadge } from "@/components/DataFreshnessBadge";
import { Badge } from "@/components/ui/Badge";
import { MenuIcon, SettingsIcon, XIcon } from "@/components/ui/Icons";
import { isStrategyLabBetaEnabled } from "@/lib/strategy-lab/feature";

interface NavItem {
  href: string;
  label: string;
  beta?: boolean;
}

const baseLinks: NavItem[] = [
  { href: "/market", label: "Market" },
  { href: "/portfolio", label: "Portfolio" },
  { href: "/optimize", label: "Optimize" },
];

const links: NavItem[] = [
  ...baseLinks,
  ...(isStrategyLabBetaEnabled()
    ? [{ href: "/strategy-lab", label: "Strategy Lab", beta: true }]
    : []),
];

export function Nav() {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);
  const settingsActive =
    pathname === "/settings" || pathname.startsWith("/settings/");

  return (
    <header className="sticky top-0 z-30 border-b border-hairline bg-page/90 pt-[env(safe-area-inset-top)] backdrop-blur-sm">
      <nav
        aria-label="Primary"
        className="mx-auto flex h-14 max-w-[1440px] items-center justify-between gap-4 px-4 sm:px-6 lg:px-8"
      >
        <div className="flex items-center gap-6">
          <Link
            href="/"
            onClick={() => setMobileOpen(false)}
            className="inline-flex items-center gap-2 whitespace-nowrap text-[15px] font-medium text-fg transition-colors duration-150 ease-unslop hover:text-fg-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 focus-visible:ring-offset-page rounded-md"
          >
            <Image
              src="/logo-mark.png"
              alt="DuDiligence logo"
              width={28}
              height={28}
              className="h-7 w-7 shrink-0 rounded-md object-cover"
              priority
            />
            <span>DuDiligence</span>
          </Link>

          <ul className="hidden md:flex md:items-center md:gap-1">
            {links.map((link) => {
              const active =
                pathname === link.href || pathname.startsWith(`${link.href}/`);
              return (
                <li key={link.href}>
                  <Link
                    href={link.href}
                    aria-current={active ? "page" : undefined}
                    className={`inline-flex h-9 items-center gap-1.5 rounded-md px-3 text-sm whitespace-nowrap transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 focus-visible:ring-offset-page ${
                      active
                        ? "bg-raised font-medium text-fg"
                        : "text-fg-secondary hover:bg-raised/60 hover:text-fg"
                    }`}
                  >
                    <span>{link.label}</span>
                    {link.beta && (
                      <Badge tone="accent" className="px-1.5 py-0.5 text-[10px] leading-none">
                        BETA
                      </Badge>
                    )}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>

        <div className="flex items-center gap-2">
          <div className="hidden sm:block">
            <DataFreshnessBadge />
          </div>
          <Link
            href="/settings"
            onClick={() => setMobileOpen(false)}
            aria-label="Settings"
            title="Settings"
            aria-current={settingsActive ? "page" : undefined}
            className={`inline-flex h-11 w-11 md:h-9 md:w-9 items-center justify-center rounded-lg md:rounded-md border transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 focus-visible:ring-offset-page ${
              settingsActive
                ? "border-strong bg-raised text-fg"
                : "border-transparent text-fg-secondary hover:bg-raised/60 hover:text-fg"
            }`}
          >
            <SettingsIcon size={17} />
          </Link>
          <button
            type="button"
            onClick={() => setMobileOpen((prev) => !prev)}
            aria-expanded={mobileOpen}
            aria-controls="mobile-nav-menu"
            aria-label={mobileOpen ? "Close navigation menu" : "Open navigation menu"}
            className="inline-flex h-11 w-11 items-center justify-center rounded-lg border border-hairline bg-surface text-fg-secondary transition-colors duration-150 ease-unslop hover:bg-raised hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent md:hidden"
          >
            {mobileOpen ? <XIcon size={18} /> : <MenuIcon size={18} />}
          </button>
        </div>
      </nav>

      {mobileOpen && (
        <div
          id="mobile-nav-menu"
          className="border-t border-hairline bg-page px-4 py-3 sm:px-6 md:hidden"
        >
          <ul className="space-y-1">
            {links.map((link) => {
              const active =
                pathname === link.href || pathname.startsWith(`${link.href}/`);
              return (
                <li key={link.href}>
                  <Link
                    href={link.href}
                    onClick={() => setMobileOpen(false)}
                    aria-current={active ? "page" : undefined}
                    className={`flex min-h-[44px] items-center justify-between rounded-lg px-3 text-sm transition-colors duration-150 ease-unslop ${
                      active
                        ? "bg-raised font-medium text-fg"
                        : "text-fg-secondary hover:bg-raised/60 hover:text-fg"
                    }`}
                  >
                    <span>{link.label}</span>
                    {link.beta && (
                      <Badge tone="accent" className="px-1.5 py-0.5 text-[10px] leading-none">
                        BETA
                      </Badge>
                    )}
                  </Link>
                </li>
              );
            })}
          </ul>
          <div className="mt-2 border-t border-hairline pt-2">
            <Link
              href="/settings"
              onClick={() => setMobileOpen(false)}
              aria-current={settingsActive ? "page" : undefined}
              className={`flex min-h-[44px] items-center gap-2.5 rounded-lg px-3 text-sm transition-colors duration-150 ease-unslop ${
                settingsActive
                  ? "bg-raised font-medium text-fg"
                  : "text-fg-secondary hover:bg-raised/60 hover:text-fg"
              }`}
            >
              <SettingsIcon size={16} />
              <span>Settings</span>
            </Link>
          </div>
          <div className="mt-3 border-t border-hairline pt-3 sm:hidden">
            <DataFreshnessBadge />
          </div>
        </div>
      )}
    </header>
  );
}
