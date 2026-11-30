import { PageHeader, Panel, Stat, UpstreamNotice } from "@/components/ui";
import { LAB_SELECTOR, LokiError, labelNames, queryRange } from "@/lib/loki";
import { formatLokiTime, tryPrettyJson, truncate } from "@/lib/format";

export const dynamic = "force-dynamic";

const WINDOWS = [
  { label: "15 min", seconds: 900 },
  { label: "1 h", seconds: 3600 },
  { label: "6 h", seconds: 21_600 },
];

/**
 * A whitelist of selectors.
 *
 * A free-text LogQL box would let anyone with access to this page run an
 * arbitrary query against the log store. The dashboard is loopback-only, but
 * "loopback-only" is a deployment property, not a property of this code, and a
 * selector cannot be turned into a file read or an SSRF. The cost is that a new
 * stream needs an entry here, which is a fair trade for a page that cannot be
 * repurposed into a query injector.
 */
const SELECTORS = [
  { value: LAB_SELECTOR, label: 'lab  {stream="lab"}', note: "Synthetic attack events" },
  { value: '{job=~".+"}', label: "all streams", note: "Everything Alloy is shipping" },
  { value: '{stream="lab"} |= "ssh_auth_failure"', label: "lab · ssh failures", note: "Filtered" },
  { value: '{stream="lab"} |= "port_scan"', label: "lab · port scan", note: "Filtered" },
  { value: '{stream="lab"} |= "privilege_escalation"', label: "lab · privesc", note: "Filtered" },
];

type SearchParams = Promise<{ q?: string; w?: string; lines?: string }>;

