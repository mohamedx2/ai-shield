import { PageHeader, Panel, Stat, StatusDot, UpstreamNotice, EmptyRow, type Tone } from "@/components/ui";
import { ruleGroups, UpstreamError, type RuleGroup, type RuleNode } from "@/lib/prometheus";

export const dynamic = "force-dynamic";

const SEVERITY_STYLE: Record<string, string> = {
  critical: "text-crit",
  high: "text-warn",
  medium: "text-accent",
  low: "text-muted",
  info: "text-muted",
  warning: "text-warn",
};

function stateTone(state: string): Tone {
  if (state === "firing") return "crit";
  if (state === "pending") return "warn";
  if (state === "inactive") return "idle";
  return "unknown";
}

export default async function AlertsPage() {
  let groups: RuleGroup[] | null = null;
  let error: string | null = null;

  try {
    groups = await ruleGroups();
  } catch (e) {
    error = e instanceof UpstreamError ? e.detail : String(e);
  }

  const all = (groups ?? []).flatMap((g) => g.rules);
  const alerting = all.filter((r) => r.type === "alerting");
  const recording = all.filter((r) => r.type === "recording");
  const firing = all.filter((r) => r.state === "firing");
  const pending = all.filter((r) => r.state === "pending");
  const broken = all.filter((r) => r.health === "err");

  const severityOf = (rule: RuleNode) => rule.labels.severity ?? "none";

  return (
    <>
      <PageHeader
        code="04"
        title="Alertes"
        subtitle="Règles d'alerte telles que Prometheus les a chargées et évaluées. Une règle qui ne s'évalue pas ne se déclenche jamais : l'état d'évaluation est donc affiché à côté de l'état d'alerte."
      />

      <Panel lit index={0} className="mb-5">
        <div className="grid grid-cols-2 md:grid-cols-4">
          <Stat
            index={1}
            label="Firing"
            value={groups ? String(firing.length) : "—"}
            tone={firing.length > 0 ? "crit" : groups ? "ok" : "unknown"}
            note={firing.length > 0 ? "requires attention" : "nothing active"}
          />
          <Stat
            index={2}
            label="Pending"
            value={groups ? String(pending.length) : "—"}
            tone={pending.length > 0 ? "warn" : groups ? "ok" : "unknown"}
            note="for duration, not yet fired"
          />
          <Stat
            index={3}
            label="Evaluation errors"
            value={groups ? String(broken.length) : "—"}
            tone={broken.length > 0 ? "crit" : groups ? "ok" : "unknown"}
            note={broken.length > 0 ? "these rules are blind" : "all rules evaluating"}
          />
          <Stat
            index={4}
            label="Alerting rules"
            value={groups ? `${alerting.length}` : "—"}
            tone="idle"
            note={groups ? `${recording.length} recording · ${groups.length} groups` : "unavailable"}
          />
        </div>
      </Panel>

      {error ? (
        <div className="mb-5">
          <UpstreamNotice
            source="Prometheus rules"
            message="Cannot list alert rules"
            detail={error}
          />
        </div>
      ) : null}

      {groups && groups.length === 0 ? (
        <Panel index={5}>
          <div className="px-4 py-12 text-center">
            <p className="label">no rules loaded</p>
            <p className="readout mx-auto mt-3 max-w-lg text-[0.8125rem] leading-relaxed text-dim">
              Prometheus started cleanly with no alerting rules at all, which it reports as a
              healthy state. Rule files are expected in{" "}
              <span className="text-accent">observability/prometheus/rules/</span>.
            </p>
          </div>
        </Panel>
      ) : null}

      {(groups ?? []).map((group, groupIndex) => {
        const groupBroken = group.rules.some((r) => r.health === "err");
        const groupFiring = group.rules.filter((r) => r.state === "firing").length;

        return (
          <Panel
            key={`${group.file}-${group.name}`}
            title={group.name}
            code={`4.${groupIndex + 1}`}
            className="mt-5"
            lit={groupFiring > 0}
            index={groupIndex + 6}
            right={
              <span className="flex items-center gap-3">
                {groupFiring > 0 ? (
                  <span className="readout text-[0.8125rem] text-crit">
                    {groupFiring} firing
                  </span>
                ) : null}
                {groupBroken ? (
                  <span className="readout text-[0.8125rem] text-crit">evaluation error</span>
                ) : null}
                <span className="label">{group.rules.length} rules</span>
              </span>
            }
          >
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead className="bg-panel-2">
                  <tr className="row">
                    <th className="label px-4 py-2 text-left">State</th>
                    <th className="label px-4 py-2 text-left">Rule</th>
                    <th className="label px-4 py-2 text-left">Severity</th>
                    <th className="label px-4 py-2 text-left">For</th>
                    <th className="label px-4 py-2 text-left">Summary</th>
                  </tr>
                </thead>
                <tbody>
                  {group.rules.length === 0 ? (
                    <EmptyRow colSpan={5}>empty group</EmptyRow>
                  ) : (
                    group.rules.map((rule) => (
                      <tr key={rule.name} className="row align-top">
                        <td className="px-4 py-2.5">
                          <span className="flex items-center gap-2">
                            <StatusDot tone={stateTone(rule.state)} pulse={rule.state === "firing"} />
                            <span className="readout text-[0.8125rem] text-fg">{rule.state}</span>
                          </span>
                        </td>
                        <td className="readout px-4 py-2.5 text-[0.8125rem] whitespace-nowrap text-accent">
                          {rule.name}
                        </td>
                        <td
                          className={`px-4 py-2.5 font-display text-[0.8125rem] tracking-[0.12em] uppercase ${
                            SEVERITY_STYLE[severityOf(rule)] ?? "text-dim"
                          }`}
                        >
                          {severityOf(rule)}
                        </td>
                        <td className="readout px-4 py-2.5 text-[0.8125rem] whitespace-nowrap text-muted">
                          {rule.duration > 0 ? `${rule.duration}s` : "—"}
                        </td>
                        <td className="px-4 py-2.5 text-[0.8125rem] text-muted">
                          {rule.annotations.summary ?? "—"}
                          {rule.lastError ? (
                            <span className="readout mt-1 block text-[0.8125rem] text-crit">
                              {rule.lastError}
                            </span>
                          ) : null}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
            <p className="border-t border-line px-4 py-2 text-[0.8125rem] text-dim">
              <span className="readout">{group.file}</span> · evaluated every{" "}
              <span className="readout">{group.interval}s</span>
            </p>
          </Panel>
        );
      })}
    </>
  );
}
