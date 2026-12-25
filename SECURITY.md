# Security policy

Please report security problems privately. Do not open a public issue.

## Report a vulnerability

Use [private vulnerability reporting](https://github.com/rootSunc/USEquity/security/advisories/new)
on GitHub. Include the affected version or commit, what an attacker could do and the
smallest steps that reproduce it. Replace real API keys and contact details with
placeholders.

The aim is to acknowledge a report within 7 days and agree on disclosure once a fix is
available.

## Supported versions

Fixes land on `main` and ship in the next release. Only the latest `0.x` release
receives them.

## Scope

| Case | Report privately? |
| --- | --- |
| A credential written to a lake, log, receipt or snapshot | Yes |
| A credential in the git history or a published package | Yes |
| The console or MCP server exposing or changing data it should not | Yes |
| Wrong or missing market data | No, open an issue |
| A data provider's outage, rate limit or terms | No, contact the provider |
