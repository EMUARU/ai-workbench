# 0025. The owner chats inside the phone panel

- Status: Accepted (2026-12-25; asked whether the panel could hold the chat, the owner answered 「至少想要超越 duet 的方便度」, and then to compare with Hermes and Orca as well)
- Amended by: [0027](0027-one-stream-per-space-short-sessions-behind.md) (points 1 and 2: with cards on, a card has its own session, and the page merges them)
- Amends: [0017](0017-zero-based-2027-strategy.md) (own chat UI was to wait for the Q2 review), [0024](0024-phone-panel-looks-first.md) (the panel only looks)

## Context

The panel shows what waits for the owner, but answering means copying a sentence, opening OpenClaw and pasting it. The phone apps we compare with (pages read 2026-12-25; none of them installed or tried):

| | [Claude Duet](https://support.claude.com/en/articles/17631495-get-started-with-claude-duet) | Hermes Mobile ([1](https://www.thurrott.com/a-i/345016/hermes-agent-1-0-comes-to-mobile), [2](https://alphasignal.ai/news/nous-research-ships-hermes-mobile-to-run-ai-agents-on-any-phone)) | [Orca Mobile](https://apps.apple.com/us/app/orca-ide/id6766130217) | Panel after this |
| --- | --- | --- | --- | --- |
| One conversation and what waits, in one window | chat, plus a Tasks tab | chat; waiting items not mentioned | a mirror of the desktop's terminals | yes |
| Answer a prepared decision | asks in the chat | not mentioned | typed into the terminal | one tap, with undo |
| Written while the computer is off | works in the cloud | not mentioned | not possible | kept on the phone, sent once when it is back |
| Each vendor's remaining allowance next to the chat | no | not mentioned | on the desktop | yes |
| Available to the owner | US waiting list | yes, price reported differently by the two sources | yes | yes, no extra cost |
| **Works while the laptop is off** | **yes** | with Hermes Cloud | no | no (cloud trial, ADR 0023) |
| **Voice** | **voice messages** | **live voice, Siri** | no | speech becomes text to send, answers can be read aloud; talk in turns (2026-12-27) |
| **Share a photo or link into it** | not mentioned | **yes** | no | photos and files; from other apps on Android only |

The bottom three rows are where the others are ahead. Photos, sharing, dictation and reading answers aloud were added on 2026-12-26.

## Decision

1. **The panel shows and sends the owner's main OpenClaw conversation**, the same one as on the laptop. OpenClaw stays the engine; no second memory, no second history.
2. **The laptop stands in between.** The page talks only to the panel, the panel talks to the Gateway on `127.0.0.1`. The Gateway token never reaches the phone. The conversation is named in the settings, never by the phone; events about any other conversation are dropped.
3. **The private conversation is not reachable here yet**, and the settings refuse it. It comes with its own lock (the owner's choice of 2026-12-13), as a separate change.
4. **A decision is answered by sending the sentence that was copied before**, so the head of staff records it and acts, as today. No answer is written to the record from the page. For a decision written after reading the web, only its number is sent, not the option's words.
5. **At most one copy of a message**, also when the connection breaks while sending.
6. **Off by default** (`panel_chat`), because it is the panel's first way to change something. A request must carry the owner's Tailscale login and a header that another web page cannot send.
7. **No new dependency.** The Gateway speaks WebSocket; the part of it that is needed is about 100 lines of standard library.

## Consequences

- The panel connects as the Gateway's local backend client, which the Gateway admits with its shared token and without pairing. OpenClaw reserves that path for local helpers, so an update may change it. `scripts/e2e_panel_chat.py` checks it on a real install before each OpenClaw update.
- Ending an answer asks the Gateway for admin rights for that one request; it allows nothing less for an answer that another connection started.
- Speech becomes words through OpenClaw's own dictation (`talk.session.*`), so the panel adds no service, key or cost of its own, and the owner chooses the recognizer in one place. The words come back to the text box; they go out by themselves only when the owner chose that.
- Answers are read by the phone's own voice, off by default. A voice that the phone marks as not local is not used, because it would send the answer to another company.
- *Added 2026-12-27:* the owner found the phone's voice bad and can choose another one (`panel_speaker`): Microsoft's online voices, which get the sentences that are read, or a program on this computer. The panel names the service in every request, because OpenClaw otherwise goes on to any service it has a key for, and those can cost money. The private chat is never read.
- *Added 2026-12-27:* a conversation by voice is dictation and reading in turns, not a live speech model: no extra service, no cost, the same conversation and memory. The owner cuts in by speaking or with a tap. Speaking is decided in two steps: loudness on the phone only pauses the reading, and the dictated words decide whether it ends. So a wrong guess costs a pause, at most twice an answer, never a message that nobody meant.
- Photos do not wait in OpenClaw behind an answer: there the model gets only their file names (seen with 2026.12.10). The phone keeps them until the answer ends, and the panel refuses them until then. The check on a real install covers it.
- "New chat" (`/new`) needs admin rights too and stays in OpenClaw's own page.
- What the owner says in the panel uses the same allowance as in OpenClaw. The panel itself calls no model.
