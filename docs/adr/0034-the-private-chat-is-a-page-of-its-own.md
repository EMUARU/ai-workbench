# 0034. The private chat is a page of its own, behind a PIN or a fingerprint

- Status: Accepted (2026-12-26). The way in (fingerprint/PIN by default, ask once, or open) and leaving after 15 minutes are the owner's choices of 2026-12-13.
- Builds on: [0008](0008-conversations-are-not-memory.md), [0025](0025-chat-inside-the-phone-panel.md), [0027](0027-one-stream-per-space-short-sessions-behind.md)

## Context

The panel opens for whoever holds the owner's unlocked phone. The general agent cannot read private memory, but until now the private chat was only reachable in OpenClaw's own page. The review of 2026-12-13 asked that private mode be kept apart by the server, not by a colour, and that nothing of it stay on the screen or the phone.

## Decision

1. **Its own page and its own server side.** `/private` shares colours and drawing code with the everyday page and nothing else: no draft, copy, search, card or notification. The laptop names the conversation; the phone cannot.
2. **The lock is checked on the laptop.** A PIN, kept as an scrypt hash, with growing waits after five wrong ones. The fingerprint gives a secret of 32 bytes made by a passkey of the phone (WebAuthn `prf`), of which only the hash is kept. So no signature has to be checked and no new dependency is needed.
3. **The pass lives in the page's memory.** Closing, reloading, a restart of the panel or 15 minutes without a touch end it.
4. **Each visit is a new conversation.** Earlier ones can be opened, or deleted at once, because OpenClaw deletes whole conversations only.
5. **Off until switched on** (`panel_private`). The installer switches it on with the private agent.

## Consequences

- The first person to open the page chooses the PIN. The owner should do that right after switching it on.
- The PIN guards the phone, not the laptop: whoever runs programs there reads the conversations anyway, and can reset it (`secretary private reset-pin`).
- "Fingerprint" means whatever unlocks the phone: Android also takes the code of its screen lock, and the passkey may sync within the owner's Google account. Somebody who should not get in with that code is kept out by not setting up the fingerprint.
- A phone without `prf` uses the PIN.
- Photos, files and dictation are not in the private page yet.
