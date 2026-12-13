# AGENTS.md — working in this repo (for AI agents and humans)

- This repo is **code and design only**. Never commit registry data, task
  records, memory contents, databases (`*.sqlite3`), logs, secrets, or local
  machine paths. Use placeholders.
- `tests/test_mst.py` is the acceptance contract. Never modify a test to make
  a failure disappear; fix the implementation or explain why the contract
  itself is wrong in the PR.
- Stored Tool artifacts are data. No code path may execute artifact content,
  and no change may add automatic execution.
- Retrieval scores are ranking scores, not probabilities. Do not rename or
  present them as calibrated confidence, and do not claim neural semantic
  embeddings — the embedding is `simulated-lexical-hash-v1`.
- Keep it stdlib-only (Python 3.10+) and network-free unless a change is
  explicitly agreed in an issue first.
- Validation rejects malformed input (naive timestamps, bad UUIDs, nonfinite
  numbers); never silently repair supplied values.
- Run `python3 -m unittest discover -s tests -v` before proposing changes.
