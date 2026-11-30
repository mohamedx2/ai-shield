"use client";

/**
 * Route-level error boundary.
 *
 * A monitoring console that white-screens during an incident is worse than
 * useless, so this states the failure in the same visual language as the rest
 * of the dashboard rather than rendering Next.js's default error page.
 */
export default function Error({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="flex min-h-[60vh] items-center justify-center px-4">
      <div className="panel panel-lit max-w-lg p-6">
        <div className="label text-crit">04 · render failure</div>
        <h1 className="mt-3 font-display text-2xl font-700 text-fg">
          A data source did not answer
        </h1>
        <p className="mt-3 text-[0.875rem] leading-relaxed text-muted">
          This page could not be rendered because one of the upstream services failed rather than
          returned an error. That is a fault in the stack, not in the dashboard — the rest of the
          console is still worth reading.
        </p>
        {error.digest ? (
          <p className="readout mt-4 text-[0.8125rem] text-dim">digest {error.digest}</p>
        ) : null}
        <button
          type="button"
          onClick={reset}
          className="mt-6 rounded-xl border border-accent-dim px-4 py-2.5 min-h-11 font-display text-[0.8125rem] tracking-[0.16em] text-accent uppercase transition-colors hover:bg-accent/10"
        >
          Retry
        </button>
      </div>
    </div>
  );
}
