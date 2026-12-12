# 0009. The paid fallback lane is an owner-only switch with a monthly cap

- Status: Accepted (2026-12-12)

## Context

Some legal requests are over-refused by every subscription model. A paid, less-restricted model can take them, but it costs money.

## Decision

The lane is off by default and only the owner turns it on (`router.lane on|off`, or by saying so in chat). It has a monthly cap (default US$5) and stops at the cap. Only the platform's spend counts. The legality floor still applies before any reroute.

## Consequences

- Money is never spent without the owner having switched it on; raising the cap needs the owner's explicit word.
