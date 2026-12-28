import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from server.routers import holding_sync as sync


class HoldingSyncTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "sync" / "holdings.json"
        self.enterContext(patch.object(sync, "FILE", self.path))
        self.item = dict(id="1", symbol="JM2705", provider="tqsdk", strategy="C1",
                         price=1200, lots=1, side=-1, tick=.5, entry_time="2026-01-01 09:00")

    def test_roundtrip_and_stale_save(self):
        self.assertEqual(sync.preview().holdings, [])
        data = dict(version=1, saved_at=None, holdings=[dict(self.item, account="excluded")])
        saved = sync.save(sync.Snapshot(**data))
        self.assertEqual(sync.preview(), saved)
        self.assertNotIn("excluded", self.path.read_text())
        with self.assertRaises(HTTPException) as caught:
            sync.save(sync.Snapshot(**data))
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(sync.preview(), saved)

    def test_entry_reason(self):
        self.assertEqual(sync.Holding(**self.item).entry_reason, "")
        note = "回踩企稳，收阳"
        sync.save(sync.Snapshot(version=1, saved_at=None, holdings=[dict(self.item, entry_reason=note)]))
        self.assertEqual(sync.preview().holdings[0].entry_reason, note)

    def test_invalid_record_or_duplicates(self):
        for items in [[self.item, self.item], [dict(self.item, lots=0)],
                      [dict(self.item, entry_time="2026-02-30 09:00")]]:
            with self.assertRaises(ValidationError):
                sync.Snapshot(version=1, saved_at=None, holdings=items)

    def test_corrupt_file_protected(self):
        self.path.parent.mkdir()
        self.path.write_text("{")
        with self.assertRaises(HTTPException):
            sync.save(sync.Snapshot(version=1, saved_at=None, holdings=[]))
        self.assertEqual(self.path.read_text(), "{")

    def init_repo(self):
        root = self.path.parents[1]
        self.enterContext(patch.object(sync, "REPO", str(root / "remote.git")))
        git = sync.git
        git("init", "-b", "master")
        git("config", "user.name", "Test")
        git("config", "user.email", "test@example.org")
        git("init", "--bare", "-b", "master", sync.REPO)
        git("remote", "add", "origin", sync.REPO)
        sync.save(sync.Snapshot(version=1, saved_at=None, holdings=[]))
        git("add", sync.TRACKED)
        git("commit", "-m", "Initial")
        git("push", "origin", "master")
        (root / "other.txt").write_text("private")
        git("add", "other.txt")
        data = sync.preview()
        data.holdings.append(sync.Holding(**self.item))
        return data

    def test_push_only_holdings_then_noop_and_retry(self):
        data = self.init_repo()
        result = sync.publish(data)
        self.assertTrue(result["pushed"])
        self.assertEqual(sync.git("diff", "--cached", "--name-only"), "other.txt")
        self.assertEqual(sync.git("ls-tree", "-r", "--name-only", "origin/master"), sync.TRACKED)
        self.assertFalse(sync.publish(sync.preview())["pushed"])
        data = sync.preview()
        data.holdings.clear()
        sync.save(data)
        sync.git("commit", "--only", "-m", sync.SUBJECT, "--", sync.TRACKED)
        self.assertTrue(sync.publish(sync.preview())["pushed"])
        self.assertEqual(sync.git("rev-parse", "HEAD"), sync.git("rev-parse", "origin/master"))

    def test_reject_unrelated_unpushed_commit(self):
        data = self.init_repo()
        sync.git("commit", "-m", "Private")
        with self.assertRaises(HTTPException) as caught:
            sync.publish(data)
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(sync.preview().holdings, [])

    def test_remote_ahead_keeps_local_file(self):
        data = self.init_repo()
        git = sync.git
        git("clone", sync.REPO, "home")
        git("-C", "home", "-c", "user.name=Test", "-c", "user.email=test@example.org",
            "commit", "--allow-empty", "-m", "Home change")
        git("-C", "home", "push", "origin", "master")
        with self.assertRaises(HTTPException) as caught:
            sync.publish(data)
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(sync.preview().holdings, [])
