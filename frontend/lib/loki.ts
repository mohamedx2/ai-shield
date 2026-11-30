/**
 * Server-side Loki client. Same constraints as lib/prometheus.ts: server only,
 * hard timeout, typed failure, and a missing series reported as missing.
 */

const LOKI_URL = (process.env.LOKI_URL ?? "http://loki:3100").replace(/\/+$/, "");

const TIMEOUT_MS = 8000;

export class LokiError extends Error {
  constructor(
    message: string,
    readonly detail: string,
  ) {
    super(message);
    this.name = "LokiError";
  }
}

export type LogLine = {
  /** Nanosecond timestamp, as Loki returns it. */
  time: string;
  line: string;
  labels: Record<string, string>;
};

/**
 * Query a log stream over the last `windowSeconds`.
 *
 * `limit` is passed straight through to Loki rather than trimmed here: a limit
 * smaller than the requested window silently reads as "that is all the traffic
 * there was", and the tail truncation is far easier to see in Loki's own
 * `stats.summary.totalLinesProcessed` than in a UI that quietly dropped rows.
 */
export async function queryRange(
  selector: string,
  windowSeconds = 900,
  limit = 200,
  direction: "forward" | "backward" = "backward",
): Promise<{ lines: LogLine[]; totalLinesProcessed: number }> {
  const endMs = Date.now();
  const startMs = endMs - windowSeconds * 1000;

  const url = new URL(`${LOKI_URL}/loki/api/v1/query_range`);
  url.searchParams.set("query", selector);
  url.searchParams.set("start", String(startMs));
  url.searchParams.set("end", String(endMs));
  url.searchParams.set("limit", String(limit));
  url.searchParams.set("direction", direction);

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);

  try {
    const response = await fetch(url, { signal: controller.signal, cache: "no-store" });
    if (!response.ok) {
      throw new LokiError(`Loki returned ${response.status}`, url.search);
    }

    const body = (await response.json()) as {
      status: string;
      data?: {
        result?: { stream: Record<string, string>; values: [string, string][] }[];
      };
      stats?: { summary?: { totalLinesProcessed?: number } };
    };

    if (body.status !== "success") {
      throw new LokiError("Loki reported an error", "see response body");
    }

    const streams = body.data?.result ?? [];
    const lines: LogLine[] = streams.flatMap((stream) =>
      (stream.values ?? []).map(([time, line]) => ({ time, line, labels: stream.stream })),
    );

    lines.sort((a, b) => Number(b.time) - Number(a.time));

    return { lines, totalLinesProcessed: body.stats?.summary?.totalLinesProcessed ?? lines.length };
  } catch (error) {
    if (error instanceof LokiError) throw error;
    if (error instanceof Error && error.name === "AbortError") {
      throw new LokiError("Loki did not respond in time", `${TIMEOUT_MS}ms`);
    }
    throw new LokiError("Cannot reach Loki", String(error));
  } finally {
    clearTimeout(timer);
  }
}

/** Label names currently present in Loki. An empty set means nothing was ever ingested. */
export async function labelNames(): Promise<string[]> {
  const url = new URL(`${LOKI_URL}/loki/api/v1/labels`);

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);

  try {
    const response = await fetch(url, { signal: controller.signal, cache: "no-store" });
    if (!response.ok) throw new LokiError(`Loki returned ${response.status}`, "/loki/api/v1/labels");

    const body = (await response.json()) as { status: string; data?: string[] };
    if (body.status !== "success") throw new LokiError("Loki reported an error", "labels");
    return body.data ?? [];
  } finally {
    clearTimeout(timer);
  }
}

/** The lab stream, which is the only one guaranteed to exist on any host. */
export const LAB_SELECTOR = '{stream="lab"}';
