"""Regression contract for the local MST protocol (standard library only)."""
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import uuid
from typing import Any

HERE = Path(__file__).resolve().parents[1]
MODULE = HERE / "mst.py"
if MODULE.is_file():
    spec = importlib.util.spec_from_file_location("mst", MODULE)
    assert spec is not None and spec.loader is not None
    mst: Any = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mst)
else:
    mst = None

NOW = datetime(2026, 11, 26, 9, 0, tzinfo=timezone.utc)


def bundle(goal="Activate Advanced MST retrieval protocol", version="1.0.0", stamp=None):
    return {
        "memory": {
            "task_id": str(uuid.uuid4()), "goal": goal,
            "context": {"domain": ["agent-memory"], "tools": ["python3"],
                        "constraints": ["local-only", "no-secrets"]},
            "approach": ["Retrieve related artifacts", "Verify and retain the result"],
            "outcome": {"status": "success", "result": "Contract exercised"},
            "pitfalls": ["Do not treat lexical vectors as neural embeddings"],
            "timestamp": (stamp or NOW).isoformat(),
        },
        "skill": {
            "skill_id": "mst-protocol", "version": version,
            "prerequisites": ["Python 3.10+"],
            "steps": ["Retrieve matches; expect scored results", "Validate reuse; expect evidence"],
            "success_criteria": ["All three artifacts retained"],
            "time_complexity": "O(N * D) retrieval; D=128",
        },
        "tool": {
            "tool_id": "mst-cli", "type": "automation script",
            "content": "print('MST ready')", "usage": "python3 mst.py audit",
            "dependencies": ["Python 3.10+ standard library"],
        },
    }


