---
name: lsd
description: Use when someone asks lsd (or types /lsd) for ideas, directions or options on an open decision of their own.
---

# lsd: ideas for an open decision

`lsd-ideas ideate` runs the four-round loop (method C) on a brief and returns up to 3 ideas, each with its smallest
test. One run costs about $3 and takes about 10 minutes on OpenAI.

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

Write `~/.lsd/ideas/<name>/brief.yaml` (`$LSD_HOME/ideas/<name>/brief.yaml` when `LSD_HOME` is set), where
`<name>` is a short lowercase slug such as `retainer-clients`. Show the person the brief in a few lines. Run once
they have said yes to spending about $3 and 10 minutes; a yes given earlier in the conversation counts.

```yaml
id: <name>               # required; must equal the folder name; ^[a-z0-9][a-z0-9-]{0,47}$
team: ""                 # who is deciding
work_type: ""            # kind of work
decision_date: YYYY-MM-DD  # ISO date
intent: ""               # the decision, in one or two sentences
must_achieve: []         # 1 to 3 outcomes, in their words
hard_exclusions: []      # ruled out
soft_avoidances: []      # would rather avoid
context: ""              # constraints and background
front_runner: ""         # their current favourite
tried: []                # list of {idea: "", reason: ""}, set aside and why
reference_unique: ""     # an idea they admire as distinctive
reference_generic: ""    # an idea they find generic
seeds: []                # their own ideas to explore
```

## 3. Run

Run `lsd-ideas ideate <that brief path>` with `run_in_background`, since a run outlasts the 10-minute foreground
limit. Wait for the completion notification.

| Exit | Meaning | Next |
|---|---|---|
| 0 | Done | Present (step 4) |
| 1 | Ended without ideas: an unusable reply, an API error, or no candidate passed the finalist gate | Report the reason, spend and folder it printed; a rerun costs another ~$3, so ask first |
| 2, brief | The brief is missing, unreadable, not valid YAML, or has an invalid field; nothing spent | Fix what it names and rerun |
| 2, `OPENAI_API_KEY` | `OPENAI_API_KEY is not set: export it before starting Claude Code`, or `OpenAI refused the key` or `refused the call`; nothing spent | Tell them to set `OPENAI_API_KEY` in the shell they start Claude Code from (or their shell profile) and restart Claude Code; never ask for the key in the conversation or print it |
| 2, `LSD_HOME` | Permission denied writing `~/.lsd` (from uv or `lsd-ideas`); nothing spent | Tell them to set `LSD_HOME` to a folder they can write to, exported before starting Claude Code, and restart it |
| 2, uv | uv is not installed (stderr gives `https://docs.astral.sh/uv/getting-started/installation/`); nothing spent | Point them at that link, then rerun |
| 130 | Interrupted by Ctrl-C or stopped | Report the spend and folder it printed |

## 4. Present

Read the `final.md` path the run printed (`$LSD_HOME/ideas/<name>/<n>/final.md`). For each idea give its title, the
idea in 2 to 3 plain sentences in the person's own terms, and its smallest test. End with the spend and time from
the run's last line, and the path to the full text.
