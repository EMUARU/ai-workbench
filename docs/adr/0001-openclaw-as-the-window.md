# 0001. Use OpenClaw as the single chat window

- Status: Accepted (2026-12-10)

## Context

The owner wants one chat window, reachable from phone and laptop, for casual talk, research, new projects and maintaining existing code, using the subscriptions they already pay for (ChatGPT Plus, Claude Pro) on a budget of about US$60 a month (hard cap US$100).

## Decision

Self-host [OpenClaw](https://docs.openclaw.ai/) on the laptop and reach its web UI over a private Tailscale network. OpenAI officially allows ChatGPT sign-in in OpenClaw; Anthropic subscription use through OpenClaw draws from the normal plan limits.

## Consequences

- No public endpoint; the phone reaches the laptop only through Tailscale.
- OpenClaw's version is pinned and upgraded deliberately, because the platform depends on its behaviour.
- Anything OpenClaw does not do well enough is replaced, not patched in place (ADR 0002).
