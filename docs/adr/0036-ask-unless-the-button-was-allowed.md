# 0036. Operating the screen: ask unless the owner allowed that very button

- Status: Proposed (2026-12-28). A design only: nothing is built or switched on. Switching it on is the owner's decision.
- Builds on: [0014](0014-vendor-native-first.md) (vendor's own tool first), [0008](0008-conversations-are-not-memory.md) (private stays apart)
- Scenarios, proof and numbers: [docs/proofs/screen-gate.md](../proofs/screen-gate.md)

## Context

On 2026-12-28 the owner asked us to look at OpenUltron, which clicks and types in the owner's programs. We cannot do that; the scoreboard (0035) now has two items for it.

OpenUltron asks first when a button's name is on a list of English words (on Android also a few Hindi ones). We ran its Android list: Send, Delete and Pay match; 傳送, 刪除, 付款, 送信 and 削除 do not. A longer list has the same hole for the next word.

OpenClaw has a `computer` tool, on Windows through the experimental `cua-computer` plugin. Its documentation says there is no confirmation per action. It does let a plugin block a call or ask (`before_tool_call`), and an error or timeout there blocks the call. Looking at a window returns each element's reference, role, label and value (OpenClaw 2026.12.10).

## Decision

1. **The vendor's own tool first.** Claude's desktop app does this on Pro, on Windows, and asks per program. One real task with Chinese buttons is tried there. Ours is built only if that does not ask where it should, or cannot be started from the panel.
2. **Everything asks unless it is known to be harmless, and a name never makes it harmless.** What passes without a question: looking at a window of a program the owner opened up, scrolling, switching a tab, filling a text field that was empty, and pressing a button the owner allowed.
3. **An allowance is for one exact button**: program file, window title, role and label, all unchanged. If two elements in the window share role and label, there is no allowance.
4. **One question can cover a window.** It lists the buttons by name; the owner allows that list for this task. So a calculator asks once, not six times.
5. **Word lists (Traditional and Simplified Chinese, Japanese, English) only make it stricter.** Send, pay, delete, agree and the like are left out of the list in 4, cannot be allowed for later, and are marked red. A word missing from the lists costs clarity, not the question.
6. **Blocked, not asked**: clicks at a position on the screen, the keyboard (`type`, `key`), dragging, pictures of the whole desktop, recording, and any element without a name or not in the latest look. Nobody can judge "click at 312, 540", and what Enter does depends on where the cursor is.
7. **Never opened up**: browsers, terminals, OpenClaw, the panel and the vendors' apps, password managers, banking and payment, Windows settings. Otherwise the agent could press its own "allow".
8. **Its own agent**, with the `computer` tool and no shell, file writing or browser, which could go around the gate. The general agent does not get the tool. The doctor switches the plugin off when the gate is not loaded.
9. No answer in time means no.

## Consequences

- Programs that draw their own buttons, such as games, and many keyboard-only steps will not work. That is the price of 6.
- It asks more on first use than OpenUltron does, and the same afterwards for harmless buttons.
- The owner can allow something harmful by mistake. For words we do not know, the list in 4 shows the name but no warning.
- Phones are left out: OpenClaw's documentation describes no way to operate Android apps.

## To check before building

On a test window with harmless buttons, never on real programs:

1. The hook sees the elements of the last look, on both the Codex and the Claude path. If not, the gate blocks everything.
2. An approval that arrives after the window changed does not press something else. If OpenClaw does not refuse, our plugin must look again right before pressing, which means a tool of our own around theirs.
3. Roles and labels come through for Chinese and Japanese programs the owner uses.
4. The question reaches the panel. Today it would only appear in OpenClaw's own page on the laptop (#63).
5. The tool cannot be used in the time between the gate failing to load and the doctor noticing.
