#!/bin/sh
# ---------------------------------------------------------------------------
# Phase 2 observability verification.
#
# This is an ASSERTION script, not a demo. Every check either passes or the
# script exits non-zero, so it is usable as a CI gate and as a pre-deploy
# check. "The containers are running" is not the claim being tested: a stack
# of healthy containers that ships no data is exactly the failure this project
# is most concerned with.
#
# Run with: make obs-verify
# ---------------------------------------------------------------------------
set -eu

failures=0
pass() { printf '  \033[32mPASS\033[0m  %s\n' "$1"; }
fail() { printf '  \033[31mFAIL\033[0m  %s\n' "$1"; failures=$((failures + 1)); }
note() { printf '  \033[2m....\033[0m  %s\n' "$1"; }

check() {
  # check <description> <url> <expected substring>
  # Case-insensitive: these are third-party readiness strings and the
  # capitalisation differs between components ("ready" vs "is Ready").
  body=$(curl -fsS --max-time 10 "$2" 2>/dev/null || true)
  if printf '%s' "$body" | grep -qi "$3"; then
    pass "$1"
  else
    fail "$1 (expected '$3' from $2)"
  fi
}

# Loki answers /ready with 503 until its ring is settled. Polling here rather
# than failing immediately keeps the check honest -- it tests readiness, not
# how fast the stack was brought up.
wait_for() {
  # wait_for <description> <url> <expected> <attempts>
  i=0
  while [ "$i" -lt "$4" ]; do
    if curl -fsS --max-time 5 "$2" 2>/dev/null | grep -qi "$3"; then
      return 0
    fi
    i=$((i + 1))
    sleep 2
  done
  return 1
}

echo ""
echo "AI-SHIELD observability verification"
echo ""

# --- 1. Every component is actually answering ---------------------------
echo "Component reachability"
if wait_for loki http://loki:3100/ready ready 15; then
  pass "Loki /ready"
else
  fail "Loki /ready never reported ready"
fi
check "Loki /metrics"               http://loki:3100/metrics        "loki_build_info"
check "Prometheus /-/healthy"       http://prometheus:9090/-/healthy "Prometheus Server is Healthy"
check "Prometheus /-/ready"         http://prometheus:9090/-/ready   "Ready"
check "Grafana /api/health"         http://grafana:3000/api/health   "database"
check "Backend /metrics"            http://backend:8000/metrics     "ai_build_info"
check "Backend /health"             http://backend:8000/health      "status"

