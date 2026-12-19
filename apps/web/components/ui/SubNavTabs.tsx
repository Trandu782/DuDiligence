"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export interface SubNavBadge {
  label: string;
  tone?: "live" | "eod" | "accent" | "neutral";
}

export interface SubNavTabItem {
  label: string;
  href: string;
  exact?: boolean;
  badge?: SubNavBadge;
}

export interface SubNavTabsProps {
  items: readonly SubNavTabItem[];
  ariaLabel: string;
  className?: string;
}

function isTabActive(pathname: string, item: SubNavTabItem): boolean {
  if (item.exact) {
    return pathname === item.href;
  }
  return pathname === item.href || pathname.startsWith(`${item.href}/`);
}

function renderBadge(badge: SubNavBadge) {
  const tone = badge.tone ?? "neutral";
  if (tone === "live") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-positive/25 bg-positive-subtle px-1.5 py-0.5 font-mono text-[10px] leading-none font-medium text-positive">
        <span className="h-1.5 w-1.5 rounded-full bg-positive" aria-hidden="true" />
        {badge.label}
      </span>
    );
  }
  if (tone === "accent") {
    return (
      <span className="inline-flex items-center rounded-full border border-accent/25 bg-accent-subtle px-1.5 py-0.5 font-mono text-[10px] leading-none font-medium text-accent-ink">
        {badge.label}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded-full border border-hairline bg-raised px-1.5 py-0.5 font-mono text-[10px] leading-none font-medium text-fg-muted">
      {badge.label}
    </span>
  );
}

export function SubNavTabs({ items, ariaLabel, className = "" }: SubNavTabsProps) {
  const pathname = usePathname();

  return (
    <nav
      aria-label={ariaLabel}
      className={`overflow-x-auto border-b border-hairline ${className}`}
    >
      <div className="flex min-w-max items-center gap-1">
        {items.map((item) => {
          const active = isTabActive(pathname, item);
          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={`inline-flex shrink-0 items-center gap-2 whitespace-nowrap min-h-[44px] md:min-h-[40px] border-b-2 px-3.5 py-2 text-sm transition-colors duration-150 ease-unslop focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-inset ${
                active
                  ? "border-accent font-medium text-fg"
                  : "border-transparent text-fg-secondary hover:text-fg"
              }`}
            >
              <span>{item.label}</span>
              {item.badge && renderBadge(item.badge)}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
