"use client";

import {
  AudioLines,
  BarChart3,
  CalendarDays,
  ChevronRight,
  LayoutDashboard,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  UploadCloud,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { Avatar } from "@/components/ui/Avatar";
import { ButtonLink } from "@/components/ui/Button";
import { useRuntimeSettings } from "@/lib/hooks/useRuntimeSettings";
import { cn } from "@/lib/cn";

const NAV_ITEMS = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/meetings", label: "Meetings", icon: CalendarDays },
  { href: "/upload", label: "Upload recording", icon: UploadCloud },
  { href: "/analytics", label: "Analytics", icon: BarChart3 },
  { href: "/settings", label: "Settings", icon: Settings },
] as const;

const SIDEBAR_STORAGE_KEY = "samci.sidebar.collapsed";

const PAGE_TITLES: Array<{ match: (pathname: string) => boolean; title: string }> = [
  { match: (path) => path === "/", title: "Dashboard" },
  { match: (path) => path === "/meetings", title: "Meetings" },
  { match: (path) => path.startsWith("/meetings/"), title: "Meeting detail" },
  { match: (path) => path === "/upload", title: "Upload recording" },
  { match: (path) => path === "/analytics", title: "Analytics" },
  { match: (path) => path === "/settings", title: "Settings" },
];

function pageTitle(pathname: string): string {
  return PAGE_TITLES.find((item) => item.match(pathname))?.title ?? "Workspace";
}

