---
name: lsd
description: Use when someone asks lsd (or types /lsd) for ideas, directions or options on an open decision of their own.
---

# lsd: ideas for an open decision

This plugin's `ideate` command runs the four-round loop (method C) on a brief and returns up to 3 ideas, each with
its smallest test. It runs on the person's own Claude Code with no key. One run takes about 5–7 minutes and
220,000–320,000 tokens.

## 1. Interview

The brief steers every round, so each field holds only what the person said. Ask, in one message, for whatever
their request has not already answered:

- **The decision**: what they must decide, who decides, and by when (`intent`, `team`, `work_type`,
  `decision_date`, an ISO date).
- **Success**: 1 to 3 outcomes, in their words (`must_achieve`). Budget, team size and time limits are
  constraints: they go in `hard_exclusions` or `context`, so all three `must_achieve` slots stay for outcomes.
- **Fences**: what is ruled out, and what they would rather avoid (`hard_exclusions`, `soft_avoidances`).
- **On the table**: their current favourite, and anything tried with why it was set aside (`front_runner`,
  `tried`). The loop pushes away from these, so they buy the most novelty per word. Also any ideas of their own
  they want explored (`seeds`).
- **Taste**, optional: one idea in their field they admire as distinctive, one they find generic
  (`reference_unique`, `reference_generic`).

`intent`, `must_achieve` and `decision_date` come from the person: ask again until you have them. If they ask you
to guess, draft those three in one line each from what they said, and use the draft once they confirm it. Every
other field they leave unanswered stays empty, and the prompts then read "none supplied".

## 2. Write the brief

Write `~/.lsd/ideas/<name>/brief.json` (`$LSD_HOME/ideas/<name>/brief.json` when `LSD_HOME` is set), where
`<name>` is a short lowercase slug such as `retainer-clients`. Show the person the brief in a few lines. Then run
`LSD_MODEL=<your exact model ID> sh "${CLAUDE_PLUGIN_ROOT}/scripts/lsd-ideas" check`, putting your own exact
model ID in place of `<your exact model ID>`. If it exits 2, use the exit table in step 3. Its `billing:` line says
what to ask:

- `billing: plan (...)`: the run takes about 5–7 minutes and 220,000–320,000 tokens, counted against the plan's usage
  limits. Pro has the tightest limits, and a run can reach them. With extra usage turned on, usage past the limit is billed.
- `billing: per-token (...)`: the run is billed in real money, about $2.40–3.20.

These figures were measured on `claude-opus-5-5`: say so, and that the cost scales with the model on `check`'s
`model:` line, so a pricier model costs more and a cheaper one less.

Run once they have said yes to that. On `billing: plan`, a yes given earlier counts: still tell them the plan
line, then run without asking again. On `billing: per-token` it does not: after `check`, state the real-money cost
and ask for a yes, even if they already said to just run it.

```json
{
  "id": "<name>",
  "team": "",
  "work_type": "",
  "decision_date": "YYYY-MM-DD",
  "intent": "",
  "must_achieve": [],
  "hard_exclusions": [],
  "soft_avoidances": [],
  "context": "",
  "front_runner": "",
  "tried": [],
  "reference_unique": "",
  "reference_generic": "",
  "seeds": []
}
```

`id` is required and must equal the folder name (`^[a-z0-9][a-z0-9-]{0,47}$`). `must_achieve` holds 1 to 3
outcomes. `tried` is a list of entries `{"idea": ..., "reason": ...}`: set aside, and why. Leave an unanswered list empty and a string `""`.

## 3. Run

Run `LSD_MODEL=<your exact model ID> sh "${CLAUDE_PLUGIN_ROOT}/scripts/lsd-ideas" ideate "<that brief path>"` with
`run_in_background`, since a run outlasts the 10-minute foreground limit. Wait for the completion notification.

| Exit | Meaning | Next |
|---|---|---|
| 0 | Done | Present (step 4) |
| 1 | Ended without ideas: an unusable reply, a Claude Code error such as a usage limit, or no candidate passed the finalist gate | Report the reason (for a usage limit, Claude's reset time), the usage (repeat `usage unknown for N calls` if it ends the line) and the folder it printed (on `billing: plan`, the dollar figure is only the API-price equivalent: the run used plan usage, not money); a rerun uses more of their Claude usage, so ask first |
| 2, `can't use it as a brief` | The brief is missing, unreadable, not valid JSON, or has an invalid field; nothing used | Fix what it names and rerun |
| 2, `can't find the claude command` | lsd needs Claude Code's `claude` command on PATH | Tell them to run Claude Code in a terminal (an IDE extension may not put `claude` on PATH) |
| 2, `not signed in` | Claude Code is not signed in | Tell them to run `/login`, then rerun |
| 2, `can't read Claude Code's sign-in status` | `claude auth status` failed | Report the first output line it quotes; have them run `claude auth status` (or `/login`), then rerun |
| 2, python3 | `lsd needs python3 3.9 or newer` | On macOS, `xcode-select --install`; otherwise install Python 3.9+ |
| 2, `can't write runs there` | lsd can't write its runs folder; nothing used | Tell them to set `LSD_HOME` to a folder they can write to, exported before starting Claude Code, and restart it |
| 130 | Interrupted by Ctrl-C or stopped | Report the usage (repeat `usage unknown for N calls` if shown; on `billing: plan`, the dollars are only the API-price equivalent) and folder it printed |

## 4. Present

Read the `final.md` path the run printed (`$LSD_HOME/ideas/<name>/<n>/final.md`). For each idea give its title, the
idea in 2 to 3 plain sentences in the person's own terms, and its smallest test. End with the time, calls and usage from
the run's last line (repeat its `usage unknown for N calls` note if present), and the path to the full text. When `check` said `billing: plan`, say the dollar figure is only the API-price equivalent: the run used plan usage, not money.
