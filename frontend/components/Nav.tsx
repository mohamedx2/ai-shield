"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

/* Icons: 24-grid stroke paths (Lucide, ISC licence), inherit currentColor. */
const ICONS: Record<string, ReactNode> = {
  status: <path d="M22 12h-4l-3 9L9 3l-3 9H2" />,
  metrics: (
    <>
      <path d="M3 3v18h18" />
      <path d="m19 9-5 5-4-4-3 3" />
    </>
  ),
  logs: (
    <>
      <path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z" />
      <path d="M14 2v4a2 2 0 0 0 2 2h4" />
      <path d="M8 13h8" />
      <path d="M8 17h5" />
    </>
  ),
  alerts: (
    <>
      <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
      <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
    </>
  ),
};

const SECTIONS = [
  { href: "/", code: "01", label: "Statut", icon: "status" },
  { href: "/metriques", code: "02", label: "Métriques", icon: "metrics" },
  { href: "/logs", code: "03", label: "Journaux", icon: "logs" },
  { href: "/alertes", code: "04", label: "Alertes", icon: "alerts" },
];

function Icon({ name }: { name: string }) {
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.9"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {ICONS[name]}
    </svg>
  );
}

/** Countdown to the automatic refresh, so the interval is never a surprise. */
function useTick(active: boolean) {
  const [seconds, setSeconds] = useState(15);

  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setSeconds((s) => (s <= 1 ? 15 : s - 1)), 1000);
    return () => clearInterval(timer);
  }, [active]);

  return seconds;
}

export function Nav() {
  const pathname = usePathname();
  const router = useRouter();
  const [auto, setAuto] = useState(true);
  const seconds = useTick(auto);

  // router.refresh() re-runs the Server Components, which re-run the Prometheus
  // and Loki queries. A client-side poll would need a second copy of every
  // query and a serialiser for the results; this has neither.
  useEffect(() => {
    if (!auto) return;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") router.refresh();
    }, 15_000);
    return () => clearInterval(timer);
  }, [auto, router]);

  const refresh = (
    <button
      type="button"
      onClick={() => setAuto((value) => !value)}
      className={`flex min-h-11 items-center gap-2.5 rounded-xl border px-3 text-[0.875rem] transition-colors duration-150 ${
        auto
          ? "border-ok/30 bg-ok/8 text-ok hover:bg-ok/12"
          : "border-line text-muted hover:border-line-lit hover:text-fg"
      }`}
      aria-pressed={auto}
      aria-label={auto ? "Actualisation automatique active, cliquer pour la suspendre" : "Actualisation suspendue, cliquer pour la reprendre"}
    >
      <span className={`h-2 w-2 rounded-full ${auto ? "pulse bg-ok text-ok" : "bg-dim"}`} aria-hidden="true" />
      <span className="font-500">{auto ? "Direct" : "En pause"}</span>
      <span className="readout ml-auto text-[0.8125rem] opacity-80">{auto ? `${seconds}s` : "—"}</span>
    </button>
  );

  return (
    <header className="glass sticky top-0 z-30 border-b border-line lg:h-screen lg:w-64 lg:shrink-0 lg:border-r lg:border-b-0">
      <div className="flex items-center gap-3 px-4 py-3 sm:px-6 lg:flex-col lg:items-stretch lg:gap-0 lg:px-4 lg:py-6">
        <Link href="/" className="flex items-center gap-3 rounded-xl px-2 py-1 lg:mb-8" aria-label="AI-Shield, accueil">
          <ShieldMark />
          <div className="leading-tight">
            <div className="font-display text-[1.0625rem] font-700 tracking-[0.12em] text-fg uppercase">
              AI-Shield
            </div>
            <div className="text-[0.75rem] text-dim">Console de détection</div>
          </div>
        </Link>

        <div className="ml-auto lg:hidden">{refresh}</div>

        <p className="label mb-2 hidden px-3 lg:block">Navigation</p>
        <nav aria-label="Sections" className="hidden lg:flex lg:flex-col lg:gap-1">
          {SECTIONS.map((section) => {
            const active = pathname === section.href;
            return (
              <Link
                key={section.href}
                href={section.href}
                aria-current={active ? "page" : undefined}
                className={`group relative flex min-h-11 items-center gap-3 rounded-xl px-3 text-[0.9375rem] transition-colors duration-150 ${
                  active
                    ? "bg-panel-2 font-500 text-fg"
                    : "text-muted hover:bg-panel-2/60 hover:text-fg"
                }`}
              >
                {active ? (
                  <span className="absolute top-2 bottom-2 left-0 w-1 rounded-full bg-accent" aria-hidden="true" />
                ) : null}
                <span className={active ? "text-accent" : "text-dim group-hover:text-muted"}>
                  <Icon name={section.icon} />
                </span>
                {section.label}
                <span className={`readout ml-auto text-[0.75rem] ${active ? "text-accent" : "text-dim"}`}>
                  {section.code}
                </span>
              </Link>
            );
          })}
        </nav>

        <div className="mt-auto hidden lg:block">
          <div className="mb-3 rounded-xl border border-line bg-panel/70 p-3">
            <p className="label mb-1">Hôte</p>
            <p className="readout text-[0.8125rem] text-muted">127.0.0.1 · monitor</p>
          </div>
          {refresh}
        </div>
      </div>

      {/* Mobile: horizontally scrollable tabs, 44px tall targets */}
      <nav aria-label="Sections" className="flex gap-1 overflow-x-auto px-3 pb-2 lg:hidden">
        {SECTIONS.map((section) => {
          const active = pathname === section.href;
          return (
            <Link
              key={section.href}
              href={section.href}
              aria-current={active ? "page" : undefined}
              className={`flex min-h-11 shrink-0 items-center gap-2 rounded-xl px-3 text-[0.875rem] transition-colors duration-150 ${
                active ? "bg-panel-2 text-fg" : "text-muted hover:text-fg"
              }`}
            >
              <span className={active ? "text-accent" : "text-dim"}>
                <Icon name={section.icon} />
              </span>
              {section.label}
            </Link>
          );
        })}
      </nav>
    </header>
  );
}

function ShieldMark() {
  return (
    <span className="grid h-10 w-10 place-items-center rounded-xl bg-gradient-to-br from-accent-strong to-accent-dim shadow-[0_6px_20px_-8px_var(--color-accent-strong)]">
      <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <path
          d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"
          stroke="#fff"
          strokeWidth="1.8"
          strokeLinejoin="round"
        />
        <path d="M8 12.2h2.2l1.2-2.6 1.7 5.4 1.3-2.8H16" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </span>
  );
}
