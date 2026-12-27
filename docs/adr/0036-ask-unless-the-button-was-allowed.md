# 0036. Operating the screen: ask unless the owner allowed that very button

- Status: Proposed (2026-12-28). A design only: nothing is built or switched on. Switching it on is the owner's decision.
- Builds on: [0014](0014-vendor-native-first.md) (vendor's own tool first), [0008](0008-conversations-are-not-memory.md) (private stays apart)
- Scenarios, proof and numbers: [docs/proofs/screen-gate.md](../proofs/screen-gate.md)

## Context

On 2026-12-28 the owner asked us to look at OpenUltron, which clicks and types in the owner's programs. We cannot do that; the scoreboard (0035) now has two items for it.

OpenUltron asks first when a button's name is on a list of English words. On Android the list also has a few Hindi words, and the button's code name is checked too, so a 傳送 whose code name is `send_button` does ask. By name alone, we ran the Android list: Send, Delete and Pay match; 傳送, 刪除, 付款, 送信 and 削除 do not. A longer list has the same hole for the next word.

OpenClaw has a `computer` tool, on Windows through the experimental `cua-computer` plugin. Its documentation says there is no confirmation per action. A plugin can ask the owner before something of its own runs. Looking at a window returns each element's reference, role and, when known, label and value; windows come with the program's display name, not its file (OpenClaw 2026.12.10).

## Decision

1. **The vendor's own tool first.** Claude's desktop app does this on Pro, on Windows, and asks per program. One real task with Chinese buttons is tried there. Ours is built only if that does not ask where it should, or cannot be started from the panel.
2. **A tool of our own stands in front of OpenClaw's.** The agent gets only ours; `computer` is denied to every agent. A check beside their tool would see the call but not the window, and could not look again after the owner answered. If ours is not loaded, there is no tool at all.
3. **Everything that acts asks, unless the owner allowed that very element.** Without a question it may only look at a window of a program the owner opened up, and scroll a document or list in it.
4. **One question can cover a window.** It lists the buttons, tabs and fields by name; the owner allows the list. So a calculator asks once, not six times. Anything else, such as a person in a chat list, asks each time.
5. **An allowance is narrow and short.** It holds for one open window, the same role and label, and a single left click or filling an empty field. It ends when the window closes, when its buttons, tabs or fields are no longer those the owner saw, or when the task ends. After a field was filled, or anything else changed by an action that asked (another item chosen, a box ticked), every press in that window asks and shows the text filled in; if the text does not fit in the question, it is blocked. Filling sets the value and never types keys, and text with a line break or control character is blocked, because it could send. If two elements share role and label, or the look was cut short or filtered, there is no allowance. A field whose value is not reported counts as not empty.
6. **Word lists (Traditional and Simplified Chinese, Japanese, English) only make it stricter.** Send, pay, delete, agree and the like are left out of the list in 4, so they ask every time, marked red. A word missing from the lists costs the warning, not the question.
7. **It looks again right before pressing.** If the element or the window is not what the question showed, nothing is pressed.
8. **Blocked, not asked**: clicks at a position on the screen, the keyboard, dragging, other kinds of click, pictures of the whole desktop, recording, starting or ending programs, and any element without a name. Nobody can judge "click at 312, 540", and what Enter does depends on where the cursor is. The agent is told only about windows of programs opened up.
9. **Never opened up**: browsers, terminals, Explorer with its Run box, OpenClaw, the panel and the vendors' apps, password managers, banking and payment, Windows settings. Otherwise the agent could press its own "allow". A program whose file cannot be established is treated the same.
10. **Its own agent**, without a shell, file writing or a browser, which could go around the gate.
11. No answer in time means no.

## Consequences

- Programs that draw their own buttons, such as games, and many keyboard-only steps will not work. That is the price of 8.
- It asks more than OpenUltron does. There is no "always allow": the same button can do something else the next time.
- The owner can allow something harmful by mistake. For words we do not know, the list in 4 shows the name but no warning.
- Phones are left out. OpenClaw has nothing built in for operating Android apps; its documentation describes a detour through a Mac.

## To check before building

On a test window with harmless buttons, never on real programs. If 1, 2 or 3 fails, it is not built this way.

1. A plugin can use the screen provider while `computer` stays denied to the agents, and can ask the owner about its own tool (OpenClaw refuses some calls from outside plugins; `before_tool_call` is the documented way to ask).
2. The program's file can be established for a window, not only its display name.
3. An element reference still means the same element right after looking again.
4. Filling a field only fills it, in the programs the owner uses. Roles, labels and values come through for the Chinese and Japanese programs the owner uses.
5. The question reaches the panel (#63); today it would only appear in OpenClaw's own page on the laptop.
6. The laptop's OpenClaw runs on the owner's desktop. The Store (MSIX) build works on a separate one, and its documentation calls the way around that unsupported.
