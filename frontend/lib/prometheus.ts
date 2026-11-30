/**
 * Server-side Prometheus client.
 *
 * This module must never be imported from a Client Component. The whole point
 * of the dashboard's security posture is that the browser holds no token and
 * no direct route to the metrics store: every privileged read goes through the
 * Next.js server, which is the only process on the network that can reach
 * Prometheus at all.
 *
 * Every call has a hard timeout and returns a typed failure instead of
 * throwing. A page whose data source is down has to say so on the page -- an
 * unhandled rejection here would blank the whole screen and hide the outage
 * behind what looks like an empty dashboard.
 */

const PROMETHEUS_URL = (process.env.PROMETHEUS_URL ?? "http://prometheus:9090").replace(/\/+$/, "");

const TIMEOUT_MS = 8000;

export class UpstreamError extends Error {
  constructor(
    message: string,
    readonly detail: string,
  ) {
    super(message);
    this.name = "UpstreamError";
  }
}

async function getJson<T>(path: string, params: Record<string, string | number> = {}): Promise<T> {
  const url = new URL(`${PROMETHEUS_URL}${path}`);
  for (const [key, value] of Object.entries(params)) {
    url.searchParams.set(key, String(value));
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);

  try {
    const response = await fetch(url, { signal: controller.signal, cache: "no-store" });

    if (!response.ok) {
      // The body carries the actual reason -- "exceeded maximum resolution",
      // a parse error, an unknown metric. Reporting only the status code made
      // a data-layer bug look like a server outage, which is how this went
      // misdiagnosed for a while.
      const body = await response.text().catch(() => "");
      throw new UpstreamError(`Prometheus returned ${response.status}`, body.slice(0, 300) || path);
    }

    const body = (await response.json()) as { status: string; data: T; error?: string };

    // Prometheus answers HTTP 200 with status:"error" for several failure modes,
    // so checking response.ok alone would silently pass bad payloads through.
    if (body.status !== "success") {
      throw new UpstreamError("Prometheus reported an error", body.error ?? "no detail");
    }

    return body.data;
  } catch (error) {
    if (error instanceof UpstreamError) throw error;
    if (error instanceof Error && error.name === "AbortError") {
      throw new UpstreamError("Prometheus did not respond in time", `${TIMEOUT_MS}ms`);
    }
    throw new UpstreamError("Cannot reach Prometheus", String(error));
  } finally {
    clearTimeout(timer);
  }
}

// --- Types -----------------------------------------------------------------

export type VectorSample = {
  metric: Record<string, string>;
  value: [number, string];
};

export type MatrixSeries = {
  metric: Record<string, string>;
  values: [number, string][];
};

export type ScrapeTarget = {
  discoveredLabels: Record<string, string>;
  labels: Record<string, string>;
  scrapePool: string;
  scrapeUrl: string;
  health: "up" | "down" | "unknown";
  lastError: string;
  lastScrape: string;
};

export type RuleNode = {
  type: "alerting" | "recording";
  name: string;
  query: string;
  duration: number;
  labels: Record<string, string>;
  annotations: Record<string, string>;
  state: "firing" | "pending" | "inactive" | "unknown";
  lastError: string;
  health: "ok" | "err" | "unknown";
  evaluationTime: number;
  labels_?: unknown;
};

export type RuleGroup = {
  name: string;
  file: string;
  interval: number;
  rules: RuleNode[];
};

// --- Queries ---------------------------------------------------------------

/**
 * The envelope both query endpoints wrap their payload in.
 *
 * This unwrapping is the whole reason these two functions exist rather than a
 * bare `getJson`. `/api/v1/query` and `/api/v1/query_range` answer
 * `{resultType, result:[...]}`, not a bare array, and `/api/v1/rules` answers
 * `{groups:[...]}`. Reading `data[0]` off any of those yields `undefined`
 * silently: every panel then renders a dash and every page still returns 200.
 */
type QueryEnvelope<T> = { resultType: string; result: T[] };

