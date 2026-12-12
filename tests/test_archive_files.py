"""Filesystem tests on temporary user directories, no HA or real bills."""

import importlib.util
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "archive_files",
    Path(__file__).resolve().parents[1]
    / "custom_components/energy_insights/archive_files.py",
)
files = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = files
spec.loader.exec_module(files)

ORIGINAL = b"\xef\xbb\xbfmonth;value\r\n2026-09;1,02\r\n"
ADDED = b"2026-10;0,00\r\n"


class FileTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.archive = files.ArchiveFiles(Path(temp.name))
        self.source = self.archive.source
        self.target = self.archive.destination
        self.source.write_bytes(ORIGINAL)

    def migrate(self):
        return self.archive.migrate(lambda raw: self.assertEqual(raw, ORIGINAL))

    def test_backup_first_copy_and_idempotent_retry(self):
        publish = files._publish

        def interrupted(path, data):
            if path == self.target:
                raise OSError("disk full")
            publish(path, data)

        with patch.object(files, "_publish", interrupted), self.assertRaises(OSError):
            self.migrate()
        self.assertFalse(self.target.exists())
        (backup,) = self.archive.backups.glob("*.csv")
        self.assertEqual(backup.read_bytes(), ORIGINAL)
        self.assertIn(files.checksum(ORIGINAL), backup.name)
        first = self.migrate()
        self.assertEqual(first.sha256, first.source_sha256)
        with patch.object(files, "_publish", side_effect=AssertionError):
            self.assertEqual(first, self.migrate())
        self.assertEqual(self.source.read_bytes(), ORIGINAL)
        self.assertEqual(self.target.read_bytes(), ORIGINAL)

    def test_existing_destination_only_and_missing_both(self):
        self.source.rename(self.source.with_suffix(".offline"))
        with self.assertRaisesRegex(files.ArchiveError, "archive_missing"):
            self.migrate()
        self.target.write_bytes(ORIGINAL)
        self.assertIsNone(self.migrate().source_sha256)
        self.assertFalse(self.source.exists())

    def test_conflicts_and_corrupt_backup_are_never_overwritten(self):
        self.archive.directory.mkdir()
        self.target.write_bytes(ADDED)
        with self.assertRaisesRegex(files.ArchiveError, "destination_conflict"):
            self.migrate()
        self.assertEqual(self.target.read_bytes(), ADDED)
        self.target.write_bytes(ORIGINAL)
        self.migrate()
        (backup,) = self.archive.backups.glob("*.csv")
        backup.write_bytes(b"damaged")
        with self.assertRaisesRegex(files.ArchiveError, "backup_conflict"):
            self.migrate()
        self.assertEqual(backup.read_bytes(), b"damaged")

    def test_no_overwrite_if_other_writer_creates_destination(self):
        with self.assertRaises(FileExistsError):
            files._publish(self.source, ADDED)
        self.assertEqual(self.source.read_bytes(), ORIGINAL)

    def test_verify_failure_and_interrupted_replace(self):
        snapshot = self.migrate()
        with (
            patch.object(files.os, "replace", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.archive.append(snapshot, ORIGINAL + ADDED)
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        self.assertFalse(list(self.archive.directory.glob(".archive-*")))
        with (
            patch.object(files.os, "fsync", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.archive.append(snapshot, ORIGINAL + ADDED)
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        self.archive.append(snapshot, ORIGINAL + ADDED)
        self.assertEqual(self.target.read_bytes(), ORIGINAL + ADDED)
        with self.assertRaisesRegex(files.ArchiveError, "archive_changed"):
            self.archive.append(snapshot, ORIGINAL + ADDED)
        self.assertEqual(self.source.read_bytes(), ORIGINAL)

    def test_refuse_mutated_original_or_destination_and_edits(self):
        snapshot = self.migrate()
        with self.assertRaisesRegex(files.ArchiveError, "not_an_append"):
            self.archive.append(snapshot, ADDED)
        for file in (self.source, self.target):
            file.write_bytes(ORIGINAL + b"drift")
            with self.assertRaisesRegex(files.ArchiveError, "archive_changed"):
                self.archive.append(snapshot, ORIGINAL + ADDED)
            file.write_bytes(ORIGINAL)

    def test_nonblocking_directory_lock(self):
        with (
            self.archive._locked(),
            ThreadPoolExecutor(max_workers=1) as pool,
            self.assertRaisesRegex(files.ArchiveError, "archive_busy"),
        ):
            pool.submit(self.migrate).result()
        self.assertFalse(self.target.exists())

    def test_no_links_to_source(self):
        self.archive.directory.mkdir()
        self.target.hardlink_to(self.source)
        with self.assertRaisesRegex(files.ArchiveError, "shared_file"):
            self.migrate()
        self.target.rename(self.target.with_suffix(".hardlink"))
        self.target.symlink_to(self.source)
        with self.assertRaises(OSError):
            self.migrate()
        self.assertEqual(self.source.read_bytes(), ORIGINAL)

    def test_reject_directory_redirect_and_invalid_input(self):
        self.archive.directory.symlink_to(self.source.parent)
        with self.assertRaisesRegex(files.ArchiveError, "unsafe_directory"):
            self.migrate()
        self.archive.directory.rename(self.source.parent / "offline")
        with (
            self.assertRaisesRegex(files.ArchiveError, "invalid_size"),
            patch.object(files, "MAX_BYTES", 2),
        ):
            self.migrate()
        self.assertFalse(self.target.exists())

    def test_bad_staged_bytes_never_published(self):
        read = files._read

        def corrupt(path):
            return b"corrupt" if path.name.startswith(".archive-") else read(path)

        with (
            patch.object(files, "_read", corrupt),
            self.assertRaisesRegex(files.ArchiveError, "verification_failed"),
        ):
            self.migrate()
        self.assertFalse(self.target.exists())
        self.assertEqual(self.source.read_bytes(), ORIGINAL)

    def test_source_changes_during_backup(self):
        backup = self.archive._backup

        def write_again(data):
            backup(data)
            self.source.write_bytes(data + ADDED)

        with (
            patch.object(self.archive, "_backup", write_again),
            self.assertRaisesRegex(files.ArchiveError, "source_changed"),
        ):
            self.migrate()
        self.assertFalse(self.target.exists())
        self.assertEqual(self.source.read_bytes(), ORIGINAL + ADDED)
