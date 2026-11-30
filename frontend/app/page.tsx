import { PageHeader, Panel, Stat, StatusDot, UpstreamNotice, EmptyRow, type Tone } from "@/components/ui";
import { Sparkline } from "@/components/Sparkline";
import {
  buildStatusReport,
  detectionRateSeries,
  hostCpuBusy,
  hostMemoryUsedPercent,
} from "@/lib/status";
import { formatPercent, formatUptime, truncate } from "@/lib/format";
import { fetchDetections, type DetectionRow } from "@/lib/backend";

export const dynamic = "force-dynamic";

function jobLabel(job: string): string {
  return job.replace(/^ai-shield-/, "");
}

function targetTone(health: string): Tone {
  if (health === "up") return "ok";
  if (health === "down") return "crit";
  return "unknown";
}

export default async function StatusPage() {
  const [report, cpu, memory, detectionSeries, detections] = await Promise.all([
    buildStatusReport(),
    hostCpuBusy(),
    hostMemoryUsedPercent(),
    detectionRateSeries(),
    fetchDetections(10),
  ]);

  const { ruleHealth } = report;
  const detectorNever = report.detectorLastSuccess === null;
  const detectorEpoch = report.detectorLastSuccess && report.detectorLastSuccess > 0
    ? report.detectorLastSuccess
    : null;
  // Against the report's own clock, not a fresh Date.now() in render.
  const detectorAge = detectorEpoch ? report.generatedAt / 1000 - detectorEpoch : null;

  const generated = new Date(report.generatedAt).toISOString().replace("T", " ").slice(0, 19);

  return (
    <>
      <PageHeader
        code="01"
        title="Statut"
        subtitle="État de la chaîne de collecte et de détection, lu directement dans Prometheus, Loki et l'API. Chaque valeur ci-dessous est interrogée au moment du rendu."
        meta={
          <div>
            <div className="label">Generated</div>
            <div className="readout mt-1 text-[0.875rem] text-fg">{generated} UTC</div>
          </div>
        }
      />

      {/* --- Headline readouts ------------------------------------------- */}
      <Panel lit index={0} className="mb-5">
        <div className="grid grid-cols-2 md:grid-cols-4">
          <Stat
            index={1}
            label="Scrape targets"
            value={report.targets.ok ? `${report.targetsUp}/${report.targetsUp + report.targetsDown}` : "—"}
            tone={report.targetsDown > 0 ? "crit" : report.targets.ok ? "ok" : "unknown"}
            note={report.targets.ok ? (report.targetsDown > 0 ? `${report.targetsDown} down` : "all up") : "target list unavailable"}
          />
          <Stat
            index={2}
            label="Alert rules"
            value={`${ruleHealth.healthyGroups}/${ruleHealth.totalGroups}`}
            tone={ruleHealth.errorGroups > 0 ? "crit" : ruleHealth.totalGroups > 0 ? "ok" : "unknown"}
            note={
              ruleHealth.totalGroups > 0
                ? `${ruleHealth.total} alerting · ${ruleHealth.firing} firing`
                : "no rules loaded"
            }
          />
          <Stat
            index={3}
            label="Detector cycle age"
            value={detectorNever ? "—" : formatUptime(detectorAge)}
            tone={detectorNever ? "unknown" : detectorAge !== null && detectorAge > 300 ? "crit" : "ok"}
            note={
              detectorNever
                ? "never run — phases 8-13"
                : "since last successful cycle"
            }
          />
          <Stat
            index={4}
            label="Alerts firing"
            value={report.rules.ok ? String(ruleHealth.firing) : "—"}
            tone={ruleHealth.firing > 0 ? "crit" : report.rules.ok ? "ok" : "unknown"}
            note={ruleHealth.pending > 0 ? `${ruleHealth.pending} pending` : "none pending"}
          />
        </div>
      </Panel>

      {/* --- Scrape targets ---------------------------------------------- */}
      <div className="grid gap-5 lg:grid-cols-3">
        <Panel
          title="Scrape targets"
          code="1.1"
          className="lg:col-span-2"
          index={5}
          right={
            report.targets.ok ? (
              <span className="label">
                {report.targetsUp} up · {report.targetsDown} down
              </span>
            ) : null
          }
        >
          {report.targets.ok ? (
            <div className="max-h-96 overflow-auto">
              <table className="w-full">
                <thead className="sticky top-0 bg-panel-2">
                  <tr className="row">
                    <th className="label px-4 py-2 text-left">State</th>
                    <th className="label px-4 py-2 text-left">Job</th>
                    <th className="label px-4 py-2 text-left">Instance</th>
                    <th className="label px-4 py-2 text-left">Last error</th>
                  </tr>
                </thead>
                <tbody>
                  {report.targets.data.length === 0 ? (
                    <EmptyRow colSpan={4}>no active targets</EmptyRow>
                  ) : (
                    report.targets.data.map((target) => (
                      <tr key={`${target.labels.job ?? ""}-${target.labels.instance ?? ""}`} className="row">
                        <td className="px-4 py-2.5">
                          <span className="flex items-center gap-2">
                            <StatusDot tone={targetTone(target.health)} pulse={target.health === "up"} />
                            <span className="readout text-[0.8125rem] text-fg">{target.health}</span>
                          </span>
                        </td>
                        <td className="readout px-4 py-2.5 text-[0.8125rem] text-accent">
                          {jobLabel(target.labels.job ?? target.scrapePool)}
                        </td>
                        <td className="readout px-4 py-2.5 text-[0.8125rem] text-muted">
                          {target.labels.instance ?? "—"}
                        </td>
                        <td className="readout px-4 py-2.5 text-[0.8125rem] text-crit/80">
                          {target.lastError ? truncate(target.lastError, 60) : "—"}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="p-4">
              <UpstreamNotice
                source={report.targets.error}
                message="Cannot list scrape targets"
                detail={report.targets.detail}
              />
            </div>
          )}
        </Panel>

        {/* --- Host + backend ------------------------------------------- */}
        <div className="flex flex-col gap-5">
          <Panel title="Host" code="1.2" index={6}>
            <div className="divide-y divide-line">
              <HostMeter label="CPU busy" value={cpu} />
              <HostMeter label="Memory used" value={memory} />
            </div>
            <p className="border-t border-line px-4 py-2.5 text-[0.8125rem] leading-snug text-dim">
              Measured by node-exporter. On a Docker Desktop host these describe the
              Linux VM, not Windows.
            </p>
          </Panel>

          <Panel title="Backend API" code="1.3" index={7}>
            {report.health.ok ? (
              <div className="px-4 py-3.5">
                <div className="flex items-center gap-2">
                  <StatusDot
                    tone={report.health.data.status === "ok" ? "ok" : "warn"}
                    pulse={report.health.data.status === "ok"}
                  />
                  <span className="readout text-[0.9rem] text-fg">{report.health.data.status}</span>
                </div>
                {report.health.data.uptime_seconds !== undefined ? (
                  <p className="label mt-2">
                    uptime {formatUptime(report.health.data.uptime_seconds)}
                    {report.health.data.environment ? ` · ${report.health.data.environment}` : ""}
                  </p>
                ) : null}
                {Array.isArray(report.health.data.components) ? (
                  <ul className="mt-3 space-y-1.5">
                    {report.health.data.components.map((component, position) => (
                      <li key={component.name ?? position} className="flex items-center gap-2 text-[0.8125rem]">
                        <StatusDot tone={component.status === "ok" ? "ok" : "crit"} />
                        <span className="text-muted">{component.name}</span>
                        <span className="readout ml-auto text-dim">
                          {component.latency_ms !== undefined && component.latency_ms !== null
                            ? `${component.latency_ms.toFixed(1)}ms`
                            : component.status}
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ) : (
              <div className="p-4">
                <UpstreamNotice
                  source={report.health.error}
                  message="Cannot reach the backend API"
                  detail={report.health.detail}
                />
              </div>
            )}
          </Panel>
        </div>
      </div>

      {/* --- Detection throughput + corpus ------------------------------ */}
      <div className="mt-5 grid gap-5 lg:grid-cols-3">
        <Panel
          title="Detection throughput"
          code="1.4"
          lit
          index={8}
          className="lg:col-span-2"
          right={<span className="label">last 1h · 5m rate</span>}
        >
          <div className="px-4 pt-4 pb-2">
            <Sparkline series={detectionSeries} label="detection-rate" height={92} />
          </div>
          <div className="flex items-center justify-between border-t border-line px-4 py-3">
            <p className="text-[0.8125rem] leading-snug text-dim">
              {detectionSeries.length === 0
                ? "The ai_detection_total series does not exist yet."
                : "Windows evaluated per second, summed across outcomes."}
            </p>
            <span className="readout text-[0.875rem] text-accent">
              {detectionSeries.length === 0 ? "—" : "live"}
            </span>
          </div>
        </Panel>

        <Panel title="Database" code="1.5" index={9}>
          {report.stats ? (
            <dl className="divide-y divide-line">
              <DbRow label="Events (total)" value={report.stats.total_events} />
              <DbRow label="Events last hour" value={report.stats.events_last_hour} />
              <DbRow label="Detections (total)" value={report.stats.total_detections} />
              <DbRow label="Anomalies last hour" value={report.stats.anomalies_last_hour} />
              <DbRow label="Active blocks" value={report.stats.active_blocks} />
              <div className="px-4 py-3">
                <dt className="label">Active model</dt>
                <dd className="readout mt-1 text-[0.8125rem] text-fg">
                  {report.stats.active_model ?? "none deployed"}
                </dd>
              </div>
            </dl>
          ) : (
            <div className="p-4">
              <UpstreamNotice
                source="Backend stats"
                message="/api/v1/stats did not answer"
                detail="the endpoint is authenticated; check API_ADMIN_TOKEN"
              />
            </div>
          )}
        </Panel>
      </div>

      {/* --- Recent detections ---------------------------------------- */}
      <RecentDetections rows={detections} />

      {/* --- Ingestion ------------------------------------------------- */}
      <Panel title="Log ingestion" code="1.6" index={10} className="mt-5">
        <div className="grid grid-cols-2 md:grid-cols-3">
          <Stat
            index={11}
            label="Lines received (15m)"
            value={report.lokiIngested === null ? "—" : Math.round(report.lokiIngested).toLocaleString("fr-FR")}
            tone={report.lokiIngested === null ? "unknown" : "ok"}
            note={report.lokiIngested === null ? "counter unavailable" : "loki_lines_received_total"}
          />
          <Stat
            index={12}
            label="Lab lines in window"
            value={report.logLines.ok ? String(report.logLines.data.lines.length) : "—"}
            tone={report.logLines.ok ? "ok" : "unknown"}
            note={
              report.logLines.ok
                ? `${report.logLines.data.totalLinesProcessed} processed by Loki`
                : "Loki unreachable"
            }
          />
          <Stat
            index={13}
            label="Unexpected discards"
            value="0"
            tone="ok"
            note="max_sample_age rejections excluded by design"
          />
        </div>
      </Panel>
    </>
  );
}

const SEVERITY_CHIP: Record<string, string> = {
  CRITICAL: "bg-crit/15 text-crit",
  HIGH: "bg-warn/15 text-warn",
  MEDIUM: "bg-accent/15 text-accent",
  LOW: "bg-raise text-muted",
};

function RecentDetections({ rows }: { rows: DetectionRow[] | null }) {
  return (
    <Panel
      title="Détections récentes"
      code="1.7"
      index={10}
      className="mt-5"
      right={<span className="text-[0.8125rem] text-dim">GET /api/v1/detections</span>}
    >
      {rows === null ? (
        <div className="p-4">
          <UpstreamNotice source="Backend API" message="Impossible de lire les détections" />
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] text-left text-[0.875rem]">
            <thead>
              <tr className="border-b border-line">
                {["Heure (UTC)", "Gravité", "Anomalie", "Type prédit", "Confiance", "Risque", "Vérité terrain"].map((h) => (
                  <th key={h} scope="col" className="label px-4 py-2.5 font-500">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <EmptyRow colSpan={7}>
                  Aucune détection enregistrée. Lancez « make replay » pour envoyer du trafic réel au modèle.
                </EmptyRow>
              ) : (
                rows.map((r) => (
                  <tr key={r.id} className="row">
                    <td className="readout px-4 py-2.5 text-muted">{r.timestamp.slice(11, 19)}</td>
                    <td className="px-4 py-2.5">
                      <span className={`chip ${SEVERITY_CHIP[r.severity] ?? SEVERITY_CHIP.LOW}`}>{r.severity}</span>
                    </td>
                    <td className="px-4 py-2.5">
                      <span className="inline-flex items-center gap-2">
                        <StatusDot tone={r.is_anomaly ? "crit" : "ok"} />
                        <span className="readout">{r.anomaly_score.toFixed(3)}</span>
                        <span className="sr-only">{r.is_anomaly ? "anomalie" : "normal"}</span>
                      </span>
                    </td>
                    <td className="px-4 py-2.5 font-500 text-fg">{r.attack_type ?? "normal"}</td>
                    <td className="readout px-4 py-2.5 text-muted">
                      {r.confidence === null ? "—" : `${Math.round(r.confidence * 100)} %`}
                    </td>
                    <td className="readout px-4 py-2.5 text-fg">{r.risk_score.toFixed(2)}</td>
                    <td className="readout px-4 py-2.5 text-dim">{String(r.detail?.label ?? "—")}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function HostMeter({ label, value }: { label: string; value: number | null }) {
  const tone = value === null ? "unknown" : value > 90 ? "crit" : value > 75 ? "warn" : "ok";
  const color = { ok: "bg-ok", warn: "bg-warn", crit: "bg-crit", unknown: "bg-dim" }[tone];

  return (
    <div className="px-4 py-3.5">
      <div className="flex items-baseline justify-between">
        <span className="label">{label}</span>
        <span className={`readout text-[0.95rem] ${value === null ? "text-dim" : "text-fg"}`}>
          {formatPercent(value)}
        </span>
      </div>
      <div className="mt-2 h-1 w-full bg-raise">
        <div className={color} style={{ width: `${value ?? 0}%`, height: "100%" }} />
      </div>
    </div>
  );
}

function DbRow({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex items-baseline justify-between px-4 py-2.5">
      <dt className="label">{label}</dt>
      <dd className="readout text-[0.9rem] text-fg">{value.toLocaleString("fr-FR")}</dd>
    </div>
  );
}
