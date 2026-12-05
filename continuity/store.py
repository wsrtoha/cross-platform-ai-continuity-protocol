"""Custodian store: immutable, bounded, local-filesystem storage for one custodian.

Layout under the custodian root:
    <scope>/<kind>/v000001.json          manifest (canonical JSON)
    <scope>/objects/<sha256>             artifact bytes, content-addressed
Publication is write-once: bytes go to "<final>.partial" (O_EXCL), are fsynced, then
hard-linked to the final name (fails if it exists) and the partial is removed. A crash
leaves only a ".partial" file, which is reported as INCOMPLETE and never read as data.
Reads refuse symlinks, path traversal, names outside a strict pattern and files over
MAX_BYTES. A ScopedView limits a reader to listed scopes.

This is a cooperative API, not a sandbox: code with direct filesystem access can bypass it.
Tampering is detected afterwards by digest verification, not prevented.
"""
import os
import re
import stat
from pathlib import Path

from . import canon
from .safeio import ReadRefused, read_regular

MAX_BYTES = 256 * 1024
_PART = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}(\.[a-z0-9]{1,8})?$")
_MANIFEST = re.compile(r"^v(\d{6})\.json$")
KINDS = ("initialization", "checkpoint")


class StoreError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


class SimulatedCrash(Exception):
    """Raised by fault injection to model a writer dying mid-publication."""


