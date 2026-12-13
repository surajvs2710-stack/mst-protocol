# Architecture

## Components

```
            +-------------------+        retrieve (gate)
  agent --->|  always_on.py     |--------------------+
  runtime   |  TurnRuntime      |                    v
            |  before() / after()|            +---------------+
            +-------------------+            |   mst.py      |
                     | receipt / enriched    |   Registry    |
                     +---------------------->|               |
                                             +-------+-------+
                                                     |
                                             <root>/registry.sqlite3
                                             (private, never committed)
```

- **`mst.py`** — the registry and CLI. Stdlib only, no network. Owns bundle
  validation, atomic recording, retrieval, decay, audit, and meta-review.
- **`always_on.py`** — optional lifecycle bridge for runtimes with pre/post
  turn hooks. Adds per-turn idempotence, bounded retrieval context, credential
  redaction, and honest fallback receipts on top of the registry. It keeps its
  own small `always-on.sqlite3` turn ledger next to the registry.
- **Host integration** (plugin registration, hook wiring) belongs to the
  embedding agent runtime and is deliberately not part of this repo.

## Data model

A **bundle** = `{memory, skill, tool}`:

- *Memory*: `task_id` (UUID), `goal`, `context` (domain/tools/constraints),
  `approach[]`, `outcome{status,result}`, `pitfalls[]`, timezone-aware
  `timestamp`. Absent `task_id`/`timestamp` are filled; malformed supplied
  values are rejected.
- *Skill*: `skill_id`, literal semver `version`, `prerequisites[]`,
  `steps[]` (each with expected output), `success_criteria[]`,
  `time_complexity`. Changed content requires a new version; identical
  content reuses the existing artifact.
- *Tool*: `tool_id`, `type` (code snippet / template / checklist /
  automation script / config), `content`, `usage`, `dependencies[]`.
  Versioned by SHA-256 of content. Stored as data, never executed.

Recording is one SQLite transaction: validate first, then insert the task,
its memory artifact, and references to reusable skill/tool artifacts;
`task_count` increases exactly once; duplicate task ids are rejected.
Every 10th task returns `meta_review_due`; `review()` is read-only and only
proposes improvements — it never edits or deletes.

## Retrieval

- Token normalization + a small explicit synonym map, stable hashing into
  128 dimensions (`simulated-lexical-hash-v1`), cosine similarity.
- Score = `similarity * exp(-lambda * age_days)` from creation time
  (default lambda 0.05, per-session adjustable). Exact normalized
  goal/context matches can reactivate old artifacts but report their actual
  decayed score.
- Skills: highest semver among matching, compatible (`--major` pins),
  non-deprecated versions wins. Exact matches sort ahead of recency.
- Decision: `reuse` when memory+skill+tool all match, `adapt` for a partial
  match, otherwise `research new`. Confidence = max actual score; it is a
  ranking score, explicitly `confidence_is_probability: false`.
- Retrieval is read-only; `last_used` updates on verified completion records,
  not on reads.

## Safety boundaries

- No subprocess execution from stored tools; no network calls.
- `force-research` bypasses registry retrieval only — never safety or
  authorization rules.
- The bridge stores no raw transcripts, tool arguments, or tool output;
  goals are redacted (common credential/email forms) and truncated before
  persistence. Redaction is best-effort, not a substitute for keeping
  secrets out of goals.
- Fallback receipts are `partial` by construction: lifecycle completion is
  not task verification.
