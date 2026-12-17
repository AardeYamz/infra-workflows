import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location("bump_table", Path(__file__).parent.parent / ".github" / "bump_table.py")
bump_table = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bump_table)


def job(name, status="completed", conclusion="success", attempt=1, job_id=1):
    return {"id": job_id, "name": f"bump ({name})", "status": status, "conclusion": conclusion, "run_attempt": attempt}


class RowsTest(unittest.TestCase):
    def test_statuses(self):
        jobs = [job("a"), job("b", "in_progress", None), job("c", "queued", None), job("d", conclusion="failure")]
        got = bump_table.rows("abcde", jobs, lambda _: None)
        self.assertEqual([status for _, status, _ in got], ["done", "running", "pending", "failed", "pending"])

    def test_a_job_carried_over_to_a_rerun_keeps_its_row(self):
        jobs = [job("a", job_id=1), job("a", attempt=2, job_id=2)]
        got = bump_table.rows("a", jobs, {1: {"pr": "7", "sha": "abc"}}.get)
        self.assertEqual(got, [("a", "done", {"pr": "7", "sha": "abc"})])


class TableTest(unittest.TestCase):
    def test_placeholder_no_pr_and_full_links(self):
        body = bump_table.table(
            [("a", "pending", None), ("b", "done", {"pr": "", "sha": ""}),
             ("c", "done", {"pr": "7", "sha": "1234567890"})], "https://gh/o", "v1.2.3", "https://run", "5")
        self.assertIn("| [a](https://gh/o/a) | - | - | pending |", body)
        self.assertIn("| [b](https://gh/o/b) | none | - | done |", body)
        self.assertIn("[#7](https://gh/o/c/pull/7) | [`1234567`](https://gh/o/c/commit/1234567890) | done |", body)


class PublishTest(unittest.TestCase):
    def publish(self, issues, run_id="5"):
        with mock.patch.object(bump_table, "lines", return_value=issues), \
                mock.patch.object(bump_table, "api") as api:
            bump_table.publish("o/r", "<!-- run:5 -->\nnew", run_id)
        return [call.args[0] for call in api.call_args_list]

    def test_opens_the_issue_once_then_edits_it(self):
        self.assertEqual(self.publish([]), ["repos/o/r/issues"])
        self.assertEqual(self.publish([{"number": 3, "body": "<!-- run:4 -->\nold"}]), ["repos/o/r/issues/3"])

    def test_an_older_run_leaves_a_newer_table_alone(self):
        self.assertEqual(self.publish([{"number": 3, "body": "<!-- run:6 -->\nnewer"}]), [])


class MainTest(unittest.TestCase):
    def test_the_summary_is_written_even_when_the_issue_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary = os.path.join(tmp, "summary.md")
            env = {"REPO": "o/r", "RUN_ID": "5", "TAG": "v1", "REPOS": '[{"repo":"a"}]',
                   "SERVER_URL": "https://gh", "GITHUB_STEP_SUMMARY": summary}
            refused = bump_table.subprocess.CalledProcessError(1, "gh", stderr="refused")
            with mock.patch.dict(os.environ, env), mock.patch.object(bump_table, "read_jobs", return_value=[]), \
                    mock.patch.object(bump_table, "publish", side_effect=refused), \
                    self.assertRaises(bump_table.subprocess.CalledProcessError):
                bump_table.main(watch=False)
            self.assertIn("| pending |", Path(summary).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
