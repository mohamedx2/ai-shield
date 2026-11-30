import type { MatrixSeries } from "@/lib/prometheus";

/**
 * Server-rendered sparkline.
 *
 * Deliberately not a charting dependency: a monitoring strip that must load and
 * hydrate before it draws is one more thing that can fail to paint during the
 * incident it was meant to show. This is static SVG and it is in the first
 * paint.
 */
export function Sparkline({
  series,
  height = 44,
  tone = "accent",
  label,
}: {
  series: MatrixSeries[];
  height?: number;
  tone?: "accent" | "ok" | "crit";
  label: string;
}) {
  const stroke = {
    accent: "var(--color-accent)",
    ok: "var(--color-ok)",
    crit: "var(--color-crit)",
  }[tone];

  const points = series[0]?.values ?? [];

  if (points.length < 2) {
    return (
      <div
        className="flex items-center justify-center border border-line"
        style={{ height }}
        role="img"
        aria-label={`${label}: no data`}
      >
        <span className="label">no series</span>
      </div>
    );
  }

  const width = 100;
  const values = points.map(([, value]) => Number.parseFloat(value));
  const min = Math.min(...values);
  const max = Math.max(...values);
  // A flat line sits mid-height instead of dividing by zero. This is the normal
  // state of a quiet system, so it has to look deliberate.
  const span = max - min || 1;
  const pad = 3;

  const coords = values.map((value, index) => {
    const x = (index / (values.length - 1)) * width;
    const y = height - pad - ((value - min) / span) * (height - pad * 2);
    return [x, y] as const;
  });

  const line = coords.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(2)},${y.toFixed(2)}`).join(" ");
  const area = `${line} L${width},${height} L0,${height} Z`;
  const gradientId = `spark-${label.replace(/\W+/g, "-").toLowerCase()}`;

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      className="w-full"
      style={{ height }}
      role="img"
      aria-label={`${label}: ${values.length} points, min ${min}, max ${max}`}
    >
      <defs>
        <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={stroke} stopOpacity="0.28" />
          <stop offset="100%" stopColor={stroke} stopOpacity="0" />
        </linearGradient>
      </defs>

      <path d={area} fill={`url(#${gradientId})`} />
      <path d={line} fill="none" stroke={stroke} strokeWidth="1" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/**
 * A bar meter. Used where a single bounded value matters more than its history,
 * such as a saturation ratio against a known ceiling.
 */
export function Meter({
  value,
  max = 100,
  tone = "accent",
  height = 6,
}: {
  value: number;
  max?: number;
  tone?: "accent" | "ok" | "crit";
  height?: number;
}) {
  const ratio = Math.max(0, Math.min(1, max === 0 ? 0 : value / max));
  const color = { accent: "bg-accent", ok: "bg-ok", crit: "bg-crit" }[tone];

  return (
    <div className="w-full bg-raise" style={{ height }}>
      <div className={color} style={{ width: `${ratio * 100}%`, height: "100%" }} />
    </div>
  );
}
