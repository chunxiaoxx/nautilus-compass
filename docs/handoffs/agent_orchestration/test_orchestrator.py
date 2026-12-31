import copy
import json
import unittest
from pathlib import Path

from orchestrator import load_registry, registry_hash, render_prompt, validate_registry


class OrchestratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = load_registry(Path("agent_tasks.json"))

    def test_registry_is_valid_and_deterministic(self):
        validate_registry(self.registry)
        self.assertEqual(registry_hash(self.registry), registry_hash(self.registry))
        self.assertEqual(len(self.registry["tasks"]), 2)

    def test_t2j_prompt_contains_real_gates(self):
        task = self.registry["tasks"][0]
        prompt = render_prompt(task, self.registry)
        self.assertIn("T2-J-CODEX-001", prompt)
        self.assertIn("--max-records" if "--max-records" in prompt else "预算与资源", prompt)
        self.assertIn("不发布、不投稿、不清偿、不改凭据、不付费", prompt)
        self.assertIn("latest-attempt", prompt)

    def test_l3_requires_diagnosis_and_equal_data_control(self):
        task = self.registry["tasks"][1]
        self.assertEqual(task["status"], "blocked_pending_t2")
        self.assertIn("equal_extra_data_no_diagnosis_control", task["required_controls"])
        self.assertIn("llm_training_before_l3_numeric_effect", task["forbidden_actions"])

    def test_scope_escape_is_rejected(self):
        bad = copy.deepcopy(self.registry)
        bad["tasks"][0]["deliverables"].append("papers/paper1_verification_learning.tex")
        with self.assertRaises(AssertionError):
            validate_registry(bad)

    def test_external_action_is_rejected(self):
        bad = copy.deepcopy(self.registry)
        bad["tasks"][0]["external_actions_allowed"] = True
        with self.assertRaises(AssertionError):
            validate_registry(bad)

    def test_no_secret_literals_in_registry(self):
        raw = json.dumps(self.registry, ensure_ascii=False)
        self.assertNotIn("sk-kimi-", raw)
        self.assertNotIn("sk-cp-", raw)
        self.assertNotIn("ghp_", raw)
        self.assertNotIn("github_pat_", raw)


if __name__ == "__main__":
    unittest.main()