export default async function LogsPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;

  const selected = SELECTORS.find((s) => s.value === params.q) ?? SELECTORS[0]!;
  const windowSeconds = WINDOWS.find((w) => w.seconds === Number(params.w))?.seconds ?? 900;
  const limit = Math.min(500, Math.max(25, Number(params.lines) || 150));

  let result: Awaited<ReturnType<typeof queryRange>> | null = null;
  let error: { message: string; detail: string } | null = null;

  try {
    result = await queryRange(selected.value, windowSeconds, limit);
  } catch (e) {
    if (e instanceof LokiError) error = { message: e.message, detail: e.detail };
    else error = { message: "Loki query failed", detail: String(e) };
  }

  const labels = await labelNames().catch(() => null);

  // Group the raw JSON lines by their event_type so the stream reads as a
  // timeline of an attack rather than a wall of identical text. Anything that
  // does not parse is kept, not dropped: a log pipeline that silently discards
  // unparseable lines is hiding exactly the lines worth looking at.
  const parsed = (result?.lines ?? []).map((line) => {
    const pretty = tryPrettyJson(line.line);
    let eventType = "raw";
    let severity = "info";
    if (pretty.isJson) {
      try {
        const record = JSON.parse(line.line) as Record<string, unknown>;
        if (typeof record.event_type === "string") eventType = record.event_type;
        if (typeof record.severity === "string") severity = record.severity;
      } catch {
        /* keep raw */
      }
    }
    return { ...line, eventType, severity };
  });

  const byType = new Map<string, number>();
  for (const entry of parsed) {
    byType.set(entry.eventType, (byType.get(entry.eventType) ?? 0) + 1);
  }

  const severityTone = (severity: string) => {
    if (severity === "critical" || severity === "error") return "text-crit";
    if (severity === "warning" || severity === "warn") return "text-warn";
    return "text-muted";
  };

  return (
    <>
      <PageHeader
        code="03"
        title="Journaux"
        subtitle="Flux lu dans Loki via Alloy. La sélection est volontairement limitée à une liste connue plutôt qu'à une champ LogQL libre : cette page ne doit pas pouvoir devenir un injecteur de requêtes si elle est un jour exposée."
      />

      {/* --- Selector -------------------------------------------------- */}
      <Panel title="Sélecteur" code="3.1" lit index={0} className="mb-5">
        <form className="flex flex-wrap items-center gap-2 px-4 py-3.5">
          {SELECTORS.map((selector) => {
            const active = selector.value === selected.value;
            return (
              <Linkish
                key={selector.value}
                href={`/logs?q=${encodeURIComponent(selector.value)}&w=${windowSeconds}&lines=${limit}`}
                active={active}
                label={selector.label}
              />
            );
          })}

          <div className="ml-auto flex items-center gap-4">
            <div className="flex items-center gap-2">
              <span className="label">Window</span>
              {WINDOWS.map((w) => (
                <Linkish
                  key={w.seconds}
                  href={`/logs?q=${encodeURIComponent(selected.value)}&w=${w.seconds}&lines=${limit}`}
                  active={w.seconds === windowSeconds}
                  label={w.label}
                  compact
                />
              ))}
            </div>
          </div>
        </form>
        <p className="border-t border-line px-4 py-2.5 text-[0.8125rem] text-dim">
          {selected.note} · limit {limit} lines
        </p>
      </Panel>

      {/* --- Counts ---------------------------------------------------- */}
      <Panel index={1} className="mb-5">
        <div className="grid grid-cols-2 md:grid-cols-4">
          <Stat
            index={2}
            label="Lines returned"
            value={result ? String(result.lines.length) : "—"}
            tone={result ? "ok" : "unknown"}
            note={result ? `limit ${limit}` : "query failed"}
          />
          <Stat
            index={3}
            label="Processed by Loki"
            value={result ? result.totalLinesProcessed.toLocaleString("fr-FR") : "—"}
            tone="idle"
            note="before the limit is applied"
          />
          <Stat
            index={4}
            label="Event types"
            value={result ? String(byType.size) : "—"}
            tone="idle"
            note={byType.size > 0 ? [...byType.keys()].slice(0, 3).join(", ") : undefined}
          />
          <Stat
            index={5}
            label="Labels known"
            value={labels ? String(labels.length) : "—"}
            tone={labels && labels.length > 0 ? "ok" : "unknown"}
            note={labels && labels.length === 0 ? "nothing ever ingested" : undefined}
          />
        </div>
      </Panel>

      {/* --- Stream ---------------------------------------------------- */}
      <Panel
        title="Flux"
        code="3.2"
        index={6}
        right={<span className="label">{selected.label}</span>}
      >
        {error ? (
          <div className="p-4">
            <UpstreamNotice source="Loki" message={error.message} detail={error.detail} />
          </div>
        ) : parsed.length === 0 ? (
          <div className="px-4 py-12 text-center">
            <p className="label">no lines in this window</p>
            <p className="readout mx-auto mt-3 max-w-md text-[0.8125rem] leading-relaxed text-dim">
              Alloy tails <span className="text-accent">/var/log/ai-shield-lab/events.log</span>{" "}
              into the <span className="text-accent">lab</span> stream. Run{" "}
              <span className="text-accent">make lab</span> to generate events.
            </p>
          </div>
        ) : (
          <div className="scanlines max-h-[40rem] overflow-auto">
            {parsed.map((entry, index) => (
              <div
                key={`${entry.time}-${index}`}
                className="flex gap-3 border-b border-line/60 px-4 py-2 transition-colors hover:bg-raise/40"
              >
                <span className="readout shrink-0 text-[0.8125rem] text-dim">
                  {formatLokiTime(entry.time)}
                </span>
                <span
                  className={`readout w-40 shrink-0 truncate text-[0.8125rem] ${severityTone(entry.severity)}`}
                >
                  {entry.eventType}
                </span>
                <span className="readout min-w-0 flex-1 text-[0.8125rem] break-all text-fg">
                  {truncate(entry.line, 400)}
                </span>
              </div>
            ))}
          </div>
        )}
      </Panel>
    </>
  );
}

/** A styled link used as a filter button. Kept local so it stays a plain anchor. */
function Linkish({
  href,
  active,
  label,
  compact = false,
}: {
  href: string;
  active: boolean;
  label: string;
  compact?: boolean;
}) {
  return (
    <a
      href={href}
      aria-current={active ? "true" : undefined}
      className={`readout border px-2.5 py-1.5 text-[0.8125rem] whitespace-nowrap transition-colors ${
        active
          ? "border-accent-dim bg-panel-2 text-accent"
          : "border-line text-muted hover:border-line-lit hover:text-fg"
      } ${compact ? "px-2" : ""}`}
    >
      {label}
    </a>
  );
}
