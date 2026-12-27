# 0035. "Better than every product" is a claim we test, not a slogan

- Status: Accepted (2026-12-27; team decision under the owner's 48-hour rule)
- Builds on: [0021](0021-compare-windows-on-chat-research-and-use.md) (measured comparisons, small samples as bounds), [0017](0017-zero-based-2027-strategy.md) (OpenClaw stays the base)
- Proof and numbers: [docs/proofs/market-scoreboard.md](../proofs/market-scoreboard.md)

## Context

The owner, 2026-12-27: 「我只想要我的產品超越所有市面產品並全能」. The question before that was whether to build a "harness". An agent harness of our own would repeat what OpenClaw does and close none of the gaps below. What is missing is a way to know where we are behind.

The market also moved while we looked away: on 2026-12-18 we wrote that Claude Duet was US-only behind a waitlist. It has been open in Taiwan, without a waitlist, since 2026-12-10. Muse opened in Taiwan the same day.

## Decision

1. **One list of what a person can do**, `evals/market/matrix.toml`: for us and for ChatGPT, Claude, Gemini and Muse, as somebody in Taiwan can use them, each entry with a source and the day somebody looked.
2. **The scoreboard may only err against us.** Our own code counts when it runs for the owner, not when its tests pass. "Their page does not say so" is at most "probably ahead". A press report cannot give us a win. After 31 days, or when our code behind an item changes on the day of the check or later, wins and ties stop counting until somebody looks again; losses stay.
3. **"Better at it" needs counted trials**: the same task to both, judged without the names. A vendor's command line may stand in for its app only to show that we lose.
4. **The claim is proven only when no cell is lost or unknown**, and we are ahead of each product at least once in something it cannot do. Until then we do not say it.
5. **What we lose is the backlog**, the items with the most products ahead of us first.
6. It runs on every pull request, on `main` and every Monday, without a model. Trials with real models cost allowance, so they run on the laptop, paced, and are a separate piece of work.

## Consequences

- First reading (2026-12-27): 2 wins, 4 probable wins, no ties, 39 losses, 59 unknown, out of 104. Where we are ahead is where one vendor cannot go: carrying on at another vendor, choosing by remaining allowance.
- Being ahead of everything at once is unlikely to be provable. Where the answer comes from the same model, we can expect to equal the vendor, not to beat it (proof, section 4).
- Booking, buying and calling are on the list as losses. [0016](0016-vendor-personal-agents-are-peers.md) leaves them to the vendors, which does not fit "can do everything". The owner decided on 2026-12-27: the other gaps first, look at these three again in March 2027. Until then they stay losses.
- Many of the unknown cells are items whose code changed the day they were checked. They come back when somebody looks at them again on the laptop.
- The list has to be kept up: about 100 cells, looked at monthly.
- The first four are those with the most to offer one person in Taiwan. The owner counts agent harnesses (Hermes, Orca and others) among "every product" too (2026-12-27) and will say when to compare them. Until they, Grok and Copilot have a column, the claim is about these four only, whatever the scoreboard says.
- Limits of the sources: vendor pages describe, they do not prove. Some were read through a summarising reader or a stored copy, and OpenAI's memory help page could not be opened, so ChatGPT's memory rests on a press report.
