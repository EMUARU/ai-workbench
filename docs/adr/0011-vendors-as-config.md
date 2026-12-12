# 0011. Vendors are configuration; subscriptions and APIs are separate accounts

- Status: Accepted (2026-12-12)

## Context

Plans, prices and models change often. Hard-coding ChatGPT, Claude and Muse would make every change a code change.

## Decision

Each account is a `[accounts.<id>]` entry in `router.toml` with `kind` (subscription or api), `tier`, and its own limits. A subscription and an API key of the same vendor are two accounts. API accounts need a monthly cap. Usage is split into the owner's own use and the platform's.

## Consequences

- Adding or dropping a vendor is a config edit plus ledger rows.
- Cloud hosting of the gateway is a separate trial planned for 2027-01; it does not change this design.
