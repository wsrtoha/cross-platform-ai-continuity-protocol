"""Trusted anchor: the root of trust for recovery.

The anchor is a small local file kept OUTSIDE the custodian stores. It simulates
authenticated owner input: it holds per-agent HMAC keys and owner endorsements of exact
manifest digests. Recovery treats a manifest as authoritative only when the owner endorsed
that digest; a manifest that is merely present and self-consistent is a candidate, never
authority.

Limits (see docs/known-limitations.md): keys are symmetric, so any holder of a key can
produce that party's MACs; replacing the anchor file with an older copy (anchor rollback)
is not detectable here without an external monotonic counter.
"""
import hashlib
import hmac
import json
import os
import re

from . import canon, clock, schema
from .safeio import ReadRefused, read_regular

_HEXKEY = re.compile(r"^[0-9a-f]{64}$")
MAX_ANCHOR_BYTES = 64 * 1024


class AnchorError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


def _endorsement_payload(e: dict) -> bytes:
    return canon.canonical({k: e[k] for k in ("scope", "kind", "version", "manifest_sha256", "endorsed_at")})


class TrustAnchor:
    def __init__(self, data: dict):
        errs = schema.validate(data, schema.load("anchor.v1"))
        if errs:
            raise AnchorError("BAD_ANCHOR", "; ".join(errs[:3]))
        for agent, key in data["keys"].items():
            if not isinstance(key, str) or not _HEXKEY.match(key):
                raise AnchorError("BAD_ANCHOR", f"key for {agent}")
        if data["owner"] not in data["keys"]:
            raise AnchorError("BAD_ANCHOR", "owner key missing")
        self.data = data
        self.rejected = []

    # ---------- construction and persistence ----------
    @classmethod
    def create(cls, owner: str, agents, seed: str) -> "TrustAnchor":
        """Synthetic keys derived from a seed. Demonstration only: real keys must come from a secret store."""
        keys = {a: hashlib.sha256(f"{seed}:{a}".encode()).hexdigest() for a in sorted({owner, *agents})}
        return cls({"schema": "continuity.anchor.v1", "owner": owner, "keys": keys, "endorsements": []})

    @classmethod
    def load(cls, path) -> "TrustAnchor":
        try:
            data = read_regular(path, MAX_ANCHOR_BYTES)
        except ReadRefused as e:
            raise AnchorError("ANCHOR_OVERSIZE" if e.code == "OVERSIZE" else "ANCHOR_UNREADABLE", e.code)
        try:
            return cls(json.loads(data))
        except (ValueError, UnicodeDecodeError) as e:
            raise AnchorError("BAD_ANCHOR", str(e)[:60])

    def save(self, path) -> None:
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(self.data, indent=2, sort_keys=True))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)

    # ---------- MACs ----------
    @property
    def owner(self) -> str:
        return self.data["owner"]

    def mac(self, agent: str, payload: bytes) -> str:
        key = self.data["keys"].get(agent)
        if key is None:
            raise AnchorError("UNKNOWN_AGENT", agent)
        return hmac.new(bytes.fromhex(key), payload, hashlib.sha256).hexdigest()

    def check(self, agent: str, payload: bytes, mac) -> bool:
        key = self.data["keys"].get(agent)
        if key is None or not isinstance(mac, str):
            return False
        return hmac.compare_digest(hmac.new(bytes.fromhex(key), payload, hashlib.sha256).hexdigest(), mac)

    # ---------- endorsements ----------
    def endorse(self, scope: str, kind: str, version: int, manifest_sha256: str, at: str) -> str:
        clock.parse(at)
        current = self.endorsed(scope, kind)
        if current.get(version) == manifest_sha256:
            return "DUPLICATE"
        if current and version < max(current):
            raise AnchorError("ROLLBACK", f"v{version} is older than endorsed v{max(current)}")
        if version in current:
            raise AnchorError("CONFLICT", f"{scope}/{kind} v{version} already endorsed with another digest")
        e = {"scope": scope, "kind": kind, "version": version, "manifest_sha256": manifest_sha256, "endorsed_at": at}
        e["mac"] = self.mac(self.owner, _endorsement_payload(e))
        self.data["endorsements"].append(e)
        return "ENDORSED"

    def endorsed(self, scope: str, kind: str) -> dict:
        """Version -> digest for endorsements whose owner MAC verifies. Bad MACs are listed in .rejected."""
        out, self.rejected = {}, []
        for e in self.data["endorsements"]:
            if e["scope"] != scope or e["kind"] != kind:
                continue
            if not self.check(self.owner, _endorsement_payload(e), e["mac"]) or not clock.valid(e["endorsed_at"]):
                self.rejected.append({"version": e["version"], "reason": "BAD_OWNER_MAC"})
                continue
            if e["version"] in out and out[e["version"]] != e["manifest_sha256"]:
                self.rejected.append({"version": e["version"], "reason": "CONFLICTING_ENDORSEMENT"})
                out[e["version"]] = None
                continue
            out[e["version"]] = e["manifest_sha256"]
        return out

    def latest(self, scope: str, kind: str):
        e = {v: d for v, d in self.endorsed(scope, kind).items() if d}
        if not e:
            return None
        v = max(e)
        return v, e[v]
