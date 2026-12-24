"use client";

import { Activity, CircleHelp, Rocket, FileCode2, Flame, FlaskConical, History, FolderTree, GitBranch, GitPullRequest, LayoutDashboard, ListChecks, Monitor, Moon, Network, Sun } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useSyncExternalStore } from "react";
import { AskPanel } from "@/components/ask-panel";
import { DATA_MODE } from "@/lib/api";

const links = [
  { href: "/change/", label: "Check my change", icon: Rocket, live: true },
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/files/", label: "Files", icon: FileCode2, live: true },
  { href: "/hotspots/", label: "Hotspots", icon: Flame, live: true },
  { href: "/map/", label: "Dependency graph", icon: Network },
  { href: "/repository/", label: "Repository", icon: FolderTree },
  { href: "/review/", label: "Pull request review", icon: GitPullRequest, live: true },
  { href: "/crossrepo/", label: "Other repositories", icon: GitBranch, live: true },
  { href: "/weakcheck/", label: "Weak tests", icon: FlaskConical, live: true },
  { href: "/replay/", label: "History replay", icon: History, live: true },
  { href: "/decisions/", label: "Decisions", icon: ListChecks },
  { href: "/results/", label: "Results", icon: Activity },
  { href: "/help/", label: "Help & glossary", icon: CircleHelp },
];
// Pages that read the local repository or run commands need `codetwin serve`; the demo and cloud data do not have them.
const shown = DATA_MODE === "live" ? links : links.filter((l) => !("live" in l));

// Theme lives on <html data-theme>; this store lets React read it without setState-in-effect.
const listeners = new Set<() => void>();
const subscribe = (cb: () => void) => {
  listeners.add(cb);
  return () => {
    listeners.delete(cb);
  };
};
type Theme = "system" | "light" | "dark";
const NEXT: Record<Theme, Theme> = { system: "light", light: "dark", dark: "system" };
const ICON = { system: Monitor, light: Sun, dark: Moon };
const themeNow = (): Theme => {
  const t = document.documentElement.dataset.theme;
  return t === "light" || t === "dark" ? t : "system";
};

function ThemeToggle() {
  const theme = useSyncExternalStore(subscribe, themeNow, (): Theme => "system");
  // A saved theme is applied before the first paint by the script in layout.tsx; the store reads it from there.
  // The button cycles system -> light -> dark -> system; "system" removes the saved choice.
  const toggle = () => {
    const next = NEXT[theme];
    if (next === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = next;
    listeners.forEach((cb) => cb());
    try {
      if (next === "system") localStorage.removeItem("codetwin-theme");
      else localStorage.setItem("codetwin-theme", next);
    } catch {
      // not persisted; fine
    }
  };
  const Icon = ICON[theme];
  return (
    <button onClick={toggle} aria-label={`Theme: ${theme}. Switch to ${NEXT[theme]}`} title={`Theme: ${theme}`}
      className="grid h-9 w-9 place-items-center rounded-lg border border-border bg-card text-muted transition hover:text-foreground">
      <Icon size={16} />
    </button>
  );
}

function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <Link href="/" className="flex items-center gap-2.5" aria-label="CodeTwin AI, overview">
      <span className="grid h-9 w-9 place-items-center rounded-xl text-white"
        style={{ background: "linear-gradient(135deg, var(--accent), var(--accent-2))" }}>
        <GitBranch size={18} aria-hidden />
      </span>
      {/* On a phone the header also holds five nav icons and the theme toggle: show the name only from sm up. */}
      <span className={`leading-tight ${compact ? "hidden sm:block" : ""}`}>
        <span className="block text-sm font-semibold tracking-tight">CodeTwin AI</span>
        <span className="block text-[11px] text-muted">risk-calibrated testing</span>
      </span>
    </Link>
  );
}

export function Shell({ banner, children }: { banner?: React.ReactNode; children: React.ReactNode }) {
  const path = usePathname();
  const norm = (p: string) => p.replace(/\/+$/, "") || "/";
  // Highlight the section (Decisions also on a decision's detail page); aria-current only on the exact page.
  const isActive = (href: string) => (href === "/" ? norm(path) === "/" : norm(path).startsWith(norm(href)));
  const current = (href: string) => (norm(path) === norm(href) ? "page" as const : undefined);
  return (
    <div className="min-h-screen md:flex">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-border bg-card px-4 py-5 md:flex">
        <Logo />
        <nav className="mt-8 flex flex-col gap-1" aria-label="Main">
          {shown.map(({ href, label, icon: Icon }) => (
            <Link key={href} href={href} aria-current={current(href)}
              className={`flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm transition ${
                isActive(href) ? "bg-accent-soft font-medium text-accent-ink" : "text-muted hover:bg-card-2 hover:text-foreground"}`}>
              <Icon size={17} aria-hidden />
              {label}
            </Link>
          ))}
        </nav>
        <p className="mt-auto text-[11px] leading-relaxed text-muted">
          Reads the CodeTwin API only. Source code never leaves your machine; Ask AI sends only the page&apos;s evidence to
          your LLM provider.
        </p>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-10 flex items-center justify-between gap-3 border-b border-border bg-background/80 px-4 py-3 backdrop-blur md:px-8">
          <div className="md:hidden"><Logo compact /></div>
          <nav className="flex gap-1 md:hidden" aria-label="Main (mobile)">
            {shown.map(({ href, label, icon: Icon }) => (
              <Link key={href} href={href} aria-label={label} aria-current={current(href)}
                className={`grid h-9 w-9 place-items-center rounded-lg ${isActive(href) ? "bg-accent-soft text-accent-ink" : "text-muted"}`}>
                <Icon size={17} />
              </Link>
            ))}
          </nav>
          <div className="ml-auto"><ThemeToggle /></div>
        </header>
        {banner}
        <main className="mx-auto max-w-6xl px-4 py-6 md:px-8 md:py-8">{children}</main>
        <Suspense fallback={null}><AskPanel /></Suspense>
      </div>
    </div>
  );
}
