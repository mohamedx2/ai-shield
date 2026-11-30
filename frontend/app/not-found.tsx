import Link from "next/link";

export default function NotFound() {
  return (
    <div className="flex min-h-[60vh] items-center justify-center px-4">
      <div className="panel max-w-md p-6 text-center">
        <div className="label">404</div>
        <h1 className="mt-3 font-display text-2xl font-700 text-fg">
          No such panel
        </h1>
        <p className="mt-3 text-[0.875rem] text-muted">
          The console has four sections. This is not one of them.
        </p>
        <Link
          href="/"
          className="mt-6 inline-block rounded-xl border border-accent-dim px-4 py-2.5 min-h-11 font-display text-[0.8125rem] tracking-[0.16em] text-accent uppercase transition-colors hover:bg-accent/10"
        >
          Back to status
        </Link>
      </div>
    </div>
  );
}
