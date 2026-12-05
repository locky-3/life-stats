import type { ComponentType, SVGProps } from "react";
import { NavLink, Outlet } from "react-router";
import { useHealth } from "../api/hooks";
import { HistoryIcon, PlugIcon, QuestIcon, ScrollIcon, SheetIcon } from "./Icons";

interface NavItem {
  to: string;
  label: string;
  testId: string;
  icon: ComponentType<SVGProps<SVGSVGElement>>;
}

const NAV_ITEMS: NavItem[] = [
  { to: "/", label: "Character", testId: "nav-sheet", icon: SheetIcon },
  { to: "/history", label: "History", testId: "nav-history", icon: HistoryIcon },
  { to: "/quests", label: "Quests", testId: "nav-quests", icon: QuestIcon },
  { to: "/connectors", label: "Connectors", testId: "nav-connectors", icon: PlugIcon },
  { to: "/rules", label: "Rules", testId: "nav-rules", icon: ScrollIcon },
];

function Logo() {
  return (
    <svg viewBox="0 0 64 64" className="h-8 w-8" aria-hidden="true">
      <defs>
        <linearGradient id="logo-g" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#f6dc9b" />
          <stop offset="1" stopColor="#b8862f" />
        </linearGradient>
      </defs>
      <path d="M32 3 58 17v30L32 61 6 47V17z" fill="#1a1524" stroke="url(#logo-g)" strokeWidth="4" />
      <path d="M32 16l5 10 11 2-8 8 2 11-10-5-10 5 2-11-8-8 11-2z" fill="url(#logo-g)" />
    </svg>
  );
}

export function Layout() {
  const health = useHealth();
  return (
    <div className="flex min-h-dvh flex-col">
      <a
        href="#main"
        className="sr-only-focusable fixed top-2 left-2 z-50 rounded-lg bg-gold px-3 py-2 font-semibold text-void"
      >
        Skip to content
      </a>
      {/* No backdrop-filter here: it would turn the header into the containing block of the fixed mobile nav. */}
      <header className="sticky top-0 z-40 border-b border-rim/80 bg-night/95">
        <div className="mx-auto flex max-w-6xl items-center gap-3 px-4 py-2.5 sm:px-6">
          <NavLink to="/" className="flex items-center gap-2 rounded-lg" aria-label="Statquest home">
            <Logo />
            <span className="font-display text-lg font-bold tracking-[0.12em] text-gold-bright">
              Statquest
            </span>
          </NavLink>
          {health.data?.demo_mode ? (
            <span
              data-testid="demo-badge"
              className="chip border-ember/50 bg-ember/15 text-ember"
              title="Demo mode: showing generated sample data. Configure a connector to use your own data."
            >
              Demo mode
            </span>
          ) : null}
          {/* One nav for all widths: a bottom tab bar on phones, inline links on desktop. */}
          <nav
            aria-label="Main"
            className="fixed inset-x-0 bottom-0 z-40 border-t border-rim bg-night/95 pb-[env(safe-area-inset-bottom)] md:static md:ml-auto md:border-0 md:bg-transparent md:pb-0"
          >
            <ul className="grid grid-cols-5 md:flex md:items-center md:gap-1">
              {NAV_ITEMS.map((item) => (
                <li key={item.to}>
                  <NavLink
                    to={item.to}
                    end={item.to === "/"}
                    data-testid={item.testId}
                    className={({ isActive }) =>
                      `flex flex-col items-center gap-0.5 px-1 py-2 text-[0.68rem] font-medium transition-colors md:flex-row md:gap-1.5 md:rounded-lg md:px-3 md:text-sm ${
                        isActive
                          ? "text-gold-bright md:bg-surface-3 md:shadow-[inset_0_-2px_0_var(--color-gold)]"
                          : "text-ink-soft hover:text-ink md:hover:bg-surface-2"
                      }`
                    }
                  >
                    <item.icon className="text-xl md:text-base" aria-hidden="true" />
                    {item.label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </nav>
        </div>
      </header>

      <main
        id="main"
        tabIndex={-1}
        className="mx-auto w-full max-w-6xl flex-1 px-4 pt-5 pb-28 focus:outline-none sm:px-6 md:pb-10"
      >
        <Outlet />
      </main>

      <footer className="hidden border-t border-rim/60 py-4 text-center text-xs text-muted md:block">
        Statquest {health.data?.version ? `v${health.data.version}` : ""} · local-first · your data never
        leaves this machine
      </footer>
    </div>
  );
}
