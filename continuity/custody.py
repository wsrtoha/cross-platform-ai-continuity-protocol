"""Custody: verify a stored copy, issue bound ACKs, and decide READY from a trusted registry.

An ACK binds scope, kind, exact version, manifest digest, every artifact digest, the
recipient, the custodian copy it checked and the verification result, and carries the
recipient's MAC from the trusted anchor. The publisher's registry is local and trusted;
it accepts an ACK only if it matches what the publisher itself published. READY needs a
VERIFIED, accepted ACK from every expected recipient for BOTH custodian copies. Any
mismatch, unreadable or missing copy keeps the checkpoint NOT_READY.

READY is a historical attestation: it says every copy verified at the time of the latest
accepted ACKs. It does not prove the copies are still readable now; recovery re-verifies the
current copies independently and never relies on READY.
"""
import json

from . import canon, clock, manifest as mf, schema
from .store import StoreError

RESULTS = ("VERIFIED", "MISMATCH", "UNREADABLE", "NOT_FOUND")


def verify_copy(view, scope, kind, version, expected_digest=None) -> dict:
    """Check one custodian copy end to end. Never raises for data problems."""
    out = {"custodian": view.name, "version": version, "result": None, "detail": "", "manifest": None, "digest": None}
    try:
        data = view.get_manifest(scope, kind, version)
    except StoreError as e:
        out["result"] = "NOT_FOUND" if e.code == "NOT_FOUND" else "UNREADABLE"
        out["detail"] = e.code
        return out
    try:
        m, digest = mf.parse(data)
    except ValueError as e:
        out.update(result="MISMATCH", detail=f"MANIFEST_{e}", digest=canon.sha256(data))
        return out
    out.update(manifest=m, digest=digest)
    if m["scope"] != scope or m["kind"] != kind or m["version"] != version:
        out.update(result="MISMATCH", detail="HEADER_MISMATCH")
        return out
    if expected_digest and digest != expected_digest:
        out.update(result="MISMATCH", detail="MANIFEST_DIGEST")
        return out
    for a in m["artifacts"]:
        try:
            b = view.get_object(scope, a["sha256"])
        except StoreError as e:
            code = {"NOT_FOUND": "NOT_FOUND", "CORRUPT": "MISMATCH"}.get(e.code, "UNREADABLE")
            out.update(result=code, detail=f"ARTIFACT_{e.code}:{a['name']}")
            return out
        if len(b) != a["bytes"]:
            out.update(result="MISMATCH", detail=f"ARTIFACT_SIZE:{a['name']}")
            return out
    out["result"] = "VERIFIED"
    return out


def _ack_payload(ack: dict) -> bytes:
    return canon.canonical({k: v for k, v in ack.items() if k != "mac"})


def make_ack(anchor, recipient: str, check: dict, scope: str, kind: str, at: str) -> dict:
    m = check["manifest"] or {}
    ack = {
        "schema": "continuity.ack.v1", "scope": scope, "kind": kind, "version": check["version"],
        "manifest_sha256": check["digest"] or "0" * 64,
        "artifacts": [{"name": a["name"], "sha256": a["sha256"]} for a in m.get("artifacts", [])],
        "recipient": recipient, "custodian": check["custodian"], "result": check["result"], "verified_at": at,
    }
    ack["mac"] = anchor.mac(recipient, _ack_payload(ack))
    return ack


class Registry:
    """Publisher-side trusted record of what was published and which ACKs were accepted."""

    def __init__(self, custodians):
        self.custodians = tuple(custodians)
        self.expected = {}     # (scope, kind, version) -> {"digest", "artifacts", "recipients"}
        self.acks = {}         # (scope, kind, version) -> {(recipient, custodian): result}
        self.log = []

    def expect(self, published: dict, recipients) -> None:
        m = published["manifest"]
        key = (m["scope"], m["kind"], m["version"])
        self.expected[key] = {"digest": published["digest"],
                              "artifacts": [{"name": a["name"], "sha256": a["sha256"]} for a in m["artifacts"]],
                              "recipients": tuple(recipients)}
        self.acks.setdefault(key, {})

    def accept(self, ack, anchor, now=None) -> str:
        """Accept one ACK. Per (recipient, custodian) only a strictly newer ACK replaces the current one;
        an older one is STALE_ACK (no replay), an identical one DUPLICATE, and a different result at the
        same time is CONTRADICTORY_ACK, which holds that slot NOT_READY until a newer ACK arrives."""
        if not isinstance(ack, dict) or schema.validate(ack, schema.load("ack.v1")) or not clock.valid(ack.get("verified_at")):
            return self._note(ack, "BAD_SCHEMA")
        if not anchor.check(ack["recipient"], _ack_payload(ack), ack["mac"]):
            return self._note(ack, "BAD_MAC")
        if now is not None and clock.parse(ack["verified_at"]) > clock.parse(now):
            return self._note(ack, "FUTURE_ACK")
        key = (ack["scope"], ack["kind"], ack["version"])
        exp = self.expected.get(key)
        if exp is None:
            return self._note(ack, "WRONG_VERSION")
        if ack["recipient"] not in exp["recipients"]:
            return self._note(ack, "WRONG_RECIPIENT")
        if ack["custodian"] not in self.custodians:
            return self._note(ack, "UNKNOWN_CUSTODIAN")
        if ack["result"] == "VERIFIED":
            if ack["manifest_sha256"] != exp["digest"]:
                return self._note(ack, "WRONG_HASH")
            if ack["artifacts"] != exp["artifacts"]:
                return self._note(ack, "ARTIFACT_MISMATCH")
        slot = (ack["recipient"], ack["custodian"])
        prev = self.acks[key].get(slot)
        at = clock.parse(ack["verified_at"])
        if prev is not None:
            if prev["mac"] == ack["mac"]:
                return self._note(ack, "DUPLICATE")
            if at < prev["at"]:
                return self._note(ack, "STALE_ACK")
            if at == prev["at"]:
                if prev["result"] == ack["result"]:
                    return self._note(ack, "DUPLICATE")
                self.acks[key][slot] = {"at": at, "result": "CONTRADICTORY", "mac": ack["mac"]}
                return self._note(ack, "CONTRADICTORY_ACK")
        self.acks[key][slot] = {"at": at, "result": ack["result"], "mac": ack["mac"]}
        return self._note(ack, "ACCEPTED")

    def _note(self, ack, outcome) -> str:
        self.log.append({"recipient": ack.get("recipient") if isinstance(ack, dict) else None, "outcome": outcome})
        return outcome

    def status(self, scope, kind, version) -> dict:
        key = (scope, kind, version)
        exp = self.expected.get(key)
        if exp is None:
            return {"status": "UNKNOWN", "missing": [], "problems": []}
        missing, problems = [], []
        for r in exp["recipients"]:
            for c in self.custodians:
                rec = self.acks[key].get((r, c))
                res = None if rec is None else rec["result"]
                if res is None:
                    missing.append(f"{r}@{c}")
                elif res != "VERIFIED":
                    problems.append(f"{r}@{c}:{res}")
        return {"status": "READY" if not missing and not problems else "NOT_READY",
                "missing": missing, "problems": problems}


def ack_json(ack) -> str:
    return json.dumps(ack, sort_keys=True)
