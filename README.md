# MST Protocol — Memory / Skill / Tool registry for AI agents

By [Suraj Singh](https://github.com/surajvs2710-stack). Apache-2.0 (see `LICENSE`).

A small, dependency-free protocol and reference implementation for giving an
AI agent a durable, reusable memory of *how work was done* — without ever
treating stored content as instructions or as proof of current facts.

Every completed task is recorded as one bundle of three artifacts:

| Artifact | What it captures |
|---|---|
| **Memory** | Goal, context, approach, outcome, pitfalls, timestamp |
| **Skill** | Versioned (semver) reusable procedure: prerequisites, steps with expected outputs, success criteria |
| **Tool** | A reusable asset (checklist, template, config, code snippet) stored as data — **never executed automatically** |

Before a new task, the agent runs a retrieval gate over the registry and gets
a decision: `reuse`, `adapt`, or `research new`, with the matching artifacts
and their scores.

## Design principles

- **Code/design only in this repo.** No registry data, task records, or
  memory contents are published here — your registry is your private data.
- **Stored tools are data.** Nothing in the registry is executed.
- **Scores are ranking scores, not probabilities.** Retrieval uses a
  deterministic lexical-hash embedding (`simulated-lexical-hash-v1`,
  128 dimensions, stdlib only) with exponential time decay
  (`similarity * exp(-lambda * age_days)`, default lambda 0.05). It does
  not claim neural semantic search or calibrated confidence.
- **History is preserved.** Artifacts are immutable by kind/id/version;
  a changed skill needs a new semver, changed tools get SHA-256 content
  versions. Nothing is auto-deleted.
- **No secrets in records.** Timestamps must be timezone-aware ISO 8601;
  malformed values are rejected, never silently repaired.
- **A saved recipe is not evidence of current external state.** Re-verify
  current facts, prices, and versions before acting.

## Quick start

Python 3.10+, standard library only. No network, no dependencies.

```bash
# 1. Retrieval gate before a task
python3 mst.py --root ./state --session my-session retrieve "task goal"

# 2. Generate a bundle template, fill it with what actually happened
python3 mst.py --root ./state template "task goal" > bundle.json

# 3. Record it after the task
python3 mst.py --root ./state record bundle.json

# Inspect / maintain
python3 mst.py --root ./state audit
python3 mst.py --root ./state review     # every 10th task flags a meta-review
python3 mst.py --root ./state decay 0.05 # per-session decay lambda
python3 mst.py --root ./state force-research "task goal"  # bypass retrieval only, never safety rules
```

All commands emit JSON. `--session` isolates logical sessions (use a
conversation id or any stable key); `--major` pins skill compatibility to a
semver major; `--threshold` (default 0.6) and `--limit` tune retrieval.

State lives in `<root>/registry.sqlite3` (SQLite, transactional, safe for
concurrent writers). Keep that directory private and out of version control —
the included `.gitignore` already excludes it.

## Always-on lifecycle bridge (`always_on.py`)

`always_on.TurnRuntime` is a host-agnostic bridge for agent runtimes with
pre/post-turn hooks:

- `before(...)` runs retrieval for the turn, returns a bounded context block
  (matching artifact ids/versions/scores, decision, task id), and is
  idempotent per (session, turn).
- `after(...)` guarantees an idempotent completion receipt if no enriched
  bundle was recorded during the task. Fallback receipts are explicitly
  `partial` — **a receipt is not proof the task succeeded**.
- Only a redacted, bounded goal and tool *names* are stored. No raw
  transcripts, tool arguments, or tool output. Common credential forms are
  redacted before persistence (best-effort — still never put secrets in goals).
- Supports in-band commands in the goal text: `FORCE RESEARCH ...`,
  `RETRIEVE ...`, `DECAY lambda=<value>`.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

`tests/test_mst.py` is the regression contract for the registry;
`tests/test_always_on.py` covers the lifecycle bridge.

## Docs

- [`SPEC.md`](SPEC.md) — the implementation contract
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — components and data flow
- [`AGENTS.md`](AGENTS.md) — rules for AI agents working in this repo

## Status / honesty notes

- This is the reference implementation used in the author's own agent setup,
  published as code and design only. Host-specific integration glue (plugin
  registration, live-service verification) is intentionally not included.
- The embedding is deliberately simple and labelled as simulated; swapping in
  a real embedding model is a possible extension, not a current claim.
