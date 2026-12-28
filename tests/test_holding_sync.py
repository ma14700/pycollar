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
