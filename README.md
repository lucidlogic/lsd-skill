# lsd

A Claude Code skill that helps you decide something open. It interviews you, then runs a four-round loop on your own Claude Code that mutates and judges ideas, and gives you up to 3 ideas, each with its smallest test.

## Install

```
/plugin marketplace add lucidlogic/lsd-skill
/plugin install lsd@lsd-skill
```

Claude Code only: tested in the terminal; the VS Code and JetBrains extensions are best effort.

## Needs

Claude Code, signed in, on macOS or Linux, and `python3` 3.9+ (on macOS it comes with the Xcode Command Line Tools, which git also uses). Nothing else to install.

## Use

Type `/lsd` (it shows as `/lsd:lsd` if another skill is named lsd) and describe your decision.

## Cost and time

About 5–7 minutes and 220,000–320,000 tokens per run (about $2.40–3.20 at API prices, measured on `claude-opus-5-5`; a cheaper model costs less, a pricier one more). On a Claude plan a run counts against your usage limits, and Pro's are the tightest. With an API key or cloud provider it is billed per token. Each run prints its calls, tokens and API-price figure.

## Where files go

Briefs and runs live under `~/.lsd/ideas/<name>/` (set `LSD_HOME` to use another folder). Each run writes `ideas/<name>/<n>/final.md` and `calls.jsonl` logs.

## Privacy

The skill runs a small Python program from the plugin folder through `sh`, and it writes each run under `~/.lsd` (or `LSD_HOME`). A run makes about 30 `claude -p` calls through your own Claude Code, which send the brief and the loop's prompts to your model provider under your existing terms with it. Nothing else is fetched, and there is no telemetry.

## Upgrading from 0.1

`~/.lsd/venv` is no longer used and can be deleted. Briefs are now `brief.json`: rewrite an old `brief.yaml` as JSON, or ask /lsd to redo the brief.

## Source

Copied from a private research repo at 857b39d. MIT licence.