class MSTContract(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(mst, "MST implementation is missing; build mst.py to satisfy this contract")
        self.tmp = tempfile.TemporaryDirectory(prefix="mst-test-")
        self.addCleanup(self.tmp.cleanup)
        self.registry = mst.Registry(Path(self.tmp.name))

    def record(self, data=None):
        return self.registry.record(data or bundle())

    def test_decay_formula(self):
        self.assertAlmostEqual(mst.freshness_score(0.8, 10, 0.05), 0.4852245277701068)
        self.assertEqual(mst.freshness_score(0.7, -1, 0.05), 0.7)

    def test_invalid_decay_parameters_rejected(self):
        for value in (-0.1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                self.registry.set_decay(value, session="a")

    def test_uuid_timestamp_and_conceptual_embedding_generated(self):
        result = self.record()
        uuid.UUID(result["memory"]["task_id"])
        self.assertEqual(result["memory"]["embedding"]["kind"], "simulated-lexical-hash-v1")
        self.assertEqual(len(result["memory"]["embedding"]["vector"]), 128)
        self.assertEqual(self.registry.audit()["total"], 3)

    def test_bundle_is_atomic_and_requires_all_three_artifacts(self):
        data = bundle()
        del data["tool"]["content"]
        with self.assertRaises(ValueError):
            self.record(data)
        self.assertEqual(self.registry.audit()["total"], 0)

    def test_duplicate_task_rejected_without_overwriting_history(self):
        data = bundle()
        self.record(data)
        with self.assertRaises(ValueError):
            self.record(data)
        self.assertEqual(self.registry.audit()["task_count"], 1)

    def test_exact_context_reactivates_old_artifacts(self):
        self.record(bundle(stamp=NOW - timedelta(days=500)))
        results = self.registry.retrieve("Activate Advanced MST retrieval protocol", now=NOW)
        self.assertEqual(results["decision"], "reuse")
        self.assertTrue(results["artifacts"][0]["exact_match"])
        self.assertLess(results["artifacts"][0]["score"], 0.0001)
        self.assertEqual(results["confidence"], results["artifacts"][0]["score"])

    def test_unrelated_query_and_force_research_do_not_reuse(self):
        self.record()
        self.assertEqual(self.registry.retrieve("ocean plankton taxonomy", now=NOW)["decision"], "research new")
        self.assertEqual(self.registry.retrieve("Activate Advanced MST retrieval protocol", now=NOW, force=True)["decision"], "research new")

    def test_highest_compatible_semver_selected_numerically(self):
        self.record(bundle(version="1.2.0"))
        self.record(bundle(version="1.10.0"))
        self.record(bundle(version="2.0.0"))
        results = self.registry.retrieve("Activate Advanced MST retrieval protocol", now=NOW, major=1)
        versions = [r["version"] for r in results["artifacts"] if r["kind"] == "skill"]
        self.assertEqual(versions, ["1.10.0"])

    def test_deprecated_skill_is_not_selected(self):
        self.record(bundle(version="1.0.0"))
        data = bundle(version="2.0.0")
        data["skill"]["deprecation_date"] = "2026-01-01"
        self.record(data)
        results = self.registry.retrieve("Activate Advanced MST retrieval protocol", now=NOW)
        self.assertEqual([r["version"] for r in results["artifacts"] if r["kind"] == "skill"], ["1.0.0"])

    def test_reusing_a_version_with_changed_skill_requires_version_bump(self):
        self.record()
        data = bundle()
        data["skill"]["steps"].append("A changed step")
        with self.assertRaisesRegex(ValueError, "version"):
            self.record(data)
        self.assertEqual(self.registry.audit()["task_count"], 1)

    def test_session_decay_is_isolated_and_persisted(self):
        self.registry.set_decay(0.2, session="chat-a")
        other = mst.Registry(Path(self.tmp.name))
        self.assertEqual(other.decay_lambda("chat-a"), 0.2)
        self.assertEqual(other.decay_lambda("chat-b"), 0.05)

    def test_audit_retains_old_versions_and_last_used_timestamps(self):
        self.record(bundle(version="1.0.0"))
        self.record(bundle(version="1.1.0"))
        self.registry.retrieve("Activate Advanced MST retrieval protocol", now=NOW)
        audit = self.registry.audit()
        # Two task memories + two immutable skill versions + one deduplicated tool.
        self.assertEqual(audit["total"], len(audit["artifacts"]))
        self.assertEqual({k: sum(a["kind"] == k for a in audit["artifacts"])
                          for k in ("memory", "skill", "tool")},
                         {"memory": 2, "skill": 2, "tool": 1})
        self.assertEqual(audit["task_count"], 2)
        self.assertTrue(any(x["last_used"] for x in audit["artifacts"]))
        self.assertTrue(all("last_used" in x for x in audit["artifacts"]))

    def test_tenth_task_proposes_meta_review(self):
        last = {}
        for _ in range(10):
            last = self.record()
        self.assertTrue(last["meta_review_due"])
        self.assertEqual(last["task_count"], 10)
        review = self.registry.review()
        self.assertEqual(review["tasks_reviewed"], 10)
        self.assertTrue(review["proposals"])

    def test_schema_validation_rejects_bad_semver_timestamp_and_task_id(self):
        for section, key, value in (("skill", "version", "v1"),
                                     ("memory", "timestamp", "yesterday"),
                                     ("memory", "task_id", "not-a-uuid")):
            data = bundle()
            data[section][key] = value
            with self.assertRaises(ValueError):
                self.record(data)
        self.assertEqual(self.registry.audit()["total"], 0)

    def test_retrieval_does_not_pretend_an_artifact_was_executed(self):
        self.record()
        before = {(a["kind"], a["id"], a["version"]): a["last_used"] for a in self.registry.audit()["artifacts"]}
        self.registry.retrieve("Activate Advanced MST retrieval protocol", now=NOW + timedelta(days=1))
        after = {(a["kind"], a["id"], a["version"]): a["last_used"] for a in self.registry.audit()["artifacts"]}
        self.assertEqual(before, after)
        self.assertTrue(all(before.values()))

    def test_tenth_task_includes_meta_review_not_just_a_flag(self):
        last = {}
        for _ in range(10):
            last = self.record()
        self.assertEqual(last["meta_review"]["tasks_reviewed"], 10)
        self.assertTrue(last["meta_review"]["proposals"])

    def test_template_must_be_completed_before_recording(self):
        with self.assertRaisesRegex(ValueError, "draft|placeholder"):
            self.record(mst.template("Real task"))
        self.assertEqual(self.registry.audit()["task_count"], 0)

    def test_concurrent_records_have_exact_counts(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.record(), range(8)))
        self.assertEqual(sorted(r["task_count"] for r in results), list(range(1, 9)))
        self.assertEqual(self.registry.audit()["task_count"], 8)
        self.assertEqual(self.registry.audit()["total"], 10)

    def test_cli_runs_real_record_retrieve_and_audit(self):
        path = Path(self.tmp.name) / "bundle.json"
        path.write_text(json.dumps(bundle()), encoding="utf-8")
        def invoke(*args):
            proc = subprocess.run([sys.executable, str(MODULE), "--root", self.tmp.name, *args],
                                  capture_output=True, text=True, check=True)
            return json.loads(proc.stdout)
        self.assertEqual(invoke("record", str(path))["task_count"], 1)
        self.assertEqual(invoke("retrieve", "Activate Advanced MST retrieval protocol")["decision"], "reuse")
        self.assertEqual(invoke("audit")["total"], 3)
        self.assertEqual(invoke("execute", "ocean plankton taxonomy")["decision"], "research new")
        self.assertEqual(invoke("decay", "0.1")["lambda"], 0.1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
