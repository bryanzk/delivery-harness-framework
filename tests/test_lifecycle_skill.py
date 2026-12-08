"""Checks for the skills shipped in skills/.

The lifecycle skill defines gates, not routes (docs/dhf-spec.md section 9).
These tests keep it that way, keep the skill map and its machine-readable copy
in step, and keep private material out of the published skills.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
LIFECYCLE = SKILLS / "delivery-harness-framework"
COMMITTEE = SKILLS / "committee-review-loop"
UNKNOWNS = SKILLS / "project-unknowns-triage"
ROUTED = LIFECYCLE / "references" / "routed-skills.json"
SKILL_MAP = LIFECYCLE / "references" / "skill-map.md"

# Built by concatenation so that tests/test_repo_hygiene.py does not match
# this file.
FORBIDDEN_SUBSTRINGS = [
    "ship" + "q",
    "ship" + "ai",
    "ke" + "zheng",
    "Cursor" + "Developer",
    "MyCodex" + "Env",
    "codex/" + "agents/",
    "dhf_" + "preprompt",
    "harness_env" + "_probe",
    "test_" + "runner.py",
    "verify_codex" + "_env",
    "/" + "Users" + "/",
]
# The owner's private sub-agent role names and private skill names.
FORBIDDEN_WORDS = [
    "Bry" + "an",
    "browser" + "_qa",
    "security" + "_privacy",
    "operations" + "_release",
    "python" + "_data",
    "web" + "_cloudflare",
    "apple" + "_platform",
    "elixir" + "_orchestrator",
    "product" + "_content",
    "review" + "-swarm",
    "req-to" + "-dev",
    "doc" + "-updater",
    "security" + "-reviewer",
    "codex" + "-retrospective",
    "chrome-devtools" + "-browser",
    "verification" + "-loop",
    "skill" + "-evaluator",
    "visual" + "-explainer",
    "dual-committee" + "-review-loop",
]

# Phase names of the specification. They are DHF vocabulary, not skill names,
# even where an upstream skill has the same name.
PHASES = {"research", "requirements", "planning", "development", "validation", "review", "ship", "handoff"}

# The 16 skills that mattpocock/skills v1.3.2 registers with
# disable-model-invocation: true (.claude-plugin/plugin.json of that release).
MATT_USER_INVOKED_ONLY = {
    "ask-matt", "implement", "implement-spec", "grill-with-docs",
    "improve-codebase-architecture", "setup-matt-pocock-skills", "retro",
    "to-tickets", "to-spec", "triage", "wayfinder", "grill-me", "teach",
    "handoff", "wait-what", "to-questionnaire",
}

# Words in skill-map tables that are not skill names: impeccable's own
# commands and the plugin that holds the documentation skill.
MAP_NON_SKILL_TOKENS = {"critique", "audit", "engineering"}

TEXT_SUFFIXES = {".md", ".json", ".py", ".yaml"}


def skill_files() -> list[Path]:
    """The published skills, the workspace helpers, and their tests and fixtures."""
    roots = [SKILLS, ROOT / "tests" / "fixtures" / "helpers"]
    files = [p for root in roots for p in root.rglob("*")]
    files += list((ROOT / "scripts").glob("harness_*.py"))
    files.append(ROOT / "tests" / "test_harness_helpers.py")
    return sorted(
        p for p in files
        if p.is_file() and p.suffix in TEXT_SUFFIXES and "__pycache__" not in p.parts
    )


def routed() -> dict:
    return json.loads(ROUTED.read_text(encoding="utf-8"))


def routed_names() -> set[str]:
    return {entry["name"] for entry in routed()["entries"]}


def run(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-B", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=60)


def frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not match:
        raise AssertionError(f"{path}: no frontmatter")
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


class PrivateMaterialTests(unittest.TestCase):
    def test_no_private_strings(self) -> None:
        offenders = []
        for path in skill_files():
            text = path.read_text(encoding="utf-8")
            for needle in FORBIDDEN_SUBSTRINGS:
                if needle.lower() in text.lower():
                    offenders.append(f"{path.relative_to(ROOT)}: {needle}")
            for word in FORBIDDEN_WORDS:
                if re.search(r"(?<![A-Za-z0-9_-])" + re.escape(word) + r"(?![A-Za-z0-9_-])", text):
                    offenders.append(f"{path.relative_to(ROOT)}: {word}")
        self.assertEqual(offenders, [], "remove private names from the published skills")

    def test_english_only(self) -> None:
        cjk = re.compile("[㐀-鿿]")
        offenders = [str(p.relative_to(ROOT)) for p in skill_files() if cjk.search(p.read_text(encoding="utf-8"))]
        self.assertEqual(offenders, [], "published skills are in English")


class StructureTests(unittest.TestCase):
    def test_frontmatter(self) -> None:
        for skill in (LIFECYCLE, COMMITTEE, UNKNOWNS):
            fields = frontmatter(skill / "SKILL.md")
            self.assertEqual(set(fields), {"name", "description"}, skill.name)
            self.assertEqual(fields["name"], skill.name)
            self.assertTrue(fields["description"])
            self.assertTrue((skill / "agents" / "openai.yaml").is_file(), skill.name)

    def test_unknowns_triage_evals(self) -> None:
        data = json.loads((UNKNOWNS / "evals" / "evals.json").read_text(encoding="utf-8"))
        self.assertEqual(data["skill_name"], UNKNOWNS.name)
        ids = [item["id"] for item in data["evals"]]
        self.assertEqual(len(ids), len(set(ids)), "eval ids are unique")
        loads = {item["expected_load"] for item in data["evals"]}
        self.assertEqual(loads, {True, False}, "evals cover a load and a no-load case")
        for item in data["evals"]:
            for key in ("id", "category", "name", "prompt", "expected_load", "expected_output", "assertions"):
                self.assertIn(key, item, item.get("id"))
            self.assertTrue(item["assertions"], item["id"])

    def test_unknowns_triage_names_four_quadrants_and_ranks(self) -> None:
        text = " ".join((UNKNOWNS / "SKILL.md").read_text(encoding="utf-8").split())
        for term in ("Known knowns", "Known unknowns", "Unknown knowns", "Unknown unknowns",
                     "**P0**", "**P1**", "At most three", "At most five"):
            self.assertIn(term, text, term)

    def test_relative_links_exist(self) -> None:
        missing = []
        for path in skill_files():
            if path.suffix != ".md":
                continue
            for target in re.findall(r"\]\(([^)#\s]+)\)", path.read_text(encoding="utf-8")):
                if "://" in target:
                    continue
                if not (path.parent / target).exists():
                    missing.append(f"{path.relative_to(ROOT)} -> {target}")
        self.assertEqual(missing, [])

    def test_named_scripts_and_templates_exist(self) -> None:
        text = (LIFECYCLE / "SKILL.md").read_text(encoding="utf-8")
        scripts = set(re.findall(r"scripts/(harness_[a-z_]+\.py)", text))
        self.assertTrue(scripts)
        for name in scripts:
            self.assertTrue((ROOT / "scripts" / name).is_file(), name)
        for name in re.findall(r"templates/([a-z-]+\.md)", text):
            self.assertTrue((LIFECYCLE / "templates" / name).is_file(), name)


class GatesNotRoutesTests(unittest.TestCase):
    def test_main_text_names_no_routed_skill(self) -> None:
        names = routed_names() - PHASES
        text = (LIFECYCLE / "SKILL.md").read_text(encoding="utf-8")
        tokens = set(re.findall(r"`[/$]?([A-Za-z0-9:_-]+)`", text))
        tokens |= set(re.findall(r"(?<![\w/.])[/$]([a-z][a-z0-9-]+)\b", text))
        named = sorted(t for t in tokens if t in names or t.split(":")[-1] in names)
        self.assertEqual(named, [], "name skills in references/skill-map.md, not in SKILL.md")

    def test_skill_map_and_json_agree(self) -> None:
        names = routed_names()
        text = SKILL_MAP.read_text(encoding="utf-8")
        for name in names:
            if name in {"code-review-built-in", "claude-in-chrome"}:
                continue
            self.assertTrue(f"`{name}`" in text or f"`/{name}`" in text, f"{name} is not in skill-map.md")
        table_lines = [line for line in text.splitlines() if line.startswith("|")]
        unknown = set()
        for line in table_lines:
            for token in re.findall(r"`([^`]+)`", line):
                bare = token.lstrip("/$").split(":")[-1]
                if re.fullmatch(r"[a-z][a-z0-9-]*", bare) and bare not in names | MAP_NON_SKILL_TOKENS:
                    unknown.add(token)
        self.assertEqual(unknown, set(), "add each skill-map name to routed-skills.json")

    def test_every_entry_has_source_license_invocation(self) -> None:
        for entry in routed()["entries"]:
            for key in ("name", "stage", "source", "license", "user_invoked_only", "invoke", "verified_on"):
                self.assertIn(key, entry, entry.get("name"))
            self.assertTrue(entry["source"] and entry["license"], entry["name"])
            self.assertEqual(set(entry["invoke"]), set(entry["verified_on"]), entry["name"])
            self.assertTrue(set(entry["invoke"]) <= {"codex", "claude-code"}, entry["name"])

    def test_user_invoked_only_matches_upstream(self) -> None:
        data = routed()
        self.assertEqual(set(data["matt"]["user_invoked_only"]), MATT_USER_INVOKED_ONLY)
        for entry in data["entries"]:
            if entry["source"].startswith("mattpocock/skills@"):
                self.assertEqual(entry["user_invoked_only"], entry["name"] in MATT_USER_INVOKED_ONLY, entry["name"])
        text = SKILL_MAP.read_text(encoding="utf-8")
        for name in MATT_USER_INVOKED_ONLY & routed_names():
            bare = re.findall(r"`" + re.escape(name) + r"`", text)
            self.assertEqual(bare, [], f"{name} is user-invoked only: write it as `/{name}`")

    def test_pstack_entries_are_the_five_verification_skills(self) -> None:
        pstack = {e["name"] for e in routed()["entries"] if e["source"].startswith("cursor/plugins@")}
        self.assertEqual(pstack, {
            "principle-prove-it-works", "create-verification-skill", "maintain-verification-skill",
            "create-formal-verification-skill", "maintain-formal-verification-skill",
        })
        for entry in routed()["entries"]:
            if entry["name"] in pstack:
                self.assertTrue(entry["user_invoked_only"])
                self.assertNotIn("pstack:", json.dumps(entry["invoke"]))


class ValidatorTests(unittest.TestCase):
    def test_completion_samples(self) -> None:
        result = run(str(LIFECYCLE / "evals" / "validate_completion_output.py"),
                     "--evals", str(LIFECYCLE / "evals" / "evals.json"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('"sample_count": 4', result.stdout)

    def test_completion_validator_rejects_bad_sample(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "s.json"
            sample.write_text(json.dumps({"completion_claim_class": "implemented_or_fixed", "result": "x",
                                          "scope_and_constraints": ["x"], "verification_receipt": {},
                                          "remaining_risk_or_next_action": None}))
            result = run(str(LIFECYCLE / "evals" / "validate_completion_output.py"), "--sample", str(sample))
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing receipt fields", result.stderr)

    def test_scoring_contract(self) -> None:
        result = run(str(COMMITTEE / "scripts" / "validate_scoring_contract.py"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PASS", result.stdout)

    def test_scoring_contract_reads_only_its_skill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "committee-review-loop"
            (root / "evals").mkdir(parents=True)
            (root / "SKILL.md").write_text((COMMITTEE / "SKILL.md").read_text(encoding="utf-8"))
            (root / "evals" / "evals.json").write_text((COMMITTEE / "evals" / "evals.json").read_text(encoding="utf-8"))
            ok = run(str(COMMITTEE / "scripts" / "validate_scoring_contract.py"), "--committee-root", str(root))
            (root / "SKILL.md").write_text("---\nname: x\n---\n")
            bad = run(str(COMMITTEE / "scripts" / "validate_scoring_contract.py"), "--committee-root", str(root))
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("missing scoring-contract term", bad.stderr)

    def test_requirements_template_validates(self) -> None:
        result = run("scripts/harness_requirements.py", "validate",
                     str(LIFECYCLE / "templates" / "harness-requirements.md"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_context_policy_examples_validate(self) -> None:
        text = (LIFECYCLE / "references" / "agent-team-context-policy.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```json\n(.*?)```", text, re.S)
        self.assertGreaterEqual(len(blocks), 2)
        with tempfile.TemporaryDirectory() as tmp:
            for index, block in enumerate(blocks):
                plan = Path(tmp) / f"plan{index}.json"
                plan.write_text(block)
                result = run("scripts/harness_agent_team.py", "validate", str(plan), "--repo-root", str(ROOT))
                self.assertEqual(result.returncode, 0, f"example {index}: {result.stdout}{result.stderr}")


if __name__ == "__main__":
    unittest.main()
