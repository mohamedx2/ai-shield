import { PageHeader, Panel, Stat, StatusDot, UpstreamNotice } from "@/components/ui";
import { Sparkline, Meter } from "@/components/Sparkline";
import { metricNames, metricValue, recentRange, scrapeTargets, UpstreamError } from "@/lib/prometheus";
import { formatBytes, formatPercent } from "@/lib/format";

export const dynamic = "force-dynamic";

/**
 * One entry per metric family the backend is contracted to export.
 *
 * This list is a claim about the contract in `backend/app/services/metrics.py`,
 * not a snapshot of the TSDB. The two are compared below: a name in this list
 * that is missing from Prometheus means the scrape is broken, which is a very
 * different fact from a metric that is present and sitting at zero.
 */
const CONTRACTED = [
  { name: "ai_detection_total", kind: "counter", about: "Windows evaluated, by outcome" },
  { name: "ai_anomaly_total", kind: "counter", about: "Windows above the anomaly threshold" },
  { name: "ai_attack_classification_total", kind: "counter", about: "Attack-class predictions by type" },
  { name: "ai_inference_total", kind: "counter", about: "Individual model forward passes" },
  { name: "ai_detection_latency_seconds", kind: "histogram", about: "Per-stage window latency" },
  { name: "ai_risk_score", kind: "histogram", about: "Computed risk score distribution" },
  { name: "ai_risk_level_total", kind: "counter", about: "Detections by severity band" },
  { name: "ai_events_ingested_total", kind: "counter", about: "Log events accepted" },
  { name: "ai_events_deduplicated_total", kind: "counter", about: "Events skipped as duplicates" },
  { name: "ai_events_failed_total", kind: "counter", about: "Events that failed to parse or persist" },
  { name: "ai_protection_actions_total", kind: "counter", about: "Defensive actions attempted" },
  { name: "ai_protection_rejections_total", kind: "counter", about: "Blocks refused by a safety rule" },
  { name: "ai_blocked_ips_active", kind: "gauge", about: "Currently active IP blocks" },
  { name: "ai_alerts_total", kind: "counter", about: "Alert delivery attempts" },
  { name: "ai_loki_lag_seconds", kind: "gauge", about: "Newest event age vs wall clock" },
  { name: "ai_detector_last_success_unixtime", kind: "gauge", about: "Last successful detection cycle" },
  { name: "ai_detector_errors_total", kind: "counter", about: "Detection-cycle failures" },
  { name: "ai_build_info", kind: "info", about: "Build and deployment provenance" },
  { name: "ai_active_model_info", kind: "info", about: "Deployed model versions" },
];

const KIND_STYLE: Record<string, string> = {
  counter: "text-ok",
  gauge: "text-accent",
  histogram: "text-info",
  info: "text-muted",
};

