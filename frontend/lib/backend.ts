/**
 * Server-side client for the AI-Shield backend.
 *
 * `API_ADMIN_TOKEN` is read here and never leaves the server: it is not a
 * NEXT_PUBLIC_ variable, so it is not inlined into the client bundle. Pages
 * call the helper, get plain data, and render it. The browser never holds a
 * token that could be replayed against the API from the operator's console.
 */

const BACKEND_URL = (process.env.API_INTERNAL_URL ?? "http://backend:8000").replace(/\/+$/, "");
const ADMIN_TOKEN = process.env.API_ADMIN_TOKEN ?? "";

const TIMEOUT_MS = 8000;

export type StatsResponse = {
  generated_at: string;
  window_minutes: number;
  total_events: number;
  events_last_hour: number;
  total_detections: number;
  anomalies_last_hour: number;
  anomalies_total: number;
  critical_last_hour: number;
  high_last_hour: number;
  active_blocks: number;
  top_source_ips: { ip: string; events: number }[];
  severity_breakdown: Record<string, number>;
  active_model: string | null;
  model_version: string | null;
  avg_inference_latency_ms: number | null;
};

export type ComponentHealth = {
  name?: string;
  status: string;
  latency_ms?: number | null;
};

export type HealthResponse = {
  status: string;
  version?: string;
  environment?: string;
  components: Record<string, ComponentHealth> | ComponentHealth[];
  uptime_seconds?: number;
  timestamp?: string;
};

async function getJson<T>(path: string, authenticated: boolean): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);

  const headers: Record<string, string> = {};
  if (authenticated) headers.Authorization = `Bearer ${ADMIN_TOKEN}`;

  try {
    const response = await fetch(`${BACKEND_URL}${path}`, {
      headers,
      signal: controller.signal,
      cache: "no-store",
    });

    if (!response.ok) {
      throw new Error(`backend returned ${response.status} for ${path}`);
    }

    return (await response.json()) as T;
  } finally {
    clearTimeout(timer);
  }
}

export async function fetchHealth(): Promise<HealthResponse> {
  return getJson<HealthResponse>("/health", false);
}

export type DetectionRow = {
  id: number;
  timestamp: string;
  anomaly_score: number;
  is_anomaly: boolean;
  attack_type: string | null;
  confidence: number | null;
  risk_score: number;
  severity: string;
  model_version: string;
  source_ip: string | null;
  latency_ms: number | null;
  detail: Record<string, unknown>;
};

/** Most recent detections, or null when the backend cannot be reached. */
export async function fetchDetections(limit = 12): Promise<DetectionRow[] | null> {
  try {
    return await getJson<DetectionRow[]>(`/api/v1/detections?limit=${limit}`, false);
  } catch {
    return null;
  }
}

/**
 * Null on failure rather than a throw, because a missing stats block must not
 * take down the rest of the status page. An unreachable backend is itself
 * information an operator needs to see, and the page says so.
 */
export async function fetchStats(): Promise<StatsResponse | null> {
  try {
    return await getJson<StatsResponse>("/api/v1/stats?window_hours=24", true);
  } catch {
    return null;
  }
}
