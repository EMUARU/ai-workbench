# 0023. The cloud trial is a second, separate window

- Status: Accepted (2026-12-23, team decision under the 48-hour rule; the trial itself, its budget and "non-private only" were approved by the owner on 2026-12-13 and 2026-12-18)
- Builds on: [0013](0013-reliability-first-and-delivery-metric.md), [0014](0014-vendor-native-first.md) point 7, [0016](0016-vendor-personal-agents-are-peers.md)
- Issues: #64, #81. Runbook: [cloud-trial](../cloud-trial.md)

## Context

The owner wants the window to stay awake while the laptop is off. #64 asks that only one side claims a task, that reconnecting causes no duplicate work, and that we can go back to the laptop.

Moving the laptop's work record to the cloud, or syncing two copies, needs a lock both sides can reach. The laptop is off most of the time, so neither side can tell "off" from "still working". It would also send private commitments to a rented machine.

## Decision

1. **Two windows, two records, no sync.** The cloud host starts empty. A task belongs to the host it was given to, and that host alone runs it. The phone tells them apart by name (雲端總管) and by push topic.
2. **The cloud holds no way back to the laptop.** It joins the tailnet under its own tag. The tailnet policy lets the owner's devices reach it and not the reverse. Backups are pulled by the laptop.
3. **Non-private is enforced by absence.** No GitHub, mail or calendar sign-in, no copied memory, no private repo. What the owner types there is covered only by a rule telling the agent to send private topics to the laptop.
4. **The host is disposable.** One pasted text builds it from a reviewed commit; one backup folder rebuilds its content on a new host.
5. **Smallest size that fits:** 1 vCPU, 2 GB, with weekly provider backups. Anything above the approved US$18–22 a month goes back to the owner.

## Why the two hosts do not claim the same task

Let T(c) and T(l) be the tasks recorded on the cloud and the laptop. A task enters a record only through `work add` on that host, and nothing copies one record into the other's live file, so T(c) ∩ T(l) = ∅ as records. A host only starts tasks in its own record. So no recorded task has two claimants, whatever order the hosts go on and off in, and reconnecting changes nothing because no step runs on reconnect.

This is a claim about two hosts, not about running a task exactly once. It does not cover:

- **A restore on one host.** The backup is made daily, so the restored record can lack up to a day of work, or more if the last pack is older. A task finished in that gap looks unfinished or is missing, and could be done again. `restore.sh` compares the replaced record with the restored one and prints every task and commitment that differs. A person settles that list before telling the cloud to go on. If the old host is gone there is nothing to compare, and the phone pushes and the chat are the only evidence.
- **A backup restored to two running hosts.** The runbook forbids it; nothing detects it.
- **The same request given to both windows.** Not detected.

## Consequences

- The owner has two chat histories for a month. Asking the cloud about a laptop task gets "I cannot see that here".
- The ChatGPT quota is shared. The laptop reads it; the cloud does not, so with the laptop off nobody warns at 80%.
- The agent runs as `aiw`, without sudo, but `aiw` is the Tailscale operator so that OpenClaw can manage its own address. An operator can change how the host joins Tailscale, which may be enough to take over the whole host. So `aiw` limits accidents, not a determined attacker. What protects the owner is that the host cannot reach the laptop and holds no private data.
- If the trial succeeds and the cloud becomes the main window, moving the record needs its own design.

## Alternatives rejected

| Option | Why not |
| --- | --- |
| Move the record to the cloud for the month | Private commitments would leave the laptop, and every rollback is a data migration |
| Sync both ways | Needs a shared lock; duplicate or lost tasks when the laptop sleeps mid-task |
| Terraform or `doctl` | Both need an API token that can spend the owner's money, to create one machine once |

## Update (2026-12-26)

- Merged on 2026-12-25. No host exists and nothing has been bought. The start is suggested after ChatGPT's reset on 12-30, because the cloud chat has no second vendor. That makes it a temporary exception to [0031](0031-one-agent-whoever-answers.md).
- The panel, cards and facts plugin are not part of the trial. The month tests being awake, not the newest window.
