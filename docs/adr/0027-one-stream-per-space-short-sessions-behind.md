# 0027. One continuous chat per space for the owner, a short session per card behind it

- Status: Accepted (2026-12-26; the owner asked for something better than chat, project and thread, said to build it without a prototype round, and then to look closely at the earlier designs first)
- Builds on: [0008](0008-conversations-are-not-memory.md) (memory scopes), [0020](0020-service-team-not-a-secretary.md) (one voice), [0025](0025-chat-inside-the-phone-panel.md) (chat in the panel), [0026](0026-the-list-is-changed-from-the-phone.md) (the owner's list)
- Brings back from [0012](0012-own-ui-and-north-star.md): spaces and cards in the chat, as in the stories of 2026-12-13

## Context

The owner's one conversation has grown to about 120,000 tokens, and every turn carries it. The earlier design (stories and mock-ups of 2026-12-13) already had an answer for the owner's side: an everyday space plus one per project, **one** continuous chat in each, work as cards inside the chat, conclusions pinned. Its reviewers added that nobody should be stopped from starting a new topic, and that project isolation has to be enforced by our own code.

A first idea on 2026-12-26 went further: only cards, with projects as mere tags. That contradicts two things that were decided: a project is the border of its memory (0008), and the chat should not fall into pieces.

Measured on a real OpenClaw 2026.12.10 with a fake model: a session of its own is created by the first message; two sessions answer at the same time; with a main conversation of 72,000 characters, the request in a card's session held none of it (40,000 characters, all of it the fixed instructions and tools, against 116,000). Text that the `before_prompt_build` hook puts before the message reaches the model and not the visible history, but it stays in the conversation, so old pages pile up; put at the end of the instructions there is one until it changes, and a changed one comes after the talk, last.

## Decision

1. **What the owner sees:** spaces (everyday, and one per project), each with one continuous chat. The chief proposes a project when a matter will come up often; the owner never has to file anything.
2. **What runs behind it:** each card has its own OpenClaw session. The page merges the sessions of a space by time, so it reads as one chat. Splitting is an implementation detail and is never named to the owner.
3. **A card is an entry of the owner's list**, not a second list. It has a page: goal, decisions, where it stands, what is next, whose turn. The page has a hard size limit; the file keeps every decision.
4. **A card's session starts from the page**, given by a hook at the end of the instructions and never written into the owner's message. The page is written again before each message and after every change of the list, so a turn starts from the page as it is then, also one that waited and one after a compaction. It is marked as data, not instructions.
5. **Where a sentence goes is shown before it is sent** and changed by one tap. The guess is made on the phone from the card that was just talked about and the words in the titles. No model is called for it. In doubt it stays in the space's own chat.
6. **A space is a border for memory**, not a label. General facts are read everywhere, a project's only in it, linked projects read-only. Not built here: an entry only carries the space's name for now.

## Consequences

- A session per card saves only the conversation, not the fixed part (instructions and tools). The saving on the laptop is still to be measured with real use.
- A card does not know what was said elsewhere unless it is on its page or in memory. That is the price; the page is what must be kept good, and tests bound its size, not its quality.
- Built in steps, each its own pull request: the record (this one); sessions and the hook; the page; pinned conclusions and search; memory per space.
