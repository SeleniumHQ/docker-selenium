import importlib.util
import json
import pathlib
import sys
import tempfile
import unittest

SCRIPTS = pathlib.Path(__file__).parents[2] / "scripts" / "scan_images"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("scout_issue", SCRIPTS / "scout_issue.py")
si = importlib.util.module_from_spec(spec)
spec.loader.exec_module(si)


def rule(rule_id, purl, score="7.5", fixed="1.2.4", withdrawn=False):
    return {
        "id": rule_id,
        "helpUri": f"https://scout.docker.com/v/{rule_id}",
        "help": {"text": "(This report has been withdrawn with reason: invalid)" if withdrawn else "details"},
        "properties": {"purls": [purl], "fixed_version": fixed, "security-severity": score},
    }


def sarif(*rules):
    results = [{"ruleId": r["id"], "message": {"text": r["id"]}} for r in rules]
    return {"runs": [{"tool": {"driver": {"rules": list(rules)}}, "results": results}]}


class ScoutIssueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        self.reports = self.dir / "reports"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, image, payload):
        path = self.reports / f"scout-{image}" / f"scout-{image}.sarif"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload))

    def run_cli(self, previous=None):
        out = self.dir / "out"
        args = ["--reports", str(self.reports), "--out", str(out), "--run-url", "https://run/1"]
        if previous is not None:
            prev = self.dir / "previous.md"
            prev.write_text(previous)
            args += ["--previous", str(prev)]
        code = si.main(args)
        return (
            code,
            (out / "body.md").read_text(),
            (out / "comment.md").read_text(),
            (out / "state.txt").read_text().strip(),
        )

    def test_merges_images_and_sorts_worst_first(self):
        critical = rule("CVE-2026-0001", "pkg:deb/ubuntu/openssl@3.0.2?arch=amd64", score="9.8")
        low = rule("CVE-2026-0002", "pkg:pypi/setuptools@70.3.0", score="2.0")
        self.write("base", sarif(critical, low))
        self.write("hub", sarif(critical))
        code, body, comment, state = self.run_cli()
        self.assertEqual((code, state), (0, "open"))
        self.assertLess(body.index("CVE-2026-0001"), body.index("CVE-2026-0002"))
        self.assertIn("| critical | `openssl` 3.0.2 (deb) | 1.2.4 | all 2 |", body)
        self.assertIn("| low | `setuptools` 70.3.0 (pypi) | 1.2.4 | `base` |", body)
        self.assertIn(si.MARKER, body)
        self.assertEqual(comment, "", "a first report has nothing to compare with, so no comment")

    def test_withdrawn_advisories_are_dropped(self):
        self.write("base", sarif(rule("GHSA-xxxx", "pkg:golang/x@1.0", withdrawn=True)))
        code, body, _, state = self.run_cli()
        self.assertEqual((code, state), (0, "clean"))
        self.assertNotIn("GHSA-xxxx", body)

    def test_new_and_resolved_findings_are_commented(self):
        old = rule("CVE-2026-0001", "pkg:pypi/a@1.0")
        self.write("base", sarif(old))
        _, first_body, _, _ = self.run_cli()
        self.write("base", sarif(rule("CVE-2026-0003", "pkg:pypi/b@2.0")))
        _, body, comment, _ = self.run_cli(previous=first_body)
        self.assertIn("**1 new fixable vulnerability**", comment)
        self.assertIn("CVE-2026-0003", comment)
        self.assertIn("1 previously reported finding is no longer present.", comment)
        self.assertIn("CVE-2026-0003](https://scout.docker.com/v/CVE-2026-0003) 🆕", body)

    def test_unchanged_findings_post_no_comment(self):
        self.write("base", sarif(rule("CVE-2026-0001", "pkg:pypi/a@1.0")))
        _, first_body, _, _ = self.run_cli()
        _, _, comment, _ = self.run_cli(previous=first_body)
        self.assertEqual(comment, "")

    def test_no_reports_is_an_error_not_clean(self):
        self.reports.mkdir()
        code, body, _, state = self.run_cli()
        self.assertEqual((code, state, body), (1, "error", ""))

    def test_nearly_all_images_lists_the_exceptions(self):
        shared = rule("CVE-2026-0001", "pkg:pypi/a@1.0")
        for image in ["base", "hub", "router", "distributor", "sessions", "video", "event-bus"]:
            self.write(image, sarif(shared))
        self.write("keda-external-scaler", sarif())
        _, body, _, _ = self.run_cli()
        self.assertIn("all 8 except `keda-external-scaler`", body)

    def test_body_stays_under_the_issue_size_limit(self):
        rules = [rule(f"CVE-2026-{n:05d}", f"pkg:pypi/package-{n}@1.0") for n in range(3000)]
        self.write("base", sarif(*rules))
        _, body, _, _ = self.run_cli()
        self.assertLess(len(body), 65536)
        self.assertIn("more rows left out", body)


if __name__ == "__main__":
    unittest.main()
