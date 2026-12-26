# 0022. Measure how often each quota can be read, and only advise when two cannot

- Status: Accepted (2026-12-23). Implements the January study and the first stop rule of [0017](0017-zero-based-2027-strategy.md); a team decision under the owner's request to finish the January work now.

## Context

ADR 0017 says: if two vendors still give no reliable quota data after January, switch to advisory routing only. Nobody had defined "reliable", and nothing measured it. The owner's ledger now holds ten days of automatic readings, so it can be measured.

What it shows (details, sources and terms in [usage.md](../usage.md)):

- ChatGPT is read practically every time (68 of the last 69 rounds). Claude is read every time while its sign-in works, and never while it does not (a week in December). Muse reports nothing, not even the weekly number, whenever its 5-hour window is idle, so it was read in 5 of the last 69 rounds.
- Readings came 66 minutes apart but expire after 60, so every vendor was unknown about 9% of the time.

## Decision

1. **Reliable** means: over the last 3 days, a valid weekly number in at least 90% of the automatic reading rounds. A missing, unverified, malformed or already-reset number is not a reading, and never 0% ([0003](0003-unknown-quota-never-dispatches.md)). Readings somebody typed in are left out, and so is time when nothing was read at all (computer off). Under 24 rounds there is no verdict.
2. The vendors that count are the subscriptions named in `[routes]`, whether or not automatic dispatch is on for them.
3. **With two or more unreliable vendors the router only advises.** Background dispatch, refusal reroutes and the paid lane become suggestions, and the per-turn router leaves the chat model alone. The owner's direct requests and the local model are not affected. It ends by itself when readings recover.
4. This applies from now, not from February. For the same readings it can only make the platform do less. (Reading more often, point 6, gives the router fresh numbers more of the time, so outside advisory mode it may dispatch more.)
5. Everything is a setting: `[dispatch] advisory` (`auto`, `on`, `off`) and `[readability]`.
6. The default reading interval becomes 30 minutes, which closes the gap.
7. Prefer the vendor's own command over a borrowed token, and do not poll a vendor that says polling is unsupported (Google, for consumer plans).

## Consequences

- Muse alone does not trigger the rule. Muse plus a dead Claude sign-in does, which is right: only one vendor is left to route between.
- Replaying the ledger of 13 to 22 December (current router settings, one background chat task every 20 minutes, 678 in all): 68% could be dispatched before, 0% after, because Claude and Muse were both unreadable for the whole period or still counted as such. All of them could still go ahead on the owner's word.
- An idle Muse is never dispatched to automatically. Guessing its weekly number from the last one seen would fix that, but rests on undocumented behaviour, so we do not.
- Unverified: how much weekly quota one task or chat turn costs; whether vendors mind a read every half hour (none publishes a limit); that the thresholds of 3 days and 90% are the best ones.

## Update (2026-12-26)

First three days under this rule, to 2026-12-25: ChatGPT 97%, Claude 97%, Muse 0% of 106 rounds. One unreliable vendor, so the platform may dispatch. Muse cannot be counted on, so if ChatGPT or Claude also drops below 90%, the platform only advises.
