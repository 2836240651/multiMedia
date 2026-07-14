import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils import content_schema


class TestContentSchema(unittest.TestCase):
    def test_init_creates_tables(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            db = Path(tmp) / "database.db"
            with patch.object(content_schema, "DB_PATH", db):
                content_schema.init_content_schema()
            with sqlite3.connect(db) as conn:
                names = {
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
            self.assertIn("content_works", names)
            self.assertIn("content_sync_jobs", names)


if __name__ == "__main__":
    unittest.main()
