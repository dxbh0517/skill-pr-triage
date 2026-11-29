import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "pr-triage" / "scripts"))
import classify  # noqa: E402

HEAD = "a" * 40
OLD = "b" * 40


def check(name, conclusion="SUCCESS", status="COMPLETED"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


def comment(cid, who, body, **extra):
    c = {"id": cid, "author": {"login": who}, "body": body}
    c.update(extra)
    return c


def review(rid, who, state="COMMENTED", body="", oid=HEAD):
    return {"id": rid, "author": {"login": who}, "state": state, "body": body, "commit": {"oid": oid}}


def pr(**over):
    base = {
        "state": "OPEN",
        "headRefOid": HEAD,
        "mergeStateStatus": "CLEAN",
        "mergeable": "MERGEABLE",
        "statusCheckRollup": [check("test")],
        "reviews": [],
        "comments": [],
    }
    base.update(over)
    return base


def cls(data, last=None, optional=()):
    return classify.classify(data, last, set(optional))["class"]


VERCEL_READY = (
    "[vc]: #abc\n| Name | Status |\n| --- | --- |\n| app | ✅ Ready ([Inspect](https://vercel.com/x)) |"
)
VERCEL_FAILED = (
    "[vc]: #abc\n| Name | Status |\n| --- | --- |\n| app | ❌ Failed ([Inspect](https://vercel.com/x)) |"
)


class ClassTests(unittest.TestCase):
    def test_done_merged(self):
        self.assertEqual(cls(pr(state="MERGED")), "done")

    def test_done_closed_beats_everything(self):
        data = pr(state="CLOSED", mergeStateStatus="DIRTY", statusCheckRollup=[check("test", "FAILURE")])
        self.assertEqual(cls(data), "done")

    def test_rebase_behind(self):
        self.assertEqual(cls(pr(mergeStateStatus="BEHIND")), "rebase")

    def test_rebase_conflicting_beats_ci_fail(self):
        data = pr(mergeable="CONFLICTING", mergeStateStatus="DIRTY",
                  statusCheckRollup=[check("test", "FAILURE")])
        self.assertEqual(cls(data), "rebase")

    def test_ci_fail_check_run(self):
        result = classify.classify(pr(statusCheckRollup=[check("test", "FAILURE"), check("lint")]))
        self.assertEqual(result["class"], "ci-fail")
        self.assertIn("test", result["reason"])

    def test_ci_fail_status_context(self):
        data = pr(statusCheckRollup=[{"__typename": "StatusContext", "context": "ci/build", "state": "ERROR"}])
        self.assertEqual(cls(data), "ci-fail")

    def test_ci_fail_beats_finding(self):
        data = pr(statusCheckRollup=[check("test", "TIMED_OUT")],
                  comments=[comment("c1", "alice", "this breaks login")])
        self.assertEqual(cls(data), "ci-fail")

    def test_optional_check_failure_ignored(self):
        data = pr(statusCheckRollup=[check("test"), check("lighthouse", "FAILURE")])
        self.assertEqual(cls(data, optional=["lighthouse"]), "green")

    def test_deploy_bot_failed_deployment_is_ci_fail(self):
        data = pr(comments=[comment("c1", "vercel", VERCEL_FAILED)])
        self.assertEqual(cls(data), "ci-fail")

    def test_netlify_failed_deploy_is_ci_fail(self):
        data = pr(comments=[comment("c1", "netlify[bot]", "Deploy Preview for site failed. Build logs: ...")])
        self.assertEqual(cls(data), "ci-fail")

    def test_finding_review_bot(self):
        data = pr(reviews=[review("r1", "coderabbitai[bot]", body="Possible null deref in auth.ts:12")])
        result = classify.classify(data)
        self.assertEqual(result["class"], "finding")
        self.assertIn("review bot", result["reason"])

    def test_finding_human_comment(self):
        data = pr(comments=[comment("c1", "alice", "Why did this change?")])
        self.assertEqual(cls(data), "finding")

    def test_finding_beats_green(self):
        data = pr(reviews=[review("r1", "bob", "CHANGES_REQUESTED", "rename this")])
        self.assertEqual(cls(data), "finding")

    def test_green_all_passed(self):
        data = pr(statusCheckRollup=[check("test"), check("lint", "SKIPPED"), check("x", "NEUTRAL")])
        self.assertEqual(cls(data), "green")

    def test_green_no_checks(self):
        self.assertEqual(cls(pr(statusCheckRollup=[])), "green")

    def test_noise_vercel_ready(self):
        data = pr(statusCheckRollup=[check("test", None, "IN_PROGRESS")],
                  comments=[comment("c1", "vercel[bot]", VERCEL_READY)])
        self.assertEqual(cls(data), "noise")

    def test_noise_summary_bot(self):
        data = pr(statusCheckRollup=[check("test", None, "QUEUED")],
                  comments=[comment("c1", "codecov[bot]", "Coverage 80% :x: patch missing lines")])
        self.assertEqual(cls(data), "noise")

    def test_noise_github_actions_deploy_summary(self):
        data = pr(statusCheckRollup=[check("test", None, "IN_PROGRESS")],
                  comments=[comment("c1", "github-actions[bot]", "Preview deployed to https://pr-4.example.dev")])
        self.assertEqual(cls(data), "noise")

    def test_noise_pending_checks_only(self):
        self.assertEqual(cls(pr(statusCheckRollup=[check("test", None, "IN_PROGRESS")])), "noise")

    def test_noise_own_and_minimized_comments(self):
        data = pr(statusCheckRollup=[check("test", None, "QUEUED")],
                  comments=[comment("c1", "me", "done", viewerDidAuthor=True),
                            comment("c2", "alice", "old", isMinimized=True)])
        self.assertEqual(cls(data), "noise")

    def test_noise_bare_approval(self):
        data = pr(statusCheckRollup=[check("test", None, "QUEUED")],
                  reviews=[review("r1", "alice", "APPROVED")])
        self.assertEqual(cls(data), "noise")


class StaleAndHandledTests(unittest.TestCase):
    def test_review_on_stale_sha_is_noise(self):
        data = pr(statusCheckRollup=[check("test", None, "IN_PROGRESS")],
                  reviews=[review("r1", "greptile-apps[bot]", body="bug here", oid=OLD)])
        result = classify.classify(data)
        self.assertEqual(result["class"], "noise")
        self.assertIn("old commit", result["reason"])

    def test_stale_review_does_not_block_green(self):
        data = pr(reviews=[review("r1", "greptile-apps[bot]", body="bug here", oid=OLD)])
        self.assertEqual(cls(data), "green")

    def test_handled_comment_is_noise_until_edited(self):
        data = pr(statusCheckRollup=[check("test", None, "IN_PROGRESS")],
                  comments=[comment("c1", "vercel", VERCEL_READY)])
        snap = classify.classify(data)["snapshot"]
        self.assertEqual(cls(data, snap), "noise")
        # Vercel edits its comment in place: same id, new body reporting a failure.
        data["comments"][0]["body"] = VERCEL_FAILED
        self.assertEqual(cls(data, snap), "ci-fail")

    def test_handled_finding_then_green(self):
        data = pr(reviews=[review("r1", "alice", body="nit")])
        first = classify.classify(data)
        self.assertEqual(first["class"], "finding")
        second = classify.classify(data, first["snapshot"])
        self.assertEqual(second["class"], "green")
        self.assertEqual(cls(data, second["snapshot"]), "noise")

    def test_handled_ci_fail_same_head_is_noise(self):
        data = pr(statusCheckRollup=[check("test", "FAILURE")])
        snap = classify.classify(data)["snapshot"]
        self.assertEqual(cls(data, snap), "noise")

    def test_same_failure_on_new_head_is_ci_fail(self):
        data = pr(statusCheckRollup=[check("test", "FAILURE")])
        snap = classify.classify(data)["snapshot"]
        data["headRefOid"] = "c" * 40
        self.assertEqual(cls(data, snap), "ci-fail")

    def test_green_on_new_head_after_green(self):
        snap = classify.classify(pr())["snapshot"]
        self.assertEqual(cls(pr(headRefOid="c" * 40), snap), "green")


class CheckResultTests(unittest.TestCase):
    def test_check_run_with_context_field(self):
        c = {"__typename": "CheckRun", "name": "ci", "context": "x", "status": "IN_PROGRESS", "conclusion": ""}
        self.assertEqual(classify.check_result(c), "pending")

    def test_typename_less_check_run(self):
        c = {"name": "ci", "context": "x", "status": "COMPLETED", "conclusion": "FAILURE"}
        self.assertEqual(classify.check_result(c), "fail")

    def test_typename_less_status_context(self):
        self.assertEqual(classify.check_result({"context": "ci", "state": "FAILURE"}), "fail")


class GreenHeadTests(unittest.TestCase):
    def test_green_records_head(self):
        r = classify.classify(pr(statusCheckRollup=[check("ci")]))
        self.assertEqual(r["snapshot"]["green_head"], HEAD)
        self.assertIn(f"(head {HEAD})", r["reason"])

    def test_green_state_with_different_head_not_handled(self):
        snap = classify.classify(pr(statusCheckRollup=[check("ci")]))["snapshot"]
        new = "d" * 40
        r = classify.classify(pr(headRefOid=new, statusCheckRollup=[check("ci")]), snap)
        self.assertEqual(r["class"], "green")
        self.assertNotIn("already handled", r["reason"])


class CliTests(unittest.TestCase):
    def run_cli(self, *args, stdin=None):
        out = io.StringIO()
        old = sys.stdin
        try:
            if stdin is not None:
                sys.stdin = io.StringIO(stdin)
            with redirect_stdout(out):
                code = classify.main(list(args))
        finally:
            sys.stdin = old
        return code, out.getvalue()

    def test_stdin_prints_class_and_reason(self):
        code, out = self.run_cli(stdin=json.dumps(pr(state="MERGED")))
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "done: PR merged")

    def test_file_save_and_last_handled_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = os.path.join(tmp, "pr.json")
            state = os.path.join(tmp, "state.json")
            Path(data).write_text(json.dumps(pr(comments=[comment("c1", "alice", "fix this")])))
            code, out = self.run_cli("--file", data, "--last-handled", state, "--save", state)
            self.assertEqual((code, out.split(":")[0]), (0, "finding"))
            code, out = self.run_cli("--file", data, "--last-handled", state, "--save", state, "--json")
            self.assertEqual(json.loads(out)["class"], "green")

    def test_bad_json_exits_2(self):
        with redirect_stdout(io.StringIO()), open(os.devnull, "w") as devnull:
            old = sys.stderr
            sys.stderr = devnull
            try:
                code, _ = self.run_cli(stdin="not json")
            finally:
                sys.stderr = old
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
