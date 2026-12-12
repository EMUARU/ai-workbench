# 0006. Replace OpenClaw web push with ntfy

- Status: Accepted (2026-12-11)

## Context

The proactive secretary must reach the owner's phone. OpenClaw's built-in web push never arrived on a phone signed in through Tailscale.

## Decision

Push through [ntfy](https://ntfy.sh/) instead. The topic name acts as a password and lives only in the private settings; the public template leaves it empty, and the CI privacy check fails if a filled-in topic appears here.

## Consequences

- One more external service, but a small, open-source one with a phone app and no account needed.
- First real example of the "test built-ins, replace on failure" rule in ADR 0002.
