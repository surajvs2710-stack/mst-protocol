#!/usr/bin/env python3
"""Local Advanced MST registry. Python 3.10+, standard library, no network.

Usage: python3 mst.py --root ./state --session CHAT retrieve "task goal"
Stored tools are data: this program never executes artifact content.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import uuid

VERSION = "1.0.0"
DIMENSIONS = 128
DEFAULT_DECAY = 0.05
KINDS = ("memory", "skill", "tool")
TOOL_TYPES = {"code snippet", "template", "checklist", "automation script", "config"}
SYNONYMS = {
    "retrieval": "retrieve", "retrieving": "retrieve", "reuse": "retrieve",
    "reusing": "retrieve", "recall": "retrieve", "memories": "memory",
    "skills": "skill", "tools": "tool", "artifacts": "artifact",
    "activated": "activate", "activation": "activate", "enable": "activate",
    "procedures": "procedure", "versioned": "version", "versioning": "version",
    "validation": "validate", "verified": "validate", "verify": "validate",
}
STOP_WORDS = {"a", "an", "and", "are", "for", "in", "is", "of", "on", "the", "to", "with"}


def utcnow():
    return datetime.now(timezone.utc)


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be an ISO 8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamp must be valid ISO 8601") from exc
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def text(value):
    if isinstance(value, dict):
        return " ".join(text(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return " ".join(text(v) for v in value)
    return str(value)


def tokens(value):
    return [SYNONYMS.get(t, t) for t in re.findall(r"[a-z0-9]+", text(value).casefold()) if t not in STOP_WORDS]


def normalize(value):
    return " ".join(tokens(value))


def embedding(value):
    vector = [0.0] * DIMENSIONS
    for token, count in Counter(tokens(value)).items():
        index = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big") % DIMENSIONS
        vector[index] += count
    length = math.sqrt(sum(v * v for v in vector))
    if length:
        vector = [v / length for v in vector]
    return {"kind": "simulated-lexical-hash-v1", "dimensions": DIMENSIONS, "vector": vector}


def cosine(left, right):
    return min(1.0, max(0.0, sum(a * b for a, b in zip(left, right))))


def freshness_score(similarity, age_days, decay=DEFAULT_DECAY):
    if not all(math.isfinite(v) for v in (similarity, age_days, decay)):
        raise ValueError("score inputs must be finite")
    if not 0 <= similarity <= 1 or decay < 0:
        raise ValueError("similarity must be 0..1 and decay must be nonnegative")
    return similarity * math.exp(-decay * max(0, age_days))


def semver(value):
    if not isinstance(value, str) or not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", value):
        raise ValueError("skill version must be literal major.minor.patch semver")
    return tuple(int(x) for x in value.split("."))


def require(obj, names, section):
    if not isinstance(obj, dict):
        raise ValueError(f"{section} must be an object")
    for name in names:
        if name not in obj or obj[name] is None or obj[name] == "" or obj[name] == []:
            raise ValueError(f"{section}.{name} is required and cannot be empty")


def validate_bundle(bundle):
    data = deepcopy(bundle)
    require(data, KINDS, "bundle")
    memory, skill, tool = (data[k] for k in KINDS)
    if not isinstance(memory, dict):
        raise ValueError("memory must be an object")
    memory.setdefault("task_id", str(uuid.uuid4()))
    memory.setdefault("timestamp", utcnow().isoformat())
    require(memory, ("task_id", "goal", "context", "approach", "outcome", "pitfalls", "timestamp"), "memory")
    try:
        parsed = uuid.UUID(memory["task_id"])
        if str(parsed) != memory["task_id"]:
            raise ValueError("task_id must be a canonical UUID without normalization")
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("memory.task_id must be a canonical UUID") from exc
    timestamp(memory["timestamp"])
    require(memory["context"], ("domain", "tools", "constraints"), "memory.context")
    require(memory["outcome"], ("status", "result"), "memory.outcome")
    if str(memory["outcome"]["result"]).startswith("DRAFT:"):
        raise ValueError("draft placeholder: complete the bundle before recording")
    if memory["outcome"]["status"] not in {"success", "failure", "partial"}:
        raise ValueError("outcome.status must be success, failure or partial")
    require(skill, ("skill_id", "version", "prerequisites", "steps", "success_criteria", "time_complexity"), "skill")
    semver(skill["version"])
    if skill["skill_id"] == "replace-skill-id":
        raise ValueError("draft placeholder: supply an actual skill")
    if skill.get("deprecation_date"):
        try:
            datetime.strptime(skill["deprecation_date"], "%Y-%m-%d")
        except (TypeError, ValueError) as exc:
            raise ValueError("deprecation_date must be YYYY-MM-DD") from exc
    require(tool, ("tool_id", "type", "content", "usage", "dependencies"), "tool")
    if tool["type"] not in TOOL_TYPES:
        raise ValueError("unsupported tool type")
    for obj, key in ((skill, "skill_id"), (tool, "tool_id")):
        if not isinstance(obj[key], str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", obj[key]):
            raise ValueError(f"{key} must be a lowercase hyphenated slug")
    for obj, fields in ((memory, ("approach", "pitfalls")),
                        (skill, ("prerequisites", "steps", "success_criteria")),
                        (tool, ("dependencies",))):
        for field in fields:
            if not isinstance(obj[field], list) or not all(isinstance(v, str) and v for v in obj[field]):
                raise ValueError(f"{field} must be a nonempty list of strings")
    if not isinstance(memory["goal"], str) or not isinstance(tool["content"], str):
        raise ValueError("goal and tool content must be strings")
    # Deterministic simulation is explicit; never silently accept an incompatible vector.
    if "embedding" in memory:
        supplied = memory["embedding"]
        if (not isinstance(supplied, dict) or supplied.get("kind") != "simulated-lexical-hash-v1"
                or supplied.get("dimensions") != DIMENSIONS
                or not isinstance(supplied.get("vector"), list) or len(supplied["vector"]) != DIMENSIONS
                or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in supplied["vector"])):
            raise ValueError("embedding must be a valid simulated-lexical-hash-v1 vector")
    else:
        memory["embedding"] = embedding(memory["goal"] + " " + text(memory["context"]))
    canonical(data)  # Reject NaN or other non-JSON fields before any write.
    return data


class Registry:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "registry.sqlite3"
        self._lock = None
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY, timestamp TEXT NOT NULL, bundle TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS artifacts (
                    kind TEXT NOT NULL, id TEXT NOT NULL, version TEXT NOT NULL,
                    payload TEXT NOT NULL, created_at TEXT NOT NULL, last_used TEXT,
                    PRIMARY KEY(kind,id,version)
                );
                CREATE TABLE IF NOT EXISTS origins (
                    task_id TEXT NOT NULL REFERENCES tasks(task_id),
                    kind TEXT NOT NULL, id TEXT NOT NULL, version TEXT NOT NULL,
                    goal TEXT NOT NULL, context TEXT NOT NULL,
                    PRIMARY KEY(task_id,kind,id,version),
                    FOREIGN KEY(kind,id,version) REFERENCES artifacts(kind,id,version)
                );
                CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, decay REAL NOT NULL);
            """)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def decay_lambda(self, session="default"):
        with self.connect() as db:
            row = db.execute("SELECT decay FROM sessions WHERE id=?", (session,)).fetchone()
        return row[0] if row else DEFAULT_DECAY

    def set_decay(self, value, session="default"):
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError("decay lambda must be a finite nonnegative number")
        if not session or not isinstance(session, str):
            raise ValueError("session must be a nonempty string")
        with self.connect() as db:
            db.execute("INSERT INTO sessions VALUES (?,?) ON CONFLICT(id) DO UPDATE SET decay=excluded.decay", (session, value))
        return {"session": session, "lambda": self.decay_lambda(session)}

    def record(self, bundle):
        data = validate_bundle(bundle)
        memory = data["memory"]
        artifact_ids = []
        stamp = timestamp(memory["timestamp"]).isoformat()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM tasks WHERE task_id=?", (memory["task_id"],)).fetchone():
                raise ValueError("duplicate task_id; history is append-only")
            db.execute("INSERT INTO tasks VALUES (?,?,?)", (memory["task_id"], memory["timestamp"], canonical(data)))
            for kind in KINDS:
                payload = data[kind]
                identifier = payload[{"memory": "task_id", "skill": "skill_id", "tool": "tool_id"}[kind]]
                version = payload["version"] if kind == "skill" else (
                    "1" if kind == "memory" else hashlib.sha256(canonical(payload).encode()).hexdigest())
                encoded = canonical(payload)
                existing = db.execute("SELECT payload FROM artifacts WHERE kind=? AND id=? AND version=?", (kind, identifier, version)).fetchone()
                if existing and existing[0] != encoded:
                    raise ValueError(f"{kind} {identifier} changed: increment its version before recording")
                db.execute("INSERT OR IGNORE INTO artifacts VALUES (?,?,?,?,?,?)", (kind, identifier, version, encoded, stamp, stamp))
                db.execute("UPDATE artifacts SET last_used=MAX(last_used,?) WHERE kind=? AND id=? AND version=?", (stamp, kind, identifier, version))
                db.execute("INSERT INTO origins VALUES (?,?,?,?,?,?)", (memory["task_id"], kind, identifier, version, memory["goal"], canonical(memory["context"])))
                artifact_ids.append({"kind": kind, "id": identifier, "version": version})
            count = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        return {**data, "artifacts": artifact_ids, "task_count": count, "meta_review_due": count % 10 == 0,
                "meta_review": self.review() if count % 10 == 0 else None}

    def audit(self):
        with self.connect() as db:
            rows = db.execute("SELECT kind,id,version,created_at,last_used FROM artifacts ORDER BY kind,id,version").fetchall()
            count = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        artifacts = [dict(row) for row in rows]
        return {"total": len(artifacts), "task_count": count, "artifacts": artifacts, "database": str(self.path)}

    def retrieve(self, query, now=None, session="default", major=None, force=False, threshold=0.6, limit=20):
        if not isinstance(query, str) or not normalize(query):
            raise ValueError("query must contain searchable text")
        if not math.isfinite(threshold) or not 0 <= threshold <= 1 or limit < 1:
            raise ValueError("threshold must be 0..1 and limit must be positive")
        if major is not None and (not isinstance(major, int) or major < 0):
            raise ValueError("major must be a nonnegative integer")
        now = now or utcnow()
        if now.tzinfo is None:
            raise ValueError("now must include a timezone")
        decay = self.decay_lambda(session)
        if force:
            return {"query": query, "artifacts": [], "decision": "research new", "confidence": 0.0,
                    "forced": True, "lambda": decay, "embedding_kind": "simulated-lexical-hash-v1"}
        query_tokens = set(tokens(query))
        query_vector = embedding(query)["vector"]
        with self.connect() as db:
            rows = db.execute("SELECT a.*,o.goal,o.context FROM artifacts a JOIN origins o USING(kind,id,version)").fetchall()
        candidates = {}
        for row in rows:
            payload = json.loads(row["payload"])
            if row["kind"] == "skill":
                if major is not None and semver(payload["version"])[0] != major:
                    continue
                if payload.get("deprecation_date") and now.date().isoformat() >= payload["deprecation_date"]:
                    continue
            goal = row["goal"]
            context = json.loads(row["context"])
            identifier_match = normalize(row["id"]) == normalize(query)
            exact = normalize(goal) == normalize(query) or normalize(text(context)) == normalize(query) or identifier_match
            phrases = [goal, text(context)]
            if row["kind"] != "memory":
                # Do not let large source-code content swamp the originating task context.
                phrases.extend([row["id"], text({k: v for k, v in payload.items() if k != "content"})])
            similarity = max(cosine(query_vector, embedding(phrase)["vector"]) for phrase in phrases)
            lexical_overlap = any(query_tokens.intersection(tokens(phrase)) for phrase in phrases)
            if not lexical_overlap and not exact:
                continue  # Hash collisions alone are not evidence of context relevance.
            similarity = 1.0 if exact else similarity
            age = max(0.0, (now.astimezone(timezone.utc) - timestamp(row["created_at"])).total_seconds() / 86400)
            score = freshness_score(similarity, age, decay)
            if not exact and score < threshold:
                continue
            candidate = {"kind": row["kind"], "id": row["id"], "version": row["version"],
                         "similarity": similarity, "age_days": age, "score": score, "confidence": score,
                         "exact_match": exact, "last_used": row["last_used"], "created_at": row["created_at"],
                         "payload": payload}
            key = (row["kind"], row["id"], row["version"])
            prior = candidates.get(key)
            if prior is None or (exact, score) > (prior["exact_match"], prior["score"]):
                candidates[key] = candidate
        # Versions are selected only after compatibility, relevance and deprecation filters.
        best_skills = {}
        for candidate in candidates.values():
            if candidate["kind"] == "skill":
                prior = best_skills.get(candidate["id"])
                if prior is None or semver(candidate["version"]) > semver(prior["version"]):
                    best_skills[candidate["id"]] = candidate
        selected = [c for c in candidates.values() if c["kind"] != "skill" or best_skills[c["id"]] is c]
        selected.sort(key=lambda c: (c["exact_match"], c["score"], c["created_at"]), reverse=True)
        eligible_total = len(selected)
        selected = selected[:limit]
        # Retrieval is read-only. A verified completion record updates last_used.
        kinds = {c["kind"] for c in selected}
        decision = "reuse" if set(KINDS).issubset(kinds) else ("adapt" if selected else "research new")
        return {"query": query, "artifacts": selected, "decision": decision,
                "confidence": max((c["score"] for c in selected), default=0.0), "lambda": decay,
                "embedding_kind": "simulated-lexical-hash-v1", "confidence_is_probability": False,
                "returned": len(selected), "eligible_total": eligible_total, "has_more": eligible_total > len(selected),
                "verification_required": True,
                "freshness_note": "Reuse methods, but recheck current facts and live external state."}

    def review(self):
        with self.connect() as db:
            rows = db.execute("SELECT bundle FROM tasks ORDER BY timestamp DESC LIMIT 10").fetchall()
            total = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        pitfalls = Counter()
        domains = Counter()
        for row in rows:
            memory = json.loads(row[0])["memory"]
            pitfalls.update(memory["pitfalls"])
            domain = memory["context"]["domain"]
            domains.update(domain if isinstance(domain, list) else [str(domain)])
        proposals = [f"Review repeated pitfall ({count} tasks): {pitfall}" for pitfall, count in pitfalls.most_common() if count > 1]
        if rows and not proposals:
            proposals = ["Review the latest verified outcomes before generalizing a skill; no repeated pitfall found."]
        return {"task_count": total, "tasks_reviewed": len(rows), "meta_review_due": bool(total and total % 10 == 0),
                "domains": dict(domains), "proposals": proposals, "automatic_changes": False}