export async function instantQuery(expr: string): Promise<VectorSample[]> {
  const data = await getJson<QueryEnvelope<VectorSample>>("/api/v1/query", { query: expr });
  return data?.result ?? [];
}

/** `1234567890123` -> `2026-09-29T14:25:00Z`. */
function toRfc3339(epochMs: number): string {
  return new Date(epochMs).toISOString().replace(/\.\d{3}Z$/, "Z");
}

export async function rangeQuery(
  expr: string,
  startMs: number,
  endMs: number,
  stepSeconds = 60,
): Promise<MatrixSeries[]> {
  // Every parameter that carries a unit is sent with one. `step=60` over a one
  // hour window was rejected by this Prometheus with "exceeded maximum
  // resolution of 11,000 points" -- a complaint that only makes sense if the
  // value was read as 60 *milliseconds*, which made the window 60,000 points
  // wide. Bounds as epoch milliseconds hit the same ambiguity, so they go out
  // as RFC3339. Both spellings are accepted by the API; only these were observed
  // to mean what they say.
  const data = await getJson<QueryEnvelope<MatrixSeries>>("/api/v1/query_range", {
    query: expr,
    start: toRfc3339(startMs),
    end: toRfc3339(endMs),
    step: `${stepSeconds}s`,
  });
  return data?.result ?? [];
}

/**
 * Range query for a trailing window, with the clock read here rather than in a
 * component.
 *
 * Two reasons this is not just an argument the caller passes in. First, React's
 * purity rule forbids reading the clock during render, and it is right to: a
 * component that re-renders must produce the same markup. Second, every panel
 * on a page then shares one `now`, so a value in the header and the window the
 * chart covers cannot disagree by the time the fetch landed.
 */
export async function recentRange(
  expr: string,
  windowSeconds: number,
  stepSeconds = 60,
): Promise<MatrixSeries[]> {
  const endMs = Date.now();
  return rangeQuery(expr, endMs - windowSeconds * 1000, endMs, stepSeconds);
}

export async function scrapeTargets(): Promise<ScrapeTarget[]> {
  const data = await getJson<{ activeTargets: ScrapeTarget[] }>("/api/v1/targets");
  return data?.activeTargets ?? [];
}

export async function ruleGroups(): Promise<RuleGroup[]> {
  const data = await getJson<{ groups: RuleGroup[] }>("/api/v1/rules");
  return data?.groups ?? [];
}

/**
 * All metric names currently known to the TSDB.
 *
 * Used to build the metric inventory on the /metriques page. Querying the
 * label index rather than a hardcoded list means the page reflects what the
 * running process actually exports: if a metric is renamed or dropped, the
 * page changes instead of continuing to advertise a series that no longer
 * exists.
 */
export async function metricNames(): Promise<string[]> {
  const data = await getJson<string[]>("/api/v1/label/__name__/values");
  return data ?? [];
}

/** Current value of a single series, ignoring labels. */
export async function metricValue(name: string): Promise<number | null> {
  return scalar(name);
}

/**
 * Extract a single scalar from an instant query.
 *
 * Returns null rather than 0 when the series is absent. The distinction is not
 * cosmetic: `ai_detection_total` being absent means the detector has never run,
 * which is a different fact from "the detector ran and found nothing". A helper
 * that returned 0 for both would make the dashboard lie during exactly the
 * situation an operator is reading it for.
 */
export async function scalar(expr: string): Promise<number | null> {
  try {
    const samples = await instantQuery(expr);
    const first = samples[0];
    if (!first) return null;
    const parsed = Number.parseFloat(first.value[1]);
    return Number.isNaN(parsed) ? null : parsed;
  } catch {
    return null;
  }
}

/** Present a value that may legitimately be missing, without dressing it up. */
export function formatScalar(value: number | null, unit = ""): string {
  if (value === null) return "—";
  const rounded = Number.isInteger(value) ? String(value) : value.toFixed(2);
  return `${rounded}${unit}`;
}
