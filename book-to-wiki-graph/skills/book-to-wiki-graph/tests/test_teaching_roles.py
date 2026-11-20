from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import test_semantic_atomization as fixtures

semantic = fixtures.semantic
model = fixtures.run_atomization_model


class TeachingRoleTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.SemanticAtomizationTests()

    def atom(self, atom_id, category, title, spans, **metadata):
        return self.fixture.atom(
            atom_id, [spans[0][1], spans[-1][2]], category, title,
            role_spans=[{"role": role, "source_range": [first, last]} for role, first, last in spans],
            **metadata,
        )

    def decision(self, atoms, **fields):
        return {
            **fields, "atoms": atoms, "activity_dispositions": [],
            "knowledge_signatures": [
                {"atom_id": atom["atom_id"], "teaches": [atom["title"]], "assumes": [], "outputs": [], "global_relation_needed": True}
                for atom in atoms if atom["category"] == "knowledge"
            ],
            "local_relations": [], "derived_card_candidates": [],
        }

    def test_source_first_audit_corrects_the_partition_of_unlabelled_material(self):
        lines = [
            "# Discrete Methods", "## Ranking", "### Aggregating lists",
            "Several voters can produce quite different rankings.",
            "How can we combine these lists into one ranking?",
            "A rank sum adds an item's positions across all lists.",
            "Why is the lowest rank sum placed first?",
            "Smaller positions indicate better ranks, so we sort the sums in ascending order.",
            "What happens if the same candidate is added to every list?",
            "Find the rank sum of A, which appears in positions 1 and 2.",
            "Add the two positions to obtain 3.",
            "Thus the aggregate score of A is 3.", "",
            "Compare the rank sums in the following data.",
            "1. Use the first two rankings.", "2. Repeat after removing B.",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            base = self.fixture.make_base(Path(tmp))
            base["source"].write_text("\n".join(lines) + "\n", encoding="utf-8")
            profile = json.loads(base["profile"].read_text())
            profile["atomization"] = dict(semantic.DEFAULT_ATOMIZATION)
            base["profile"].write_text(json.dumps(profile))
            manifest = json.loads(base["manifest"].read_text())
            manifest["source_markdown_sha256"] = semantic.sha256_file(base["source"])
            base["manifest"].write_text(json.dumps(manifest))
            self.fixture.attach_organizer_review(base)

            jobs = semantic.prepare_jobs(base["manifest"])
            self.assertEqual(jobs["atomization"]["teaching_role_policy"], semantic.TEACHING_ROLE_POLICY)
            job = jobs["jobs"][0]
            exercise = self.atom("practice", "exercise", "Compare the rankings", [("question", 14, 16)])
            example = self.atom("example", "worked-example", "Rank sum of A", [("question", 10, 10), ("exposition", 11, 13)])
            wrong = [
                self.atom("setup-as-knowledge", "knowledge", "Combining rankings", [("context", 4, 4)]),
                self.atom("answer-as-question", "scenario", "Aggregating lists", [("question", 5, 5), ("exposition", 6, 8)], scenario_role="reflection-question"),
                self.atom("prompt-as-knowledge", "knowledge", "Adding a candidate", [("question", 9, 9)]),
                example, exercise,
            ]
            first = semantic.seal_artifact({
                "kind": "round-1-decisions", "jobs_sha256": jobs["artifact_sha256"],
                "decisions": [self.decision(wrong, job_id=job["job_id"], packet_sha256=job["packet_sha256"])],
            })
            report = semantic.validate_round1_payload(jobs, first)
            self.assertEqual(report["structural_errors"], [])
            self.assertTrue({"teaching-role-exposition-missing", "teaching-role-task-contains-exposition", "teaching-role-knowledge-contains-question"}
                            <= {issue["code"] for issue in report["review_items"]})

            audits = semantic.prepare_audit_jobs(jobs, first)
            audit = audits["audits"][0]
            self.assertNotIn("round1_atoms", audit)
            self.assertNotIn("answer-as-question", json.dumps(audit))
            self.assertEqual([entry["text"] for entry in audit["source_lines"]], lines[3:])
            introduction = self.atom("motivation", "scenario", "Combining rankings into one list", [("context", 4, 4), ("question", 5, 5)], scenario_role="knowledge-motivation")
            knowledge = self.atom("method", "knowledge", "Rank sum aggregation", [("exposition", 6, 6), ("guided-question", 7, 7), ("exposition", 8, 8)])
            followup = self.atom("followup", "scenario", "Effect of adding a candidate", [("question", 9, 9)], scenario_role="reflection-question")
            revised = [introduction, knowledge, followup, example, exercise]

            def finalize(atoms):
                reviews = [
                    {"boundary_id": boundary["boundary_id"], "action": semantic.actual_boundary_action(atoms, boundary),
                     "reason": "Compared the boundary against the source roles.", "confidence": 0.99}
                    for boundary in audit["boundaries"]
                ]
                second = semantic.seal_artifact({
                    "kind": "round-2-decisions", "round_2_jobs_sha256": audits["artifact_sha256"],
                    "decisions": [self.decision(atoms, audit_id=audit["audit_id"], packet_sha256=audit["packet_sha256"], boundary_reviews=reviews)],
                })
                return semantic.finalize_payload(jobs, first, audits, second)

            self.assertEqual(finalize(wrong)[0]["status"], "review_required")
            final, queue = finalize(revised)
            self.assertEqual(queue["items"], [])
            self.assertEqual(final["status"], "passed")
            self.assertEqual([(atom["category"], atom["source_range"]) for atom in final["atoms"]],
                             [("scenario", [4, 5]), ("knowledge", [6, 8]), ("scenario", [9, 9]),
                              ("worked-example", [10, 13]), ("exercise", [14, 16])])
            self.assertEqual(final["atoms"][1]["role_spans"], knowledge["role_spans"])

    def test_exposition_requires_complete_spans_and_a_guided_question_needs_an_answer(self):
        lines = ["公差是相邻两项的差。", "数列的首项怎样影响通项？"]
        atom = self.atom("k", "knowledge", "公差", [("exposition", 1, 1), ("guided-question", 2, 2)])
        cases = [
            (atom["role_spans"], "teaching-role-guided-question-unanswered"),
            ([{"role": "exposition", "source_range": [1, 1]}], "teaching-role-spans-incomplete"),
            ([], "teaching-role-spans-missing"),
            ([{"role": "exposition", "source_range": [1, 2]}, {"role": "question", "source_range": [2, 2]}], "teaching-role-span-invalid"),
        ]
        for spans, expected in cases:
            with self.subTest(expected=expected):
                candidate = {**atom, "role_spans": spans}
                codes = {issue["code"] for issue in semantic.source_role_issues(candidate, lines, "audit")}
                self.assertIn(expected, codes)

    def test_same_line_roles_distinguish_a_worked_example_from_a_new_question(self):
        lines = ["Calcule la media de 2 y 4: (2 + 4)/2 = 3.",
                 "La media divide la suma por el número de observaciones. ¿Y si añadimos otra observación?"]
        example = self.atom("ex", "worked-example", "Media de dos números", [("inline-example", 1, 1)])
        mixed = self.atom("k", "knowledge", "Media aritmética", [("mixed", 2, 2)])
        self.assertEqual(semantic.source_role_issues(example, lines, "audit"), [])
        self.assertIn("teaching-role-line-needs-source-review",
                      {issue["code"] for issue in semantic.source_role_issues(mixed, lines, "audit")})

    def test_structured_output_requires_roles_in_both_new_rounds(self):
        for round_number in (1, 2):
            with self.subTest(round_number=round_number):
                schema = model.output_schema(round_number, category_aware_mode=True, source_roles=True)
                atom_schema = schema["properties"]["atoms"]["items"]
                self.assertIn("role_spans", atom_schema["required"])
                self.assertNotIn("role_spans", model.output_schema(round_number, True)["properties"]["atoms"]["items"]["required"])

    def test_long_run_audits_a_boundary_across_packets_and_rejects_disagreement(self):
        with tempfile.TemporaryDirectory() as temp:
            base = self.fixture.make_base(Path(temp))
            body = [f"整数计数方法 {number}。" + "该方法适用于有限集合，每个对象按照定义只计数一次。" * 7
                    for number in range(4, 17)]
            base["source"].write_text("# Book\n## Chapter\n### Section\n" + "\n".join(body) + "\n")
            profile = json.loads(base["profile"].read_text())
            profile["atomization"] = {**semantic.DEFAULT_ATOMIZATION, "round1_metadata": "boundaries-and-roles"}
            base["profile"].write_text(json.dumps(profile))
            manifest = json.loads(base["manifest"].read_text())
            lesson = next(node for node in manifest["nodes"] if node["key"] == "lesson")
            coarse = next(node for node in manifest["nodes"] if node["key"] == "old-fragment")
            coarse["source_range"] = [4, 16]
            lesson["children"] = [coarse["key"]]
            manifest["nodes"] = [node for node in manifest["nodes"] if node["layer"] == "organizer"] + [coarse]
            manifest["source_markdown_sha256"] = semantic.sha256_file(base["source"])
            base["manifest"].write_text(json.dumps(manifest))
            self.fixture.attach_organizer_review(base)

            jobs = semantic.prepare_jobs(base["manifest"], max_chars=1000)
            self.assertGreater(len(jobs["jobs"]), 1)
            first_decisions = []
            for job in jobs["jobs"]:
                reading = job.get("context_before", []) + job["source_lines"] + job.get("context_after", [])
                self.assertLessEqual(sum(len(row["text"]) + 1 for row in reading), 1000)
                start, end = job["source_range"]
                first_decisions.append({
                    "job_id": job["job_id"], "packet_sha256": job["packet_sha256"], "activity_dispositions": [],
                    "atoms": [self.atom(f"k-{line}", "knowledge", f"整数计数方法 {line}", [("exposition", line, line)])
                              for line in range(start, end + 1)],
                })
            first = semantic.seal_artifact({"kind": "round-1-decisions", "jobs_sha256": jobs["artifact_sha256"], "decisions": first_decisions})
            audit_jobs = semantic.prepare_audit_jobs(jobs, first)
            first_audit, second_audit, *_ = audit_jobs["audits"]
            seam = first_audit["core_range"][1]
            self.assertLessEqual(second_audit["source_range"][0], seam)
            self.assertGreater(first_audit["source_range"][1], seam)

            def finalize(disagree=False):
                decisions = []
                for audit in audit_jobs["audits"]:
                    self.assertLessEqual(sum(len(row["text"]) + 1 for row in audit["source_lines"]), 1000)
                    start, end = audit["source_range"]
                    merge = start <= seam < end and (not disagree or audit is not second_audit)
                    atoms = []
                    for line in range(start, end + 1):
                        if merge and line == seam + 1:
                            continue
                        last = seam + 1 if merge and line == seam else line
                        atoms.append(self.atom(f"final-{line}", "knowledge", f"整数计数方法 {line}", [("exposition", line, last)]))
                    boundary_reviews = [{"boundary_id": boundary["boundary_id"], "action": semantic.actual_boundary_action(atoms, boundary),
                                         "reason": "Reviewed both sides from the numbered source.", "confidence": 0.99}
                                        for boundary in audit["boundaries"]]
                    decisions.append(self.decision(atoms, audit_id=audit["audit_id"], packet_sha256=audit["packet_sha256"], boundary_reviews=boundary_reviews))
                round2 = semantic.seal_artifact({"kind": "round-2-decisions", "round_2_jobs_sha256": audit_jobs["artifact_sha256"], "decisions": decisions})
                return semantic.finalize_payload(jobs, first, audit_jobs, round2)

            final, queue = finalize()
            self.assertEqual(final["status"], "passed", queue["items"])
            self.assertIn([seam, seam + 1], [atom["source_range"] for atom in final["atoms"]])
            final, queue = finalize(disagree=True)
            self.assertEqual(final["status"], "review_required")
            self.assertIn("audit-window-seam-conflict", {item["code"] for item in queue["items"]})