def template(goal):
    return {
        "memory": {"task_id": str(uuid.uuid4()), "goal": goal,
                   "context": {"domain": ["SET_DOMAIN"], "tools": ["SET_TOOLS"], "constraints": ["no-secrets"]},
                   "approach": ["REPLACE_WITH_ACTUAL_STEPS"],
                   "outcome": {"status": "partial", "result": "DRAFT: replace with verified result before recording"},
                   "pitfalls": ["Do not record unverified success"], "timestamp": utcnow().isoformat()},
        "skill": {"skill_id": "replace-skill-id", "version": "1.0.0", "prerequisites": ["REPLACE"],
                  "steps": ["REPLACE: atomic action; expected output"], "success_criteria": ["REPLACE"],
                  "time_complexity": "REPLACE"},
        "tool": {"tool_id": "replace-tool-id", "type": "checklist", "content": "REPLACE_WITH_ACTUAL_REUSABLE_ASSET",
                 "usage": "REPLACE", "dependencies": ["REPLACE"]},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent / "state")
    parser.add_argument("--session", default=os.environ.get("MST_SESSION_ID", "default"))
    parser.add_argument("--version", action="version", version=VERSION)
    subs = parser.add_subparsers(dest="command", required=True)
    for command in ("init", "audit", "review"):
        subs.add_parser(command)
    subs.add_parser("record").add_argument("file", type=Path)
    subs.add_parser("decay").add_argument("value", type=float)
    subs.add_parser("template").add_argument("goal")
    for command in ("retrieve", "execute", "force-research"):
        sub = subs.add_parser(command)
        sub.add_argument("query")
        sub.add_argument("--major", type=int)
        sub.add_argument("--threshold", type=float, default=0.6)
        sub.add_argument("--limit", type=int, default=20)
    args = parser.parse_args(argv)
    try:
        registry = Registry(args.root)
        if args.command == "record":
            result = registry.record(json.loads(args.file.read_text(encoding="utf-8")))
        elif args.command in {"retrieve", "execute", "force-research"}:
            result = registry.retrieve(args.query, session=args.session, major=args.major,
                                       threshold=args.threshold, limit=args.limit, force=args.command == "force-research")
        elif args.command == "decay":
            result = registry.set_decay(args.value, session=args.session)
        elif args.command == "review":
            result = registry.review()
        elif args.command == "template":
            result = template(args.goal)
        else:
            result = registry.audit()
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
