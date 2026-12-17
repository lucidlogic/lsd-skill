# lsd

A Claude Code skill that helps you decide something open. It interviews you, then runs a four-round loop on OpenAI that mutates and judges ideas, and gives you up to 3 ideas, each with its smallest test.

## Install

```
/plugin marketplace add lucidlogic/lsd-skill
/plugin install lsd@lsd-skill
```

Claude Code only: claude.ai and the Claude API sandbox block the outbound calls.

## Prerequisites

- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- An OpenAI API key in `OPENAI_API_KEY`, exported in the shell you start Claude Code from (or your shell profile). Restart Claude Code after setting it.

Plugin settings can't supply the key, because Claude Code doesn't pass plugin options to the Bash tool. Never paste the key into the conversation.

The first run builds a Python environment under `~/.lsd/venv` (uv downloads dependencies once).

## Use

Type `/lsd` (it shows as `/lsd:lsd` if another skill is named lsd) and describe your decision.

## Cost and time

About $1.70–3 and 7–12 minutes per run, measured over four runs on OpenAI `gpt-5.5-2026-04-23` at high reasoning effort; the last, through the installed plugin, cost $2.83 and took 12 minutes. Each run prints its spend.

## Where files go

Briefs and runs live under `~/.lsd/ideas/<name>/` (set `LSD_HOME` to use another folder). Each run writes `ideas/<name>/<n>/final.md` and `calls.jsonl` logs.

## Privacy

The plugin sends your brief and the loop's prompts only to OpenAI. There is no telemetry. Every request is sent with `store=False`. OpenAI's [data controls page](https://developers.openai.com/api/docs/guides/your-data) says "Except as noted below, the Responses API has a 30 day Application State retention period by default, or when the `store` parameter is set to `true`." It also says abuse monitoring logs are "retained for up to 30 days". Read that page for the full terms.

## Source

Copied from a private research repo at 857b39d. MIT licence.
