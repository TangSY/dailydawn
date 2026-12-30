import os
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import issue

DAY = "2027-01-01"
CREATED = DAY + "T00:00:20Z"
NOW = datetime(2027, 1, 1, 1, tzinfo=timezone.utc)


@patch.dict(os.environ, GITHUB_EVENT_NAME="workflow_dispatch")
class IssueTest(unittest.TestCase):
    def test_delayed_native(self):
        with patch.dict(os.environ, GITHUB_EVENT_NAME="schedule"):
            with self.assertRaises(ValueError):
                issue.current_issue("", CREATED, NOW)
            self.assertEqual(issue.current_issue("", DAY + "T00:37:00Z", NOW), DAY)

    def test_duplicate_gate(self):
        with TemporaryDirectory(dir=issue.ROOT) as root:
            base = Path(root)
            output = base / "gate"
            with patch.object(issue, "ROOT", base), patch.object(issue, "today", return_value=DAY), patch.dict(
                os.environ, GITHUB_OUTPUT=str(output), GITHUB_ENV=str(base / "env"),
            ):
                issue.main("gate")
                for path in issue.paths(base, DAY):
                    path.parent.mkdir(parents=True)
                    path.write_text("content")
                issue.main("gate")
                self.assertEqual(output.read_text().splitlines(), ["generate=true", "generate=false"])

    def test_date(self):
        for value in (None, "", DAY):
            self.assertEqual(issue.current_issue(value, CREATED, NOW), DAY)

    def test_replay(self):
        for request, created, now in [
            ("2027-01-02", CREATED, NOW),
            (None, CREATED, NOW.replace(day=2)),
            (DAY, CREATED, NOW.replace(hour=16)),
            (None, CREATED, NOW.replace(hour=0)),
            (None, "2026-12-30T00:00:20Z", datetime(2026, 12, 30, 2, tzinfo=timezone.utc)),
        ]:
            with self.assertRaises(ValueError):
                issue.current_issue(request, created, now)

    def test_pair(self):
        with TemporaryDirectory(dir=issue.ROOT) as root:
            base = Path(root)
            self.assertFalse(issue.published(base, DAY))
            zh, en = issue.paths(base, DAY)
            for path in (zh, en):
                path.parent.mkdir(parents=True)
            zh.write_text("test")
            with self.assertRaises(ValueError):
                issue.published(base, DAY)
            en.write_text(" ")
            with self.assertRaises(ValueError):
                issue.published(base, DAY)
            en.write_text("test")
            self.assertTrue(issue.published(base, DAY))

    def test_only_new_main_push(self):
        update = " \tHEAD:refs/heads/main\tabc1234..def5678"
        issue.check_receipt(f"To origin\n{update}\nDone\n")
        for receipt in ("", "Done", update + "\n" + update, update.replace("main", "other"),
                        "=\tHEAD:refs/heads/main\t[up to date]", "+" + update[1:], "*" + update[1:]):
            with self.subTest(receipt=receipt), self.assertRaises(issue.IssueError):
                issue.check_receipt(receipt)

    def test_invalid_report(self):
        doc = {"markdown": "test"}
        issue.validate({"zh": doc, "en": doc})
        for reports in ({}, {"zh": doc}, {"zh": doc, "en": {"markdown": " "}}):
            with self.assertRaises(ValueError):
                issue.validate(reports)

    @patch.dict(os.environ, WEBHOOK_URL="https://dailydawn.dev/api/webhook/new-report", WEBHOOK_SECRET="fixture")
    @patch.object(issue, "SUMMARY")
    @patch.object(issue, "HTTPSConnection")
    def test_receipt(self, connect, summary):
        summary.is_file.return_value = False
        connection = connect.return_value
        response = connection.getresponse.return_value
        for status, data in [(302, b""), (500, b""), (200, b"{}"), (200, b'{"queued":-1}')]:
            response.status = status
            response.read.return_value = data
            with self.assertRaises(ValueError):
                issue.notify(DAY)
        response.read.return_value = b'{"queued":0}'
        issue.notify(DAY)
        self.assertEqual(connection.request.call_count, 5)
        connection.getresponse.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            issue.notify(DAY)
        self.assertEqual(connection.request.call_count, 6)

    @patch.dict(os.environ, WEBHOOK_URL="https://example.invalid/api/webhook/new-report", WEBHOOK_SECRET="fixture")
    @patch.object(issue, "HTTPSConnection")
    def test_wrong_target(self, connect):
        with self.assertRaises(ValueError):
            issue.notify(DAY)
        connect.assert_not_called()
