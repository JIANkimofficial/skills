"""From the repo root run python3 -B -m unittest discover -s product-planning/tests."""

import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import review


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.draft = Path(temp.name, "0_one_pager.md")
        self.draft.write_text("D-001: Show stops.\n## Planning progress\nPrivate prior review.\n")

    def invoke(self, responder, *args):
        stdout = io.StringIO()
        with patch.object(sys, "argv", ["review.py", str(self.draft), *args]), \
                patch.object(review.subprocess, "run", side_effect=responder), \
                redirect_stdout(stdout), redirect_stderr(io.StringIO()):
            status = review.main()
        return status, json.loads(stdout.getvalue())

    def test_parallel_review_uses_frozen_material_in_separate_directories(self):
        ready = Barrier(2, timeout=5)
        prompts = {}
        directories = {}

        def respond(argv, *, input, cwd, **kwargs):
            provider = argv[0]
            directories[provider] = cwd
            prompts[provider] = Path(cwd, "brief.txt").read_text() if provider == "agy" else input
            if provider == "codex":
                self.draft.write_text("This edit arrived during review.")
            ready.wait()
            return subprocess.CompletedProcess(argv, 0, "[]", "")

        status, reviews = self.invoke(respond, "--ux", "agy:gemini-fixture")
        self.assertEqual(status, 0)
        self.assertEqual(set(reviews), {"ux", "technical"})
        self.assertNotEqual(directories["codex"], directories["agy"])
        for brief in prompts.values():
            self.assertIn("D-001: Show stops.", brief)
            self.assertNotIn("Private prior review", brief)
            self.assertNotIn("This edit arrived", brief)
        self.assertIn("at most 2 findings", prompts["agy"])
        self.assertIn("at most 1 findings", prompts["codex"])
        self.assertNotEqual(prompts["agy"], prompts["codex"])

    def test_only_quota_switches_ux_family_once(self):
        for message, code, expected in [
            ("insufficient_quota", 1, ["claude", "gemini"]),
            ("You've hit your session limit", 0, ["claude", "gemini"]),
            ("Invalid login", 1, ["claude"]),
            ("not a review", 0, ["claude"]),
        ]:
            with self.subTest(message=message):
                calls = []

                def respond(argv, *, input, **kwargs):
                    calls.append((argv[0], input))
                    if argv[0] == "claude":
                        return subprocess.CompletedProcess(argv, code, message, "")
                    return subprocess.CompletedProcess(argv, 0, "[]", "")

                status, reviews = self.invoke(respond, "--only", "ux", "--ux", "claude", "--ux", "gemini")
                self.assertEqual([name for name, _ in calls], expected)
                self.assertEqual(len(set(brief for _, brief in calls)), 1)
                self.assertEqual(status, int(len(expected) == 1))
                self.assertEqual(reviews["ux"]["provider"], expected[-1])

    def test_partial_failure_and_single_role_retry(self):
        calls = []

        def respond(argv, **kwargs):
            calls.append(argv[0])
            if argv[0] == "codex" and calls.count("codex") == 1:
                raise subprocess.TimeoutExpired(argv, 120)
            return subprocess.CompletedProcess(argv, 0, "[]", "")

        status, first = self.invoke(respond, "--ux", "gemini")
        self.assertEqual(status, 1)
        self.assertEqual(first["ux"]["findings"], [])
        self.assertIn("error", first["technical"])
        status, retry = self.invoke(respond, "--only", "technical")
        self.assertEqual(status, 0)
        self.assertEqual(set(retry), {"technical"})
        self.assertEqual(calls.count("gemini"), 1)

    def test_all_deliverables_resolve_to_stage_criteria_and_role_questions(self):
        names = ["0_one_pager.md", "1_product_requirements_documentation.md", "2_user_stories.md",
                 "3_screen_list_and_user_flows.md", "index.html", "4_techspec.md",
                 "5_frontend_architecture.md", "6_backend_architecture.md", "implementation_plan.md"]
        for i, name in enumerate(names):
            with self.subTest(name=name):
                _, lead, questions, criteria = review.stage_brief(name)
                self.assertEqual(lead, "UX" if i < 4 else "Codex")
                self.assertTrue(criteria)
                self.assertNotEqual(questions["ux"], questions["technical"])

    def test_joint_mockup_review_carries_screen_changes_and_inspection_evidence(self):
        self.draft = self.draft.with_name("index.html")
        self.draft.write_text('<button id="retry">Retry</button>')
        screens = self.draft.with_name("3_screen_list_and_user_flows.md")
        screens.write_text("SC-003: Keep the address.\n## Mockup review record\nOld verdict.")
        evidence = self.draft.with_name("inspection.txt")
        evidence.write_text("After clicking Retry, the address field became empty.")

        def respond(argv, *, input, **kwargs):
            self.assertIn('id="retry"', input)
            self.assertIn("SC-003: Keep the address.", input)
            self.assertIn("the address field became empty", input)
            self.assertNotIn("Old verdict", input)
            self.assertIn("either artifact", input)
            return subprocess.CompletedProcess(argv, 0, "[]", "")

        status, results = self.invoke(respond, str(screens), str(evidence), "--ux", "claude")
        self.assertEqual(status, 0)
        self.assertEqual(set(results), {"ux", "technical"})

    def test_ground_is_required_and_empty_review_is_explicit(self):
        for output in ["", "{}", '[{"severity":"P0","claim":"Missing exit","ground":""}]']:
            with self.subTest(output=output), self.assertRaises(ValueError):
                review.findings(output, 2)
        self.assertEqual(review.findings("```json\n[]\n```", 1), [])
