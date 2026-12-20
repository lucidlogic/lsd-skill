# lsd

**Make your agent trip.** Ask an agent for ideas and its first answers are the average of everything it has read. `/lsd` makes it write that average down first, then spends four rounds tripping away from it, and a sober judge hands back only the ideas that still meet your goals.

You get up to 3 ideas for a decision you haven't made yet, each with the smallest test that would show it works. It's a Claude Code skill and runs on your own Claude Code (no API key needed).

```
/plugin marketplace add lucidlogic/lsd-skill
/plugin install lsd@lsd-skill
```

Then type `/lsd` and describe your decision. (It shows as `/lsd:lsd` if another skill is named lsd.)

## Trip report: an example run

The brief, made up for testing: *get the first 1,000 copies of my self-published card game, a 30-minute co-op game about a night-shift bakery, into players' hands within six months, with 50 reviews from strangers. Under $5,000, no exclusive deals, at most 10 hours a week.*

| The average: what it wrote down first | After the trip: the 3 ideas it came back with |
|---|---|
| Stock it in local game stores on consignment, with demo nights | **Sell it only on overnight ferries.** Groups of 2 to 4 sit in the lounge for 8 to 14 hours, and one retail listing can cover 4 to 8 routes. |
| Post a designer diary and a giveaway on BoardGameGeek | **Never sell it on its own:** make it a tick-box add-on in specialty-coffee subscriptions, a product built around staying awake. |
| Sell it from your own web store plus an Amazon listing | **Make it the weekly prize for pub-quiz companies.** It costs them less than the usual bar tab, and last week's winners earn a bonus point for reporting how their game went. |

Every idea comes with its smallest test. The ferry one:

> Email the onboard retail or buying manager at 4 overnight ferry operators. Offer one route a free lounge copy with a shift log plus 24 copies at wholesale on sale-or-return for 6 weeks. Success means one operator agrees, that route sells at least 20 copies, and the log has at least 15 handwritten entries from passengers.

That run took 7 minutes and 29 calls on Claude Code, about $3 at API prices.

## Set and setting: the interview

The brief steers every round, so `/lsd` interviews you first. It asks what you're deciding, what success looks like, what's ruled out, what you'd rather avoid, your current favourite and what you've already tried. If you like, it also asks for one idea in your field you admire and one you find generic. Your answers become a short brief, and every round steers away from what you'd rather avoid, what you've tried and the idea you call generic.

## The trip: how it works

1. **Come-up.** The first call writes down the average, the obvious list: the answers a competent team would list first.
2. **Peak.** Four rounds, each making 12 new ideas with mutations such as *flip who pays*, *borrow a mechanism from an unrelated field*, *push a number to 100×*, *impose an absurd constraint*, *design it for one odd person* or *start from the worst idea and find the good one inside it*.
3. **The sober judge.** Every round, a judge scores each idea on how far it sits from the obvious list, whether it meets your goals, and whether it's still good. The best 6 go on to the next round, at most 2 per mechanism, and the bar rises as the rounds go.
4. **Comedown.** Up to 3 ideas come back down to earth, each with its smallest test.

## Dose: cost and time

About 5–7 minutes and 220,000–320,000 tokens per run (about $2.40–3.20 at API prices, measured on `claude-opus-5-5`; a cheaper model costs less, a pricier one more). On a Claude plan a run counts against your usage limits, and Pro's are the tightest. With an API key or cloud provider it is billed per token. Each run prints its calls, tokens and API-price figure.

## Needs

Claude Code, signed in, on macOS or Linux, and `python3` 3.9+ (on macOS it comes with the Xcode Command Line Tools, which git also uses). Nothing else to install. Tested in the terminal; the VS Code and JetBrains extensions are best effort.

## Where files go

Briefs and runs live under `~/.lsd/ideas/<name>/` (set `LSD_HOME` to use another folder). Each run writes `ideas/<name>/<n>/final.md` and `calls.jsonl` logs.

## Privacy

The skill runs a small Python program from the plugin folder through `sh`, and it writes each run under `~/.lsd` (or `LSD_HOME`). A run makes about 30 `claude -p` calls through your own Claude Code, which send the brief and the loop's prompts to your model provider under your existing terms with it. Nothing else is fetched, and there is no telemetry.

## Upgrading from 0.1

`~/.lsd/venv` is no longer used and can be deleted. Briefs are now `brief.json`: rewrite an old `brief.yaml` as JSON, or ask `/lsd` to redo the brief.

## Licence

MIT.
