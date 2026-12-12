"""Filesystem transactions for the monthly ledger. Run only in an executor."""

from __future__ import annotations

import hashlib
import os
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from fcntl import LOCK_EX, LOCK_NB, flock
from pathlib import Path
from tempfile import NamedTemporaryFile

FILENAME = "el_manadsarkiv.csv"
MAX_BYTES = 16 * 1024 * 1024


class ArchiveError(Exception):
    """Stable diagnostic code without user data or filesystem paths."""


def checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read(path: Path) -> bytes | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ArchiveError("unsafe_file")
        if not 0 < info.st_size <= MAX_BYTES:
            raise ArchiveError("invalid_size")
        # A normal monthly CSV is tiny. Avoid a 16 MiB buffer per read on the Pi.
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(info.st_size + 1)
        if len(data) != info.st_size:
            raise ArchiveError("archive_changed")
        return data
    finally:
        os.close(fd)


def _directory(path: Path) -> None:
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    else:
        _sync_directory(path.parent)
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise ArchiveError("unsafe_directory")


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _publish(path: Path, data: bytes, previous: bytes | None = None) -> None:
    """Flush and check staged bytes, then install without truncating an existing CSV."""
    if len(data) > MAX_BYTES:
        raise ArchiveError("invalid_size")
    with NamedTemporaryFile(dir=path.parent, prefix=".archive-", delete=False) as tmp:
        staged = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            if _read(staged) != data:
                raise ArchiveError("verification_failed")
            if previous is None:
                # A concurrent creator must win. os.replace would clobber it.
                os.link(staged, path)
            else:
                if _read(path) != previous:
                    raise ArchiveError("destination_changed")
                os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)
    _sync_directory(path.parent)
    saved = _read(path)
    if saved != data or checksum(saved) != checksum(data):
        raise ArchiveError("verification_failed")


@dataclass(frozen=True)
class Snapshot:
    data: bytes
    source_sha256: str | None

    @property
    def sha256(self) -> str:
        return checksum(self.data)


class ArchiveFiles:
    """Only fixed paths under HA's config root. No API accepts a user path."""

    def __init__(self, config: Path):
        self.source = config / FILENAME
        self.directory = config / "energy_insights"
        self.destination = self.directory / FILENAME
        self.backups = self.directory / "backups"

    @contextmanager
    def _locked(self):
        _directory(self.directory)
        fd = os.open(self.directory, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            try:
                flock(fd, LOCK_EX | LOCK_NB)
            except BlockingIOError as exc:
                raise ArchiveError("archive_busy") from exc
            yield
        finally:
            os.close(fd)

    def _backup(self, data: bytes) -> None:
        _directory(self.backups)
        backup = self.backups / f"el_manadsarkiv-{checksum(data)}.csv"
        existing = _read(backup)
        if existing is None:
            _publish(backup, data)
        elif existing != data:
            raise ArchiveError("backup_conflict")

    def _snapshot(self) -> Snapshot:
        source = _read(self.source)
        target = _read(self.destination)
        if target is None:
            raise ArchiveError("destination_missing")
        if source is not None and os.path.samefile(self.source, self.destination):
            raise ArchiveError("shared_file")
        return Snapshot(target, checksum(source) if source is not None else None)

    def inspect(self) -> Snapshot:
        with self._locked():
            return self._snapshot()

    def migrate(self, validate) -> Snapshot:
        """Copy once, retaining the original root CSV for manual rollback."""
        with self._locked():
            original = _read(self.source)
            target = _read(self.destination)
            if original is None and target is None:
                raise ArchiveError("archive_missing")
            if original is not None and target is not None and target != original:
                raise ArchiveError("destination_conflict")
            data = original if original is not None else target
            validate(data)
            self._backup(data)
            if _read(self.source) != original:
                raise ArchiveError("source_changed")
            if target is None:
                _publish(self.destination, data)
            snapshot = self._snapshot()
            expected_source = checksum(original) if original is not None else None
            if snapshot.source_sha256 != expected_source or snapshot.data != data:
                raise ArchiveError("migration_changed")
            return snapshot

    def append(self, previous: Snapshot, updated: bytes) -> None:
        """An append can only extend the exact inspected image, never edit history."""
        if not updated.startswith(previous.data) or updated == previous.data:
            raise ArchiveError("not_an_append")
        with self._locked():
            if self._snapshot() != previous:
                raise ArchiveError("archive_changed")
            self._backup(previous.data)
            if self._snapshot() != previous:
                raise ArchiveError("archive_changed")
            _publish(self.destination, updated, previous.data)
            if self._snapshot() != Snapshot(updated, previous.source_sha256):
                raise ArchiveError("archive_changed")