# --- 2. Prometheus is scraping what it is supposed to scrape ------------
echo ""
echo "Prometheus scrape targets (a target that is not 'up' is dead data)"
targets=$(curl -fsS --max-time 10 http://prometheus:9090/api/v1/targets 2>/dev/null || echo '{}')
if printf '%s' "$targets" | grep -q '"health":"up"'; then
  up=$(printf '%s' "$targets" | grep -o '"health":"up"' | wc -l | tr -d ' ')
  down=$(printf '%s' "$targets" | grep -o '"health":"down"' | wc -l | tr -d ' ')
  note "$up targets up, $down down"
  if [ "$down" -gt 0 ]; then
    fail "$down scrape target(s) down -- alerting on them can never fire"
    printf '%s' "$targets" | tr ',' '\n' | grep '"health":"down"' | grep -o '"scrapeUrl":"[^"]*"' || true
  else
    pass "all scrape targets up"
  fi
else
  fail "could not read Prometheus targets API"
fi

# --- 3. Alert rules loaded ---------------------------------------------
# A rule file that fails to load is silently absent: Prometheus starts, reports
# healthy, and evaluates nothing. Counting loaded rules is the only way to tell
# "no rules configured" from "rules configured and fine".
echo ""
echo "Alert rules (a rule that does not load never fires)"
rules=$(curl -fsS --max-time 10 http://prometheus:9090/api/v1/rules 2>/dev/null || echo '{}')
loaded=$(printf '%s' "$rules" | grep -o '"type":"alerting"' | wc -l | tr -d ' ')
health=$(printf '%s' "$rules" | grep -o '"health":"ok"' | wc -l | tr -d ' ')
bad=$(printf '%s' "$rules" | grep -o '"health":"err"' | wc -l | tr -d ' ')
note "$loaded alerting rule group(s), $health healthy, $bad in error"
if [ "$loaded" -eq 0 ]; then
  fail "no alerting rules loaded -- rule_files glob matched nothing?"
elif [ "$bad" -gt 0 ]; then
  fail "$bad rule group(s) failed to evaluate"
else
  pass "all alert rules loaded and evaluating"
fi

# --- 4. Rule files are wired in ----------------------------------------
# Asked through Prometheus's own config API rather than by looking at the
# filesystem: this probe container is not the Prometheus container, so it
# cannot see /etc/prometheus. Checking `rule_files` here confirms the glob the
# server actually loaded, which is the thing that matters.
echo ""
echo "Rule file configuration"
cfg=$(curl -fsS --max-time 10 http://prometheus:9090/api/v1/status/config 2>/dev/null || echo '{}')
if printf '%s' "$cfg" | grep -q "rule_files"; then
  pass "rule_files is configured in the live Prometheus config"
else
  fail "Prometheus reports no rule_files -- every rule in rules/ is unreachable"
fi

# --- 5. Grafana datasources are provisioned ----------------------------
# Grafana starts perfectly happily with zero datasources, which looks like a
# working dashboard until you click a panel and get "datasource not found".
echo ""
echo "Grafana datasources"
ds=$(curl -fsS --max-time 10 -u "admin:${GRAFANA_ADMIN_PASSWORD}" \
  http://grafana:3000/api/datasources 2>/dev/null || echo '[]')
if printf '%s' "$ds" | grep -q '"type":"prometheus"'; then
  pass "Prometheus datasource provisioned"
else
  fail "Prometheus datasource missing -- dashboard panels will not render"
fi
if printf '%s' "$ds" | grep -q '"type":"loki"'; then
  pass "Loki datasource provisioned"
else
  fail "Loki datasource missing -- log panels will not render"
fi

# --- 6. Application metrics actually reach Prometheus -------------------
echo ""
echo "Metric delivery (exported is not the same as stored)"
q() {
  curl -fsS --max-time 10 --get --data-urlencode "query=$1" \
    http://prometheus:9090/api/v1/query 2>/dev/null || echo '{}'
}
if q 'ai_build_info' | grep -q '"value"'; then
  pass "ai_build_info stored (backend is scraped end to end)"
else
  fail "ai_build_info absent from Prometheus -- backend scrape path is broken"
fi
if q 'up{job="ai-shield-backend"}' | grep -q '"1"'; then
  pass "ai-shield-backend target reports up=1"
else
  fail "ai-shield-backend target is not up"
fi
if q 'node_memory_MemTotal_bytes' | grep -q '"value"'; then
  pass "node-exporter metrics stored (host memory visible)"
else
  fail "node_memory_MemTotal_bytes absent -- node-exporter is not being scraped"
fi

# --- 7. Log pipeline ----------------------------------------------------
# The point of the whole plane: a line written to a watched file must be
# queryable in Loki. Anything less and the system is decorative.
echo ""
echo "Log pipeline (Loki push path)"
marker="ai-shield-phase2-probe-$$"
start=$(date -u +%s)
# The directory is created rather than assumed. On a fresh VPS the lab path
# does not exist until something writes to it, and a missing directory would
# make this check fail for a reason that has nothing to do with the pipeline.
mkdir -p /var/log/ai-shield-lab
printf '{"timestamp":"%s","source":"probe","event_type":"phase2_verification","message":"%s"}\n' \
  "$(date -u +%Y-%m-%dT%H:%M:%S.000+00:00)" "$marker" >> /var/log/ai-shield-lab/events.log

found=no
i=0
while [ "$i" -lt 12 ]; do
  result=$(curl -fsS --max-time 5 --get \
    --data-urlencode "query={stream=\"lab\"} |= \"$marker\"" \
    --data-urlencode "start=$((start - 30))000000000" \
    http://loki:3100/loki/api/v1/query_range 2>/dev/null || echo '{}')
  if printf '%s' "$result" | grep -q "$marker"; then
    found=yes
    break
  fi
  i=$((i + 1))
  sleep 5
done

if [ "$found" = yes ]; then
  pass "lab event reached Loki and is queryable (end-to-end log path works)"
else
  fail "lab event never appeared in Loki -- Alloy is not shipping logs"
  note "checked {stream=\"lab\"} for $marker"
fi

# --- 8. Loki ingestion is not silently discarding lines -----------------
# `reject_old_samples` is a deliberate protection, not a fault: Loki rejects
# anything older than reject_old_samples_max_age so a clock-skewed agent cannot
# backfill the index with years of history. Counting it as a failure would make
# this check permanently red, which is how a check gets ignored.
#
# Every OTHER reason is a real defect -- an over-limit ingestion rate, an
# out-of-order write, or a rejected stream -- because it means data that
# should have been stored was dropped.
echo ""
echo "Loki ingestion health"
discard_metrics=$(curl -fsS --max-time 10 http://loki:3100/metrics 2>/dev/null \
  | grep '^loki_discarded_samples_total' || true)

if [ -z "$discard_metrics" ]; then
  pass "no lines discarded by Loki"
else
  age=$(printf '%s' "$discard_metrics" \
    | grep 'reason="greater_than_max_sample_age"' | awk '{s += $2} END {print s+0}')
  other=$(printf '%s' "$discard_metrics" \
    | grep -v 'reason="greater_than_max_sample_age"' | awk '{s += $2} END {print s+0}')

  if [ "$age" != "0" ]; then
    note "$age line(s) rejected as older than the retention/age window (expected protection)"
  fi

  if [ "$other" = "0" ]; then
    pass "no lines discarded for an unexpected reason"
  else
    fail "$other line(s) discarded -- logs are being lost"
    printf '%s' "$discard_metrics" | grep -v 'reason="greater_than_max_sample_age"'
  fi
fi

# --- Verdict ------------------------------------------------------------
echo ""
if [ "$failures" -eq 0 ]; then
  printf '\033[32mALL CHECKS PASSED\033[0m  the observability plane is working.\n'
  exit 0
fi
printf '\033[31m%d CHECK(S) FAILED\033[0m  the observability plane is NOT working.\n' "$failures"
exit 1
