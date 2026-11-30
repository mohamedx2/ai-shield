# Security Policy

AI-SHIELD is a security tool, so vulnerabilities in it are taken seriously.

## Supported versions

| Version | Supported |
| --- | --- |
| `main` | Yes |
| Older commits | No |

## Reporting a vulnerability

Please **do not open a public issue** for a security problem.

Report it privately through GitHub:
[Report a vulnerability](https://github.com/mohamedx2/ai-shield/security/advisories/new)
(Security tab → "Report a vulnerability").

Include:

- the affected component (API, detector, protection engine, console, deployment config);
- steps to reproduce or a proof of concept;
- the impact you observed and any suggested fix.

You can expect an acknowledgement within 7 days and an assessment within 30 days.

## Security posture by default

- The API, Grafana and the console bind to `127.0.0.1` only; PostgreSQL, Loki and
  Prometheus publish no host port.
- Containers run as non-root with all Linux capabilities dropped.
- The protection engine defaults to `monitor` mode and refuses to start with an
  inconsistent blocking configuration.
- Only SHA-256 hashes of raw log lines are stored; secrets are redacted from logs.
