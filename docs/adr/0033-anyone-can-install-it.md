# 0033. Anyone can install it: one installer, one page of questions, the full feature set

- Status: Accepted (2026-12-26; the owner asked for it. The technical choices follow the owner's 48-hour rule)
- Amends: [0019](0019-position-as-a-product.md) (one user first), [0017](0017-zero-based-2027-strategy.md) (the public release waits for April to June)
- Design, inventory and proof: [docs/setup.md](../setup.md)

## Context

The owner, 2026-12-26: 「讓別人安裝好安裝檔和簡單帳號設定看客製化就要能用到完整功能喔」. Another person should run an installer, connect their accounts, look over the customization, and have everything.

Today only one computer has everything, and it got there by hand over two weeks: 24 steps, most of them typed by a model ([inventory](../setup.md#盤點)). Paths, a time zone and a sign-in script of that computer were defaults in the code.

## Decision

1. **Each person runs their own copy with their own subscriptions.** A plan is personal at both vendors, so there is no shared account and no service we host. "Other people can install it" does not mean accounts, sharing or hosting; those stay out of scope (0019).
2. **One core does the work, everywhere.** `ai_workbench.setup` is a list of steps. Each step says how to see that it is done, and does its work only when it is not. Windows, a Linux computer and the cloud host differ only in how Python gets there and how programs start by themselves.
3. **The questions are one local page**, with a default for each. Closing it with nothing changed gives a working setup. The page opens again later and is then the settings page.
4. **Sign-ins are the vendors' own.** The page opens `openclaw models auth login` or `claude auth login`; we never see, ask for or store a password or token.
5. **An own OpenClaw profile**, `ai-workbench`. An OpenClaw that is already there keeps its settings, agents and port. Every call, sign-ins included, goes through one wrapper that sets the profile; nothing of ours runs a bare `openclaw`.
6. **Files the owner edited stay edited.** Running setup again changes a setting only when its answer changed.
7. **What costs quota, money or privacy is off until chosen**, and the page says what it costs: prepared work, scheduled reports, dictation (a large download), GitHub.
8. **Fixed versions** of Node, Python and OpenClaw, checked by SHA-256 or by the registry's integrity hash. We raise them after our own end-to-end checks passed.
9. **Windows gets a real installer** (Inno Setup, for the current user, without administrator rights), built in CI from the same commit.

## Considered and not chosen

| Option | Why not |
| --- | --- |
| OpenClaw's Windows Hub plus instructions for our part | Its Gateway runs in an isolated session or in WSL; our watcher, doctor and dictation must run next to it. And the 20 steps after it stay manual |
| Docker | Needs WSL and Docker Desktop on Windows, and the sign-in and dictation have to reach out of it |
| A hosted service | Personal plans cannot be shared, and all private content would be with us |
| A PowerShell script that does everything | It would be written again for Linux, and PowerShell 5.1 already cost us two bugs with Chinese text |

## Consequences

- The installer is not signed, so Windows shows a warning ("unknown publisher"). A certificate costs money every year; that is the owner's decision.
- Tests run on a clean Windows Server from GitHub Actions and in clean Ubuntu containers. Windows 11 Home on a real person's computer, real sign-ins and a real phone are not covered by that.
- The first laptop keeps its own layout. Moving it is a separate decision.
