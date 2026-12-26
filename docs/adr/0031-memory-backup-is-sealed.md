# 0031. The memory backup is sealed on the owner's computer, with the owner's own key

- Status: Accepted (2026-12-26; the owner said yes to a daily encrypted backup to the private repo, with the key on the laptop and in the owner's password manager)
- Builds on: [0004](0004-public-code-private-data.md) (what may leave the laptop), [0028](0028-one-line-per-fact.md) (the facts file)
- Replaces: the plan to use git-crypt (issue #6)

## Context

The facts file on the laptop is the only copy. The daily upload to the private repo (#58) left memory out, so a lost laptop meant a lost memory. The owner also asked what happens when other people use the product.

## Decision

1. **The laptop's plain Markdown file stays the original.** The backup is only for restoring. Nothing reads memory from the repo during a conversation.
2. **Sealed before it touches the repo folder**: AES-256-GCM, one file per scope, as text. The private repo, its host and any agent that reads the repo see only which scopes exist, their size and when they changed.
3. **Not git-crypt.** It needs another program on Windows, its filters fail open (a clone without the filter commits plain text), and one missed attribute line publishes a file. Here plain text is never written into the repo.
4. **Node does the encryption.** Python has no cipher built in and we add no dependency. OpenClaw already brings Node, whose `crypto` is OpenSSL. We write no cipher ourselves.
5. **One key per owner**, made on their computer, 256 bits, with a check for typing mistakes. It is never printed, sent or put on a command line, and may not lie in the repo or backup folder. A second copy goes into the owner's password manager; we cannot recover it.
6. **A backup that cannot be opened is not a success.** Each one is opened and compared after writing. A memory that is missing, empty or begun again (its log does not continue the old one) does not replace the last good copy, here or in the repo, unless the owner says so.

## For other people later

Nothing here names an owner: the files, scopes, repo and key come from settings, so each person has their own computer, repo and key, and we hold none of them. Not decided: accounts, a service we would host, or a backup place for people without GitHub. Those are product questions for when a second person really wants it.

## Consequences

- Without the second copy of the key the backup is worthless after losing the laptop. `secretary memory-key check` proves the copy is right.
- Something the owner asks to forget is still in older sealed versions in git.
- An agent that can read any file on the laptop can read the key there, as it can read the facts file itself. The seal protects what left the laptop.
- At most the time since the last backup is lost, normally under a day.