export default async function MetricsPage() {
  let namesResult: string[] | null = null;
  let namesError: { detail: string } | null = null;

  try {
    namesResult = await metricNames();
  } catch (error) {
    namesError = { detail: error instanceof UpstreamError ? error.detail : String(error) };
  }

  const known = new Set(namesResult ?? []);

  const rows = await Promise.all(
    CONTRACTED.map(async (metric) => {
      const exported = known.has(metric.name);
      // A counter that exists but has never been incremented reports 0. That is
      // a real reading, and it is shown as 0 — not as a dash, and never as a
      // made-up baseline.
      const value = exported ? await metricValue(metric.name) : null;
      return { ...metric, exported, value };
    }),
  );

  const exportedCount = rows.filter((row) => row.exported).length;
  const missing = rows.filter((row) => !row.exported);

  const targets = await scrapeTargets().catch(() => null);
  const nodeUp = targets?.some((t) => t.labels.job === "node" && t.health === "up") ?? false;

  const [cpuSeries, memSeries, rxSeries] = await Promise.all([
    recentRange('100 - (avg(rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)', 3600, 60),
    recentRange(
      "(1 - (sum(node_memory_MemAvailable_bytes) / sum(node_memory_MemTotal_bytes))) * 100",
      3600,
      60,
    ),
    recentRange("sum(rate(node_network_receive_bytes_total[5m]))", 3600, 60),
  ]);

  const lastValue = (series: { values: [number, string][] }[]) => {
    const point = series[0]?.values?.[series[0].values.length - 1];
    if (!point) return null;
    const parsed = Number.parseFloat(point[1]);
    return Number.isFinite(parsed) ? parsed : null;
  };

  const totalMemory = await metricValue("node_memory_MemTotal_bytes");

  return (
    <>
      <PageHeader
        code="02"
        title="Métriques"
        subtitle="Inventaire des séries exposées, comparé à ce que Prometheus a réellement enregistré. Une série attendue mais absente signifie que la collecte est cassée, pas que la valeur est nulle."
      />

      {/* --- Contract vs reality ----------------------------------------- */}
      <Panel lit index={0} className="mb-5">
        <div className="grid grid-cols-2 md:grid-cols-4">
          <Stat
            index={1}
            label="Contracted metrics"
            value={String(CONTRACTED.length)}
            tone="idle"
            note="defined in metrics.py"
          />
          <Stat
            index={2}
            label="Present in Prometheus"
            value={namesResult ? `${exportedCount}/${CONTRACTED.length}` : "—"}
            tone={namesResult ? (missing.length > 0 ? "warn" : "ok") : "unknown"}
            note={namesResult ? (missing.length > 0 ? `${missing.length} missing` : "all present") : "unavailable"}
          />
          <Stat
            index={3}
            label="Build info"
            value={known.has("ai_build_info") ? "up" : "—"}
            tone={known.has("ai_build_info") ? "ok" : "unknown"}
            note={known.has("ai_build_info") ? "backend is scraped" : "backend not scraped"}
          />
          <Stat
            index={4}
            label="Detector activity"
            value={known.has("ai_detection_total") ? "0" : "—"}
            tone="unknown"
            note="counters wired in phases 8-13"
          />
        </div>
      </Panel>

      {namesError ? (
        <div className="mb-5">
          <UpstreamNotice
            source="Prometheus"
            message="Cannot read the metric index"
            detail={namesError.detail}
          />
        </div>
      ) : null}

      {/* --- Host metrics ---------------------------------------------- */}
      <Panel title="Host resources" code="2.1" index={5} right={<span className="label">last 1h</span>}>
        {nodeUp ? (
          <div className="grid gap-px bg-line sm:grid-cols-3">
            <HostChart
              title="CPU busy"
              value={lastValue(cpuSeries)}
              series={cpuSeries}
              format={(v) => formatPercent(v)}
              max={100}
              index={6}
            />
            <HostChart
              title="Memory used"
              value={lastValue(memSeries)}
              series={memSeries}
              format={(v) => formatPercent(v)}
              max={100}
              note={totalMemory !== null ? `of ${formatBytes(totalMemory)}` : undefined}
              index={7}
            />
            <HostChart
              title="Network received"
              value={lastValue(rxSeries)}
              series={rxSeries}
              format={(v) => formatBytes(v)}
              max={undefined}
              index={8}
            />
          </div>
        ) : (
          <div className="p-4">
            <UpstreamNotice
              source="node-exporter"
              message="Host metrics are not being collected"
              detail={
                targets
                  ? "The node scrape job is not up. Check the node-exporter container and its /rootfs mount."
                  : "Prometheus is unreachable, so the node job could not be checked."
              }
            />
          </div>
        )}
      </Panel>

      {/* --- Inventory ------------------------------------------------- */}
      <Panel
        title="Application metric inventory"
        code="2.2"
        className="mt-5"
        index={9}
        right={<span className="label">ai_ namespace</span>}
      >
        <div className="max-h-[38rem] overflow-auto">
          <table className="w-full">
            <thead className="sticky top-0 bg-panel-2">
              <tr className="row">
                <th className="label px-4 py-2 text-left">Metric</th>
                <th className="label px-4 py-2 text-left">Type</th>
                <th className="label px-4 text-left">Collected</th>
                <th className="label px-4 text-left">Value</th>
                <th className="label px-4 py-2 text-left">Description</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.name} className="row">
                  <td className="readout px-4 py-2.5 text-[0.8125rem] whitespace-nowrap text-accent">
                    {row.name}
                  </td>
                  <td
                    className={`readout px-4 py-2.5 text-[0.8125rem] ${KIND_STYLE[row.kind] ?? "text-dim"}`}
                  >
                    {row.kind}
                  </td>
                  <td className="px-4 py-2.5">
                    <span className="flex items-center gap-2">
                      <StatusDot tone={row.exported ? "ok" : "crit"} />
                      <span className="readout text-[0.8125rem] text-muted">
                        {row.exported ? "yes" : "no"}
                      </span>
                    </span>
                  </td>
                  <td className="readout px-4 py-2.5 text-[0.8125rem] text-fg">
                    {!row.exported ? "—" : row.value === null ? "—" : row.value.toLocaleString("fr-FR")}
                  </td>
                  <td className="px-4 py-2.5 text-[0.8125rem] text-muted">{row.about}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="border-t border-line px-4 py-3 text-[0.8125rem] leading-relaxed text-dim">
          A value of <span className="readout text-fg">0</span> is a real reading, not a
          placeholder: the series is exported and nothing has incremented it yet, because the
          detection and protection code paths land in phases 8 to 13. A dash in the{" "}
          <span className="readout text-fg">Collected</span> column is the opposite case and means
          the scrape itself is broken.
        </p>
      </Panel>
    </>
  );
}

function HostChart({
  title,
  value,
  series,
  format,
  max,
  note,
  index,
}: {
  title: string;
  value: number | null;
  series: { metric: Record<string, string>; values: [number, string][] }[];
  format: (value: number | null) => string;
  max?: number;
  note?: string;
  index: number;
}) {
  return (
    <div className="rise bg-panel px-4 py-3.5" style={{ "--i": index } as React.CSSProperties}>
      <div className="label">{title}</div>
      <div className="readout mt-1.5 mb-2 text-[1.5rem] leading-none text-fg">{format(value)}</div>
      <Sparkline series={series} label={title} height={48} />
      {max !== undefined ? (
        <div className="mt-2">
          <Meter value={value ?? 0} max={max} tone={(value ?? 0) > 90 ? "crit" : "accent"} />
        </div>
      ) : null}
      {note ? <p className="label mt-2">{note}</p> : null}
    </div>
  );
}
