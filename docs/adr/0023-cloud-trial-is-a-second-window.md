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

## Why no task runs twice

Let T(c) and T(l) be the tasks recorded on the cloud and the laptop. A task enters a record only through `work add` on that host, and nothing copies one record into the other's live file, so T(c) ∩ T(l) = ∅ as records. A host only starts tasks in its own record. So no recorded task has two claimants, whatever order the hosts go on and off in, and reconnecting changes nothing because no step runs on reconnect.

This fails if (a) a backup is restored to two running hosts, or (b) the owner gives the same request to both windows. The runbook forbids (a); (b) is not detected.

## Consequences

- The owner has two chat histories for a month. Asking the cloud about a laptop task gets "I cannot see that here".
- The ChatGPT quota is shared. The laptop reads it; the cloud does not, so with the laptop off nobody warns at 80%.
- If the trial succeeds and the cloud becomes the main window, moving the record needs its own design.

## Alternatives rejected

| Option | Why not |
| --- | --- |
| Move the record to the cloud for the month | Private commitments would leave the laptop, and every rollback is a data migration |
| Sync both ways | Needs a shared lock; duplicate or lost tasks when the laptop sleeps mid-task |
| Terraform or `doctl` | Both need an API token that can spend the owner's money, to create one machine once |
