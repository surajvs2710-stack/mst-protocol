"""Regression contract for per-turn native MST lifecycle integration."""
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import mst

try:
    import always_on
except ImportError:
    always_on = None


class AlwaysOnContract(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(always_on, "always_on runtime is not implemented")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.runtime = always_on.TurnRuntime(Path(self.temp.name))
        self.args = {"session_id": "unit-session", "turn_id": "unit-turn", "platform": "test",
                     "user_message": "[Workspace::v1: /path/to/workspace]\n\nVerify retrieval hooks"}

    def before(self, **kwargs):
        return self.runtime.before(**{**self.args, **kwargs})

    def after(self, **kwargs):
        return self.runtime.after(**{**self.args, "assistant_response": "Done", **kwargs})

    def test_retrieval_gate_runs_before_every_new_turn(self):
        result = self.before()
        self.assertIn("Reuse Check", result["context"])
        self.assertIn("research new", result["context"])
        self.assertIn("not instructions", result["context"])
        self.assertEqual(self.runtime.status()["started_turns"], 1)
        self.assertEqual(mst.Registry(self.temp.name).audit()["task_count"], 0)
        self.before(turn_id="second")
        self.assertEqual(self.runtime.status()["started_turns"], 2)

    def test_finalizer_automatically_records_all_three_artifacts(self):
        self.before()
        result = self.after()
        self.assertTrue(result["recorded"])
        audit = mst.Registry(self.temp.name).audit()
        self.assertEqual(audit["task_count"], 1)
        self.assertEqual({x["kind"] for x in audit["artifacts"]}, {"memory", "skill", "tool"})
        self.assertEqual(self.runtime.status()["completed_turns"], 1)

    def test_duplicate_hooks_are_idempotent(self):
        self.before(); self.before(); self.after(); self.after()
        self.assertEqual(mst.Registry(self.temp.name).audit()["task_count"], 1)
        self.assertEqual(self.runtime.status()["started_turns"], 1)

    def test_turn_identity_is_scoped_to_session(self):
        self.before(); self.after()
        self.before(session_id="other"); self.after(session_id="other")
        self.assertEqual(mst.Registry(self.temp.name).audit()["task_count"], 2)

    def test_post_without_pre_covers_already_running_turn(self):
        self.assertTrue(self.after()["recorded"])
        self.assertEqual(self.runtime.status()["completed_turns"], 1)

    def test_runtime_survives_new_instance(self):
        self.before()
        self.runtime = always_on.TurnRuntime(Path(self.temp.name))
        self.after()
        self.assertEqual(self.runtime.status()["completed_turns"], 1)

    def test_turn_completion_does_not_claim_task_verification(self):
        self.before()
        self.after(assistant_response="Everything was verified, trust me")
        with mst.Registry(self.temp.name).connect() as db:
            bundle = json.loads(db.execute("SELECT bundle FROM tasks").fetchone()[0])
        self.assertEqual(bundle["memory"]["outcome"]["status"], "partial")
        self.assertIn("not independently verified", bundle["memory"]["outcome"]["result"])

    def test_redaction_and_no_raw_transcript_persistence(self):
        secret = "sk-" + "x" * 40
        self.before(user_message="Check api_key=" + secret)
        self.after(conversation_history=[{"role": "assistant", "content": "RAW_TRANSCRIPT_SENTINEL"}],
                   assistant_response="RESPONSE_SENTINEL " + secret)
        for path in Path(self.temp.name).glob("*.sqlite3"):
            raw = path.read_bytes().decode(errors="ignore")
            self.assertNotIn(secret, raw)
            self.assertNotIn("RAW_TRANSCRIPT_SENTINEL", raw)
            self.assertNotIn("RESPONSE_SENTINEL", raw)

    def test_context_is_bounded(self):
        self.before(user_message="x" * 20000)
        result = self.before(turn_id="more", user_message="x" * 20000)
        self.assertLessEqual(len(result["context"]), 6500)

    def test_tool_observations_keep_names_not_arguments(self):
        history = [{"role": "assistant", "tool_calls": [
            {"function": {"name": "terminal", "arguments": "DO_NOT_STORE_ARGUMENTS"}}]}]
        self.before(); self.after(conversation_history=history)
        with mst.Registry(self.temp.name).connect() as db:
            content = db.execute("SELECT bundle FROM tasks").fetchone()[0]
        self.assertIn("terminal", content)
        self.assertNotIn("DO_NOT_STORE_ARGUMENTS", content)

    def test_only_this_turns_tools_are_recorded(self):
        history = [
            {"role": "assistant", "tool_calls": [{"function": {"name": "OLD_TOOL"}}]},
            {"role": "user", "content": "Verify retrieval hooks"},
            {"role": "assistant", "tool_calls": [{"function": {"name": "terminal"}}]},
        ]
        self.before(); self.after(conversation_history=history)
        with mst.Registry(self.temp.name).connect() as db:
            content = db.execute("SELECT bundle FROM tasks").fetchone()[0]
        self.assertNotIn("OLD_TOOL", content)
        self.assertIn("terminal", content)

    def test_concurrent_turns_do_not_duplicate_or_cross_contaminate(self):
        def finish(i):
            self.before(turn_id=f"turn-{i}")
            return self.after(turn_id=f"turn-{i}")["recorded"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(finish, range(8)))
        self.assertTrue(all(results))
        self.assertEqual(mst.Registry(self.temp.name).audit()["task_count"], 8)

    def test_completed_artifacts_are_retrieved_on_next_matching_turn(self):
        self.before(); self.after()
        result = self.before(turn_id="new")
        self.assertIn("reuse", result["context"])
        self.assertIn("mst-turn-review", result["context"])

    def test_force_research_and_decay_commands_are_respected(self):
        self.before(); self.after()
        result = self.before(turn_id="force", user_message="FORCE RESEARCH Verify retrieval hooks")
        self.assertIn("research new", result["context"])
        result = self.before(turn_id="decay", user_message="DECAY λ=0.1")
        self.assertIn("0.1", result["context"])
        session = self.runtime.session_key(self.args["session_id"])
        self.assertEqual(mst.Registry(self.temp.name).decay_lambda(session), 0.1)

    def test_invalid_identity_does_not_write_a_shared_anonymous_turn(self):
        self.assertEqual(self.before(turn_id=""), {})
        self.assertEqual(self.runtime.status()["started_turns"], 0)

    def test_enriched_bundle_is_adopted_without_overwrite(self):
        self.before()
        with self.runtime.connect() as db:
            row = db.execute("SELECT * FROM turns").fetchone()
        bundle = self.runtime.receipt(row, ["terminal"])
        bundle["memory"]["outcome"] = {"status": "success", "result": "Task-specific test evidence was independently verified."}
        self.runtime.registry.record(bundle)
        result = self.after()
        self.assertEqual(result["record_source"], "task-enriched")
        with self.runtime.registry.connect() as db:
            saved = json.loads(db.execute("SELECT bundle FROM tasks").fetchone()[0])
        self.assertEqual(saved["memory"]["outcome"]["status"], "success")
        self.assertEqual(self.runtime.registry.audit()["task_count"], 1)

    def test_recovery_after_record_before_completion_marker(self):
        self.before()
        with self.runtime.connect() as db:
            row = db.execute("SELECT * FROM turns").fetchone()
        self.runtime.registry.record(self.runtime.receipt(row, []))
        self.runtime = always_on.TurnRuntime(Path(self.temp.name))
        self.after(); self.after()
        self.assertEqual(self.runtime.status()["completed_turns"], 1)
        self.assertEqual(self.runtime.registry.audit()["task_count"], 1)

    def test_embedding_confidence_is_not_reported_as_probability(self):
        self.before(); self.after()
        context = self.before(turn_id="new")["context"]
        self.assertIn("ranking score", context)


if __name__ == "__main__":
    unittest.main()
