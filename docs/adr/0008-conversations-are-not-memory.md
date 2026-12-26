# 0008. Conversations are not memory; memory has scopes

- Status: Accepted (2026-12-12)

## Context

OpenClaw can index chat transcripts into memory search. That would turn every conversation into memory and blur what each chat may read.

## Decision

Memory is only what is deliberately saved. Transcripts are never indexed (`scopes audit` rule `transcripts`). Memory scopes:

| Scope | Who can read it |
| --- | --- |
| General | every project and chat |
| Project | that project only |
| Linked project | read-only, when the owner links it |
| Private | private mode only |

Personal facts are confirmed with the owner before they go to general memory. Private transcripts stay in the private scope, are deleted after 30 days by default, and can be deleted at once.

## Consequences

- A chat cannot "remember" something just because it was said; it has to be saved.
- Project and link scopes are kept by the facts plugin ([0028](0028-one-line-per-fact.md)); general/private are separate agents.

## Update (2026-12-26)

- **Deleting private transcripts after 30 days is built (#154, `docs/private-general.md`), off until the owner turns it on.** The watcher deletes them through the Gateway; OpenClaw has no such setting for one agent, and never removes the files it packs old conversations into, so the watcher does. It counts from the last use. What was said before a `/new` or `/reset` cannot be reached, so the private chat in the panel starts a new conversation each time instead of resetting one.
