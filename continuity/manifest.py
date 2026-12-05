"""Manifests: build, validate and publish immutable initialization and checkpoint artifacts."""
import json

from . import canon, clock, schema
from .store import StoreError

MAX_MANIFEST_BYTES = 32 * 1024


def build(*, scope, kind, agent, version, created_at, predecessor_sha256, artifacts: dict,
          watermark: dict, task_ids=(), provenance=(), known_gaps=()):
    """Return (manifest dict, canonical bytes, digest). `artifacts` maps name -> bytes."""
    m = {
        "schema": "continuity.manifest.v1", "scope": scope, "kind": kind, "agent": agent,
        "version": version, "created_at": created_at,
        "predecessor": None if version == 1 else {"version": version - 1, "manifest_sha256": predecessor_sha256},
        "artifacts": [{"name": n, "sha256": canon.sha256(b), "bytes": len(b)} for n, b in sorted(artifacts.items())],
        "watermark": watermark, "task_ids": list(task_ids), "provenance": list(provenance),
        "known_gaps": list(known_gaps),
    }
    errs = validate(m)
    if errs:
        raise ValueError("; ".join(errs))
    data = canon.canonical(m)
    return m, data, canon.sha256(data)


def validate(m) -> list:
    errs = schema.validate(m, schema.load("manifest.v1"))
    if errs:
        return errs
    if not clock.valid(m["created_at"]):
        errs.append("$.created_at: impossible or non-UTC timestamp")
    p = m["predecessor"]
    if m["version"] == 1 and p is not None:
        errs.append("$.predecessor: version 1 has no predecessor")
    if m["version"] > 1 and (p is None or p["version"] != m["version"] - 1):
        errs.append("$.predecessor: must name version - 1")
    names = [a["name"] for a in m["artifacts"]]
    if len(set(names)) != len(names):
        errs.append("$.artifacts: duplicate names")
    if names != sorted(names):
        errs.append("$.artifacts: not in canonical order")
    return errs


def parse(data: bytes):
    """Bytes -> (manifest, digest) or raise ValueError with a reason code."""
    if len(data) > MAX_MANIFEST_BYTES:
        raise ValueError("OVERSIZE")
    try:
        m = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        raise ValueError("NOT_JSON")
    errs = validate(m)
    if errs:
        raise ValueError("SCHEMA: " + errs[0])
    if canon.canonical(m) != data:
        raise ValueError("NOT_CANONICAL")
    return m, canon.sha256(data)


def publish(stores, *, scope, kind, agent, version, created_at, predecessor_sha256, artifacts: dict,
            watermark: dict, task_ids=(), provenance=(), known_gaps=()) -> dict:
    """Write objects, then the manifest, to every store. Returns digest and per-store outcome."""
    m, data, digest = build(scope=scope, kind=kind, agent=agent, version=version, created_at=created_at,
                            predecessor_sha256=predecessor_sha256, artifacts=artifacts, watermark=watermark,
                            task_ids=task_ids, provenance=provenance, known_gaps=known_gaps)
    outcome = {}
    for s in stores:
        try:
            for b in artifacts.values():
                s.put_object(scope, b)
            outcome[s.name] = s.put_manifest(scope, kind, version, data)
        except StoreError as e:
            outcome[s.name] = e.code
    return {"manifest": m, "digest": digest, "stores": outcome}
