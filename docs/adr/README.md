# Architecture decision records

Short records of decisions that shaped this project: the context, what was decided, and what it costs. A new decision gets the next number; a reversed decision is marked **Superseded** and links to its replacement, never deleted.

| # | Decision | Status |
| --- | --- | --- |
| [0001](0001-openclaw-as-the-window.md) | Use OpenClaw as the single chat window | Accepted |
| [0002](0002-self-build-only-three-things.md) | Self-build only three things; built-ins must pass a real test first | Accepted (refined by 0014) |
| [0003](0003-unknown-quota-never-dispatches.md) | Unknown quota never means "go" | Accepted (narrowed by 0010) |
| [0004](0004-public-code-private-data.md) | Public code repo, private data repo | Accepted |
| [0005](0005-cross-model-review.md) | Every change is reviewed by a different model | Accepted |
| [0006](0006-ntfy-for-phone-push.md) | Replace OpenClaw web push with ntfy | Accepted |
| [0007](0007-cloud-models-for-private.md) | Private chats use cloud subscription models, not local models | Accepted |
| [0008](0008-conversations-are-not-memory.md) | Conversations are not memory; memory has scopes | Accepted |
| [0009](0009-owner-controlled-paid-lane.md) | Paid fallback lane is an owner-only switch with a monthly cap | Accepted |
| [0010](0010-pace-strong-quota.md) | Pace the strong model's quota, keep a reserve for the owner | Accepted |
| [0011](0011-vendors-as-config.md) | Vendors are configuration; subscriptions and APIs are separate | Accepted |
| [0012](0012-own-ui-and-north-star.md) | Own UI over the gateway; one north-star metric | Accepted (metric and order amended by 0013; share metric refined by 0016; UI scope amended by 0017) |
| [0013](0013-reliability-first-and-delivery-metric.md) | Reliability before UI breadth; on-time delivery with evidence is the primary metric | Accepted |
| [0014](0014-vendor-native-first.md) | Use vendor-native agent features first; self-build only the cross-vendor layer | Accepted |
| [0015](0015-digital-agency-guide-as-process-baseline.md) | Japan Digital Agency's AI-driven development guidebook is the process baseline | Accepted |
| [0016](0016-vendor-personal-agents-are-peers.md) | Vendor personal agents are peers; we are the cross-vendor control plane | Accepted |
| [0017](0017-zero-based-2027-strategy.md) | Zero-based 2027 strategy: evidence-backed work across vendors within subscription limits | Accepted |
| [0018](0018-boss-layer-above-orca.md) | Be the owner's boss layer above Orca, not a rebuild of it | Accepted |
