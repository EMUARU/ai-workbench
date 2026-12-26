# 0026. The owner's list is changed from the phone, and takes the place of reports

- Status: Accepted (2026-12-26; the owner that day: such reports are not useful, better manage tasks)
- Amends: [0024](0024-phone-panel-looks-first.md) point 1 (the page never writes)

## Context

Three scheduled jobs write a morning, an evening and a weekly report into the chat. The owner finds them impractical: they have to be read, and nothing in them can be acted on. The panel already shows the same records, but only to look at. ADR 0024 kept it from writing because an answer written to a file would be stored and nobody would act on it. That holds for decisions and accepted work. It does not hold for the owner's own things: finishing or putting one off needs nobody to act.

## Decision

1. **The panel writes the owner's list, and only that**: `commitments.jsonl`, through the store the chief already uses, with add, done, due, drop and reopen. Decisions and finished work are still answered through the conversation (ADR 0025), where the chief acts on them.
2. **Sorted by whose turn it is**: waiting for the owner (decisions, results, own things due today or late), being done (the team), later.
3. **A change says how things are to be.** The same request twice ends the same; adding carries the tap's own key. All writers of the file share one lock.
4. **While offline only new things wait.** Adding cannot undo anything, so it is kept on the phone and handed over later, once. Any other change that did not arrive is said and shown as not made: a late replay could undo what the chief did meanwhile.
5. **No model is called** for a change. Handing a thing to the chief puts a sentence in the text box; the owner sends it.
6. **The reports stop later**, once what they alone bring (mail, calendar, GitHub) arrives as things on the list. Until then they run beside the main conversation.

## Consequences

- The panel's server can now change one file. The same checks as for the chat apply: the owner's Tailscale login, a header other sites cannot add, a `*.ts.net` name.
- The chief learns of a change when it next reads the list, not at once.

## Update (2026-12-26)

- The three jobs run beside the main chat since 2026-12-26, so the owner's messages no longer wait for them. `secretary jobs` makes them that way too, and keeps the old job when the result of the new one would reach no chat (#157).
- **Point 6 is closer than it reads.** In the laptop's settings mail and calendar are switched off, so of the three sources only GitHub has to move. What also has to move is listed in 0020 and 0014: ordinary items and prepared decisions that wait for a brief, and the checks that were planned for the weekly review. Connecting mail and calendar is a separate step for the owner, not a condition for ending the reports.
- **Point 6 is built (#157).** Each check-in writes what it found outside to a file, and the panel lists it. With `[checkin] reports = false` the three jobs are removed, and after each of `brief_times` the phone rings at most once, by the program alone, if something was never told. The bound of ADR 0020 is unchanged (proof in `docs/proofs/service-team.md`). Default `true`: switching it off is the owner's choice. #152 has no code in the weekly review, so it loses nothing.