class Store:
    def __init__(self, root, name: str, max_bytes: int = MAX_BYTES, create: bool = True):
        self.root = Path(root)
        self.name = name
        self.max_bytes = max_bytes
        self.fault = None          # None | "UNAVAILABLE" | "UNREADABLE" (fault injection or missing root)
        if os.path.islink(self.root):
            raise StoreError("SYMLINK", "custodian root")
        if create:
            self.root.mkdir(parents=True, exist_ok=True)
        elif not self.root.is_dir():
            self.fault = "UNAVAILABLE"   # a reader never creates a missing custodian
        self.crash_after_partial = False

    # ---------- path safety ----------
    def _path(self, *parts) -> Path:
        p = self.root
        for part in parts:
            if not isinstance(part, str) or not _PART.match(part) or part in (".", ".."):
                raise StoreError("BAD_NAME", repr(part))
            p = p / part
            try:
                if stat.S_ISLNK(os.lstat(p).st_mode):
                    raise StoreError("SYMLINK", "/".join(parts))
            except FileNotFoundError:
                pass
            except OSError as e:
                raise StoreError("UNREADABLE", str(e.errno))
        return p

    def _check_fault(self):
        if self.fault == "UNAVAILABLE":
            raise StoreError("UNAVAILABLE", self.name)
        if self.fault == "UNREADABLE":
            raise StoreError("UNREADABLE", self.name)

    # ---------- reads ----------
    def read(self, *parts) -> bytes:
        """Bounded read of one regular file; directories, FIFOs and other special entries are refused
        (NOT_REGULAR) without blocking, and every OS error becomes a StoreError."""
        self._check_fault()
        try:
            return read_regular(self._path(*parts), self.max_bytes)
        except ReadRefused as e:
            raise StoreError(e.code, "/".join(parts))
        except OSError as e:
            raise StoreError("UNREADABLE", str(e.errno))

    # ---------- writes ----------
    def _ensure_dir(self, *parts) -> Path:
        d = self.root
        for i in range(len(parts)):
            d = self._path(*parts[:i + 1])
            try:
                os.mkdir(d)
            except FileExistsError:
                if not d.is_dir() or d.is_symlink():
                    raise StoreError("NOT_A_DIRECTORY", parts[i])
        return d

    def _publish(self, data: bytes, *parts) -> str:
        self._check_fault()
        if len(data) > self.max_bytes:
            raise StoreError("OVERSIZE", "/".join(parts))
        self._ensure_dir(*parts[:-1])
        final = self._path(*parts)
        if os.path.lexists(final):
            return self._same_or_collision(final, data, parts)
        partial = final.with_name(final.name + ".partial")
        try:
            fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        except FileExistsError:
            raise StoreError("BUSY_OR_INCOMPLETE", "/".join(parts))
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        if self.crash_after_partial:
            raise SimulatedCrash("/".join(parts))
        try:
            os.link(partial, final)
        except FileExistsError:
            os.unlink(partial)
            return self._same_or_collision(final, data, parts)
        os.unlink(partial)
        return "CREATED"

    def _same_or_collision(self, final: Path, data: bytes, parts) -> str:
        existing = self.read(*parts)
        if existing == data:
            return "DUPLICATE"
        raise StoreError("COLLISION", "/".join(parts))

    def put_object(self, scope: str, data: bytes) -> str:
        sha = canon.sha256(data)
        self._publish(data, scope, "objects", sha)
        return sha

    def get_object(self, scope: str, sha: str) -> bytes:
        data = self.read(scope, "objects", sha)
        if canon.sha256(data) != sha:
            raise StoreError("CORRUPT", f"object {sha[:12]}")
        return data

    def put_manifest(self, scope: str, kind: str, version: int, data: bytes) -> str:
        if kind not in KINDS:
            raise StoreError("BAD_NAME", kind)
        return self._publish(data, scope, kind, f"v{version:06d}.json")

    def get_manifest(self, scope: str, kind: str, version: int) -> bytes:
        return self.read(scope, kind, f"v{version:06d}.json")

    def discard_incomplete(self, scope: str, kind: str, version: int) -> bool:
        """Operator action: remove a leftover partial that was never published."""
        p = self._path(scope, kind) / f"v{version:06d}.json.partial"
        if os.path.lexists(p) and not os.path.islink(p):
            os.unlink(p)
            return True
        return False

    def listing(self, scope: str, kind: str) -> dict:
        """Versions present, incomplete publications and refused entries, without following links."""
        self._check_fault()
        d = self._path(scope, kind)
        out = {"versions": [], "incomplete": [], "refused": []}
        try:
            mode = os.lstat(d).st_mode
        except FileNotFoundError:
            return out
        except OSError as e:
            raise StoreError("UNREADABLE", str(e.errno))
        if not stat.S_ISDIR(mode):
            raise StoreError("NOT_A_DIRECTORY", f"{scope}/{kind}")
        try:
            with os.scandir(d) as it:
                entries = sorted(((e.name, e.stat(follow_symlinks=False).st_mode) for e in it), key=lambda x: x[0])
        except OSError as e:
            raise StoreError("UNREADABLE", f"{scope}/{kind}:{e.errno}")
        for name, mode in entries:
            partial = name.endswith(".partial")
            shaped = _MANIFEST.match(name[:-len(".partial")] if partial else name)
            if stat.S_ISLNK(mode):
                out["refused"].append({"entry": name, "reason": "SYMLINK"})
            elif not shaped:
                out["refused"].append({"entry": name, "reason": "UNEXPECTED_NAME"})
            elif not stat.S_ISREG(mode):
                out["refused"].append({"entry": name, "reason": "NOT_REGULAR"})
            elif partial:
                out["incomplete"].append(name[:-len(".partial")])
            else:
                out["versions"].append(int(shaped.group(1)))
        return out

    def identity(self):
        """What backs this custodian: (device, inode) of the root, or its resolved path if absent."""
        try:
            st = os.stat(self.root)
            return ("inode", st.st_dev, st.st_ino)
        except OSError:
            return ("path", os.path.realpath(self.root))

    def view(self, scopes) -> "ScopedView":
        return ScopedView(self, scopes)


class ScopedView:
    """Read-only access limited to the listed scopes (cooperative boundary, not a sandbox)."""

    def __init__(self, store: Store, scopes):
        self._store = store
        self.scopes = frozenset(scopes)
        self.name = store.name

    def identity(self):
        return self._store.identity()

    def _allow(self, scope):
        if scope not in self.scopes:
            raise StoreError("SCOPE_DENIED", scope)

    def listing(self, scope, kind):
        self._allow(scope)
        return self._store.listing(scope, kind)

    def get_manifest(self, scope, kind, version):
        self._allow(scope)
        return self._store.get_manifest(scope, kind, version)

    def get_object(self, scope, sha):
        self._allow(scope)
        return self._store.get_object(scope, sha)