function isActive(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { displayName } = useRuntimeSettings();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const menuButtonRef = useRef<HTMLButtonElement>(null);

  // Restore the sidebar preference without a hydration mismatch (server renders
  // the expanded state, the effect applies the stored value).
  useEffect(() => {
    setCollapsed(window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === "true");
  }, []);

  useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!mobileOpen) return;
    closeButtonRef.current?.focus();
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMobileOpen(false);
        menuButtonRef.current?.focus();
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = previousOverflow;
    };
  }, [mobileOpen]);

  function toggleCollapsed() {
    setCollapsed((current) => {
      const next = !current;
      window.localStorage.setItem(SIDEBAR_STORAGE_KEY, String(next));
      return next;
    });
  }

  const nav = (
    <nav aria-label="Primary" className="mt-6 flex-1 space-y-1 px-3">
      {NAV_ITEMS.map((item) => {
        const Icon = item.icon;
        const active = isActive(pathname, item.href);
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? "page" : undefined}
            title={collapsed ? item.label : undefined}
            className={cn(
              "group relative flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors",
              "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white",
              active
                ? "bg-white/10 text-white"
                : "text-slate-300 hover:bg-white/5 hover:text-white",
              collapsed && "justify-center px-0",
            )}
          >
            {active ? (
              <span
                aria-hidden="true"
                className="absolute top-1/2 left-0 h-6 w-0.5 -translate-y-1/2 rounded-r bg-accent"
              />
            ) : null}
            <Icon aria-hidden="true" className="size-[18px] shrink-0" />
            <span className={cn("truncate", collapsed && "sr-only")}>{item.label}</span>
          </Link>
        );
      })}
    </nav>
  );

  const profile = (
    <Link
      href="/settings"
      title={collapsed ? `${displayName} — account settings` : undefined}
      className={cn(
        "flex items-center gap-3 rounded-xl border border-white/10 bg-white/5 p-2.5 transition-colors hover:bg-white/10",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white",
        collapsed && "justify-center border-transparent bg-transparent p-1.5",
      )}
    >
      <Avatar name={displayName} tone="inverse" className="ring-1 ring-white/15" />
      <span className={cn("min-w-0 flex-1", collapsed && "sr-only")}>
        <span className="block truncate text-sm font-medium text-white">{displayName}</span>
        <span className="block truncate text-xs text-slate-400">Account settings</span>
      </span>
      {!collapsed ? (
        <ChevronRight aria-hidden="true" className="size-4 shrink-0 text-slate-400" />
      ) : null}
    </Link>
  );

  const brand = (
    <Link
      href="/"
      className={cn(
        "flex items-center gap-3 rounded-lg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white",
        collapsed && "justify-center",
      )}
    >
      <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-accent text-white shadow-sm">
        <AudioLines aria-hidden="true" className="size-5" />
      </span>
      <span className={cn("min-w-0", collapsed && "sr-only")}>
        <span className="block truncate text-sm font-semibold tracking-tight text-white">
          Meeting Intelligence
        </span>
        <span className="block text-[11px] tracking-wide text-slate-400 uppercase">
          SAMCI workspace
        </span>
      </span>
    </Link>
  );

  return (
    <div className="min-h-screen bg-canvas">
      <a
        href="#main-content"
        className="sr-only rounded-lg bg-surface px-4 py-2 text-sm font-medium text-ink focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-[60]"
      >
        Skip to content
      </a>

      {/* Desktop sidebar */}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-30 hidden flex-col bg-navy px-3 py-5 transition-[width] duration-200 lg:flex",
          collapsed ? "w-[76px]" : "w-[264px]",
        )}
        aria-label="Sidebar"
      >
        <div className="px-2">{brand}</div>
        {nav}
        <div className="space-y-3 px-1 pt-4">
          {profile}
          <button
            type="button"
            onClick={toggleCollapsed}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!collapsed}
            className={cn(
              "flex w-full items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium text-slate-400 transition-colors hover:bg-white/5 hover:text-white",
              "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white",
              collapsed && "justify-center px-0",
            )}
          >
            {collapsed ? (
              <PanelLeftOpen aria-hidden="true" className="size-4" />
            ) : (
              <PanelLeftClose aria-hidden="true" className="size-4" />
            )}
            <span className={cn(collapsed && "sr-only")}>Collapse sidebar</span>
          </button>
        </div>
      </aside>

      {/* Mobile drawer */}
      <div
        className={cn(
          "fixed inset-0 z-40 bg-navy/50 backdrop-blur-[2px] transition-opacity lg:hidden",
          mobileOpen ? "opacity-100" : "pointer-events-none opacity-0",
        )}
        onClick={() => setMobileOpen(false)}
        aria-hidden="true"
      />
      <aside
        id="mobile-navigation"
        aria-label="Sidebar"
        inert={!mobileOpen}
        className={cn(
          "fixed inset-y-0 left-0 z-50 flex w-[280px] flex-col bg-navy px-3 py-5 transition-transform duration-200 lg:hidden",
          mobileOpen ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className="flex items-center justify-between gap-2 px-2">
          {brand}
          <button
            ref={closeButtonRef}
            type="button"
            onClick={() => {
              setMobileOpen(false);
              menuButtonRef.current?.focus();
            }}
            aria-label="Close navigation"
            className="rounded-lg p-2 text-slate-300 hover:bg-white/10 hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
            tabIndex={mobileOpen ? 0 : -1}
          >
            <X aria-hidden="true" className="size-5" />
          </button>
        </div>
        {nav}
        <div className="px-1 pt-4">{profile}</div>
      </aside>

      <div
        className={cn(
          "flex min-h-screen flex-col transition-[padding] duration-200",
          collapsed ? "lg:pl-[76px]" : "lg:pl-[264px]",
        )}
      >
        <header className="sticky top-0 z-20 border-b border-line bg-surface/90 backdrop-blur">
          <div className="flex h-16 items-center gap-3 px-4 sm:px-6 lg:px-8">
            <button
              ref={menuButtonRef}
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation"
              aria-controls="mobile-navigation"
              aria-expanded={mobileOpen}
              className="rounded-lg p-2 text-muted hover:bg-surface-muted hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent lg:hidden"
            >
              <Menu aria-hidden="true" className="size-5" />
            </button>

            <div className="min-w-0 flex-1">
              <p className="text-[11px] font-medium tracking-wide text-faint uppercase">
                Workspace
              </p>
              <p className="truncate text-sm font-semibold text-ink">{pageTitle(pathname)}</p>
            </div>

            <ButtonLink href="/upload" size="sm" className="hidden sm:inline-flex">
              <UploadCloud aria-hidden="true" className="size-4" />
              Upload recording
            </ButtonLink>
          </div>
        </header>

        <main
          id="main-content"
          tabIndex={-1}
          className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 focus:outline-none sm:px-6 lg:px-8 lg:py-8"
        >
          {children}
        </main>

        <footer className="border-t border-line px-4 py-4 sm:px-6 lg:px-8">
          <div className="mx-auto flex w-full max-w-[1440px] flex-col gap-1 text-xs text-faint sm:flex-row sm:items-center sm:justify-between">
            <span>Smart Audio Meeting &amp; Call Intelligence Engine</span>
            <span>Meetings, transcripts and decisions in one workspace</span>
          </div>
        </footer>
      </div>
    </div>
  );
}
