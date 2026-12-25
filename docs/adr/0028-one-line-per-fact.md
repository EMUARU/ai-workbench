# 0028. Memory is one line per fact, and a turn gets only the few that fit

- Status: Accepted (2026-12-26; the owner asked for 「一套更完美的記憶慣例方式」 that saves tokens and beats the default)
- Amends: [0002](0002-self-build-only-three-things.md), which left memory to OpenClaw. Carries out [0008](0008-conversations-are-not-memory.md) (scopes) and [0017](0017-zero-based-2027-strategy.md) §4 (the owner's Markdown files are the source of truth; what the runtime writes is only a proposal).

## Context

ADR 0002 says every built-in must pass a real test, and is replaced when it fails. OpenClaw's memory (2026.12.10) fails for this owner:

- **It cannot find Chinese.** Without an embedding service, search compares whole runs of characters. On 120 made-up facts, the owner's own words found 3 of 65 answers. The best keyword anyone could pick, with the better of its two tokenizers, found 20.
- **It pastes everything or nothing.** `MEMORY.md` goes into each conversation whole, up to 20,000 characters. With ChatGPT on the Codex runtime it is not pasted at all, and the search above is all there is.
- **Old and new stand side by side.** Daily notes are only added to.
- On the owner's laptop it had saved no fact in two weeks, only the nightly job's own notes.

## Decision

1. **One line per fact, one place per fact**, in `facts/facts.md` of the workspace (outside `memory/`, which OpenClaw indexes for every conversation), plain Markdown that can be edited by hand. The name is unique; a new value replaces the old one and keeps its date and the owner's words. The old value goes to a log, from which any change can be undone.
2. **Only the owner's words save.** A save must quote the message being answered, and its numbers and most of its words must come from there, or the owner said yes to a question that spelled out exactly what had been refused. This is a comparison of words, not of meaning: it stops what the owner never mentioned, not every misreading, so each save is announced and can be undone.
3. **A conversation starts with all facts when they are short, otherwise with their names.** After that, a message brings only the few facts that fit it (at most 5, 600 characters), each once. The model looks up a name when word matching missed it.
4. **Scopes as in ADR 0008.** Private facts are in the private agent's own file. A project's facts are read in that project, in projects linked to it, and in the everyday conversation when the project is named.
5. **It is an OpenClaw plugin without dependencies.** It uses the public hook `before_prompt_build` and one tool. OpenClaw's memory search stays for daily notes; its nightly rewriting of `MEMORY.md` is switched off when the plugin is installed.

## Alternatives

- **An embedding model** (local or paid) would find paraphrases. The owner prefers no local models and no pay-as-you-go, and matching names is something the chat model already does.
- **OpenClaw's own trigger phrases** also bring entries by message, but only from `MEMORY.md`, which is already pasted whole on two of three runtimes.
- **`MEMORY.md` kept short by hand** is as good up to about 40 facts, on the runtimes that paste it. The owner's main chat runs on the one that does not.

## Consequences

- We own a small store (three files of JavaScript) and must run `scripts/e2e_facts.py` before each OpenClaw update.
- The saving from facts themselves is a few thousand tokens per conversation. The large saving is that a conversation can start short, because nothing that matters is only in the old one.
- What is proven, measured and not yet verified: [docs/facts.md](../facts.md).
