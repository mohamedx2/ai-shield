import type { ReactNode } from "react";

export type Tone = "ok" | "warn" | "crit" | "idle" | "unknown";

const TONE_TEXT: Record<Tone, string> = {
  ok: "text-ok",
  warn: "text-warn",
  crit: "text-crit",
  idle: "text-fg",
  unknown: "text-dim",
};

const TONE_DOT: Record<Tone, string> = {
  ok: "bg-ok text-ok",
  warn: "bg-warn text-warn",
  crit: "bg-crit text-crit",
  idle: "bg-dim text-dim",
  unknown: "bg-dim text-dim",
};

const TONE_BAR: Record<Tone, string> = {
  ok: "bg-ok",
  warn: "bg-warn",
  crit: "bg-crit",
  idle: "bg-accent",
  unknown: "bg-line-lit",
};

export function StatusDot({ tone, pulse = false }: { tone: Tone; pulse?: boolean }) {
  return (
    <span
      className={`inline-block h-2 w-2 shrink-0 rounded-full ${TONE_DOT[tone]} ${pulse ? "pulse" : ""}`}
      aria-hidden="true"
    />
  );
}

export function Panel({
  title,
  code,
  right,
  children,
  lit = false,
  className = "",
  index = 0,
}: {
  title?: string;
  code?: string;
  right?: ReactNode;
  children: ReactNode;
  lit?: boolean;
  className?: string;
  index?: number;
}) {
  return (
    <section
      className={`panel rise ${lit ? "panel-lit" : ""} ${className}`}
      style={{ "--i": index } as React.CSSProperties}
    >
      {title ? (
        <header className="flex flex-wrap items-center gap-3 border-b border-line px-5 py-3.5">
          {code ? (
            <span className="readout rounded-md bg-accent/12 px-1.5 py-0.5 text-[0.75rem] text-accent">
              {code}
            </span>
          ) : null}
          <h2 className="font-display text-[0.9375rem] font-600 text-fg">{title}</h2>
          <div className="ml-auto flex items-center gap-3">{right}</div>
        </header>
      ) : null}
      {children}
    </section>
  );
}

/**
 * A single number, large.
 *
 * `value` is a string rather than a number on purpose. The caller decides
 * whether a missing reading is "0" or "—", and this component must not be in a
 * position to quietly substitute one for the other.
 */
export function Stat({
  label,
  value,
  unit,
  tone = "idle",
  note,
  index = 0,
}: {
  label: string;
  value: string;
  unit?: string;
  tone?: Tone;
  note?: string;
  index?: number;
}) {
  return (
    <div
      className="rise relative border-r border-b border-line px-5 py-4 last:border-r-0"
      style={{ "--i": index } as React.CSSProperties}
    >
      <span className={`absolute top-4 left-0 h-6 w-[3px] rounded-r-full ${TONE_BAR[tone]}`} aria-hidden="true" />
      <div className="label">{label}</div>
      <div className="mt-2 flex items-baseline gap-1.5">
        <span className={`readout text-[1.875rem] leading-none font-500 ${TONE_TEXT[tone]}`}>
          {value}
        </span>
        {unit ? <span className="readout text-[0.8125rem] text-dim">{unit}</span> : null}
      </div>
      {note ? <div className="mt-2 text-[0.8125rem] leading-snug text-muted">{note}</div> : null}
    </div>
  );
}

/**
 * Shown when a data source is unreachable.
 *
 * A monitoring console must never render an empty panel when the thing it
 * monitors is down -- that is indistinguishable from "nothing is happening",
 * which is the exact failure this dashboard exists to prevent. So the failure
 * is loud, named, and takes the space the data would have.
 */
export function UpstreamNotice({
  source,
  message,
  detail,
}: {
  source: string;
  message: string;
  detail?: string;
}) {
  return (
    <div role="alert" className="flex items-start gap-3 rounded-xl border border-crit/40 bg-crit/10 px-4 py-3">
      <span className="mt-1.5"><StatusDot tone="crit" pulse /></span>
      <div className="min-w-0">
        <p className="text-[0.875rem] font-600 text-crit">{source} injoignable</p>
        <p className="readout mt-1 text-[0.8125rem] text-fg">{message}</p>
        {detail ? <p className="readout mt-0.5 text-[0.8125rem] break-words text-muted">{detail}</p> : null}
      </div>
    </div>
  );
}

export function EmptyRow({ children, colSpan }: { children: ReactNode; colSpan: number }) {
  return (
    <tr>
      <td colSpan={colSpan} className="px-4 py-10 text-center">
        <p className="text-[0.875rem] text-dim">{children}</p>
      </td>
    </tr>
  );
}

export function PageHeader({
  code,
  title,
  subtitle,
  meta,
}: {
  code: string;
  title: string;
  subtitle: string;
  meta?: ReactNode;
}) {
  return (
    <div className="rise mb-8 flex flex-wrap items-end justify-between gap-x-8 gap-y-4">
      <div>
        <div className="flex items-center gap-3">
          <span className="readout rounded-lg bg-accent/12 px-2 py-1 text-[0.8125rem] text-accent">{code}</span>
          <h1 className="font-display text-[1.875rem] leading-tight font-700 text-fg sm:text-[2.125rem]">
            {title.charAt(0) + title.slice(1).toLowerCase()}
          </h1>
        </div>
        <p className="mt-3 max-w-2xl text-[0.9375rem] leading-relaxed text-muted">{subtitle}</p>
      </div>
      {meta ? <div className="text-right">{meta}</div> : null}
    </div>
  );
}

export function SectionRule({ children }: { children: ReactNode }) {
  return (
    <div className="mt-10 mb-4 flex items-center gap-4">
      <span className="text-[0.8125rem] font-600 tracking-[0.06em] text-muted uppercase shrink-0">{children}</span>
      <span className="h-px flex-1 bg-line" />
    </div>
  );
}
