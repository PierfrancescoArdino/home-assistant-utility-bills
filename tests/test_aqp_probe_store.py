"""Local state storage is encrypted, expiring, and consumed once."""
import os
from pathlib import Path
import tempfile
import time
from unittest import TestCase
from unittest.mock import patch

from tools import aqp_probe_store as store

PHRASE = "synthetic local test phrase"


class TestProbeStore(TestCase):
    def state(self):
        return {"expires": time.time() + 120, "csrf": "synthetic-only-token"}

    def test_roundtrip_and_wrong_phrase(self):
        value = self.state()
        blob = store.seal(value, PHRASE)
        self.assertNotIn(b"synthetic-only-token", blob)
        self.assertEqual(store.unseal(blob, PHRASE), value)
        with self.assertRaises(ValueError):
            store.unseal(blob, "incorrect local phrase")
        with self.assertRaises(ValueError):
            store.unseal(blob[:-2] + b"xx", PHRASE)

    def test_expired_state(self):
        value = self.state()
        value["expires"] = time.time() - 1
        with self.assertRaises(ValueError):
            store.unseal(store.seal(value, PHRASE), PHRASE)

    def test_local_file_permissions_and_consumption(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.enc"
            with patch.object(Path, "home", return_value=Path(directory)):
                value = self.state()
                store.save(path, value, PHRASE)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                with self.assertRaises(FileExistsError):
                    store.save(path, value, PHRASE)
                with self.assertRaises(ValueError):
                    store.consume(path, "incorrect local phrase")
                self.assertTrue(path.exists())
                self.assertEqual(store.consume(path, PHRASE), value)
                self.assertFalse(path.exists())

    def test_reject_insecure_file_and_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.enc"
            link = Path(directory) / "link.enc"
            with patch.object(Path, "home", return_value=Path(directory)):
                store.save(path, self.state(), PHRASE)
                os.chmod(path, 0o644)
                with self.assertRaises(ValueError):
                    store.consume(path, PHRASE)
                os.chmod(path, 0o600)
                link.symlink_to(path)
                with self.assertRaises(OSError):
                    store.consume(link, PHRASE)
                self.assertTrue(path.exists())
