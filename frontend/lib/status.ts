/**
 * Aggregates everything the status page needs, in one place.
 *
 * Every source is fetched independently and reported separately. A single
 * unreachable component must not blank the page: an operator needs to see that
 * Loki is down *and* that Prometheus is fine, not a single error.
 */

import { fetchHealth, fetchStats, type HealthResponse, type StatsResponse } from "@/lib/backend";
import { queryRange, LAB_SELECTOR, LokiError, type LogLine } from "@/lib/loki";
import {
  recentRange,
  ruleGroups,
  scalar,
  scrapeTargets,
  UpstreamError,
  type RuleGroup,
  type ScrapeTarget,
} from "@/lib/prometheus";

export type Source<T> = { ok: true; data: T } | { ok: false; error: string; detail: string };

function unwrap<T>(result: Promise<T>, label: string): Promise<Source<T>> {
  return result.then(
    (data) => ({ ok: true, data }) as Source<T>,
    (error: unknown) => {
      if (error instanceof UpstreamError || error instanceof LokiError) {
        return { ok: false, error: label, detail: error.detail } as Source<T>;
      }
      if (error instanceof Error) {
        return { ok: false, error: label, detail: error.message } as Source<T>;
      }
      return { ok: false, error: label, detail: String(error) } as Source<T>;
    },
  );
}

export type RuleHealth = {
  totalGroups: number;
  healthyGroups: number;
  errorGroups: number;
  firing: number;
  pending: number;
  total: number;
};

export type StatusReport = {
  targets: Source<ScrapeTarget[]>;
  rules: Source<RuleGroup[]>;
  health: Source<HealthResponse>;
  stats: StatsResponse | null;
  /** Lines Loki received, summed over 15m. Null when Prometheus is unreachable. */
  lokiIngested: number | null;
  ruleHealth: RuleHealth;
  targetsUp: number;
  targetsDown: number;
  detectorLastSuccess: number | null;
  logLines: Source<{ lines: LogLine[]; totalLinesProcessed: number }>;
  generatedAt: number;
};

export async function buildStatusReport(): Promise<StatusReport> {
  // One clock read for the whole report. The header timestamp and the detector
  // age below are then computed against the same instant, so a slow fetch
  // cannot make the page disagree with itself.
  const now = Date.now();

  const [targets, rules, health, logLines] = await Promise.all([
    unwrap(scrapeTargets(), "Prometheus targets"),
    unwrap(ruleGroups(), "Prometheus rules"),
    unwrap(fetchHealth(), "Backend"),
    unwrap(queryRange(LAB_SELECTOR, 900, 500), "Loki"),
  ]);

  const targetList = targets.ok ? targets.data : [];
  const ruleList = rules.ok ? rules.data : [];

  const allRules = ruleList.flatMap((group) => group.rules);
  const alerting = allRules.filter((rule) => rule.type === "alerting");

  const ruleHealth: RuleHealth = {
    totalGroups: ruleList.length,
    healthyGroups: ruleList.filter((group) =>
      group.rules.every((rule) => rule.health === "ok"),
    ).length,
    errorGroups: ruleList.filter((group) => group.rules.some((rule) => rule.health === "err")).length,
    firing: allRules.filter((rule) => rule.state === "firing").length,
    pending: allRules.filter((rule) => rule.state === "pending").length,
    total: alerting.length,
  };

  return {
    targets,
    rules,
    health,
    // `scalar` returns null both when Prometheus is down and when the series
    // does not exist. The page tells those apart using `targets.ok` rather than
    // by guessing at a zero.
    detectorLastSuccess: targets.ok ? await scalar("max(ai_detector_last_success_unixtime)") : null,
    stats: await fetchStats(),
    lokiIngested: targets.ok
      ? await scalar("sum(increase(loki_lines_received_total[15m]))")
      : null,
    logLines,
    ruleHealth,
    targetsUp: targetList.filter((t) => t.health === "up").length,
    targetsDown: targetList.filter((t) => t.health === "down").length,
    generatedAt: now,
  };
}

/** CPU busy percentage across all cores, or null when node-exporter is absent. */
export async function hostCpuBusy(): Promise<number | null> {
  const value = await scalar(
    '100 - (avg(rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)',
  );
  return value === null ? null : Math.max(0, Math.min(100, value));
}

export async function hostMemoryUsedPercent(): Promise<number | null> {
  const value = await scalar(
    "(1 - (sum(node_memory_MemAvailable_bytes) / sum(node_memory_MemTotal_bytes))) * 100",
  );
  return value === null ? null : Math.max(0, Math.min(100, value));
}

/** Host network receive rate in bytes/sec. */
export async function hostNetworkRx(): Promise<number | null> {
  return scalar("sum(rate(node_network_receive_bytes_total[5m]))");
}

/** Events ingested per second across all sources. Zero-rate is still a real value. */
export async function detectionRate(): Promise<number | null> {
  return scalar("sum(rate(ai_events_ingested_total[5m]))");
}

/** Series used by the metrics page sparkline. */
export async function detectionRateSeries(points = 60, windowSeconds = 3600) {
  return recentRange("sum(rate(ai_detection_total[5m]))", windowSeconds, points);
}
