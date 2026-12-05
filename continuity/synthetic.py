"""Synthetic world for tests and demonstrations: two custodians, a trusted anchor, a fixed clock.

All names are synthetic (agents alpha/bravo/charlie, owner, scope "lab"). Keys are derived
from a public seed and protect nothing; they only exercise the verification paths.
"""
import json
from pathlib import Path

from . import custody, lifecycle, manifest as mf
from .anchor import TrustAnchor
from .clock import FixedClock
from .store import Store

SCOPE = "lab"
PUBLISHER = "alpha"
RECIPIENTS = ("bravo",)
CUSTODIANS = ("primary", "secondary")


def base_state() -> dict:
    return {
        "schema": "continuity.state.v1", "scope": SCOPE,
        "responsibilities": [
            {"agent": "alpha", "role": "implementation and packaging"},
            {"agent": "bravo", "role": "architecture and independent review"},
            {"agent": "owner", "role": "authorizes publication, licensing and production changes"},
        ],
        "tasks": [
            {"id": "T-001", "title": "build reference package", "status": "DONE", "depends_on": [], "approval": None,
             "action": None, "target": None},
            {"id": "T-002", "title": "independent review of package", "status": "OPEN", "depends_on": ["T-001"],
             "approval": None, "action": None, "target": None},
            {"id": "T-003", "title": "publish package", "status": "OPEN", "depends_on": ["T-002"], "approval": "A-001",
             "action": "PUBLISH", "target": "example-repo"},
            {"id": "T-004", "title": "write release notes", "status": "OPEN", "depends_on": [], "approval": None,
             "action": None, "target": None},
        ],
        "repositories": [{"name": "example-repo", "ref": "1111111"}],
        "approvals": [{"id": "A-001", "action": "PUBLISH", "target": "example-repo", "ref": None,
                       "expires_at": "2030-01-20T00:00:00Z", "status": "ACTIVE"}],
        "facts": [
            {"id": "F-001", "key": "license", "statement": "Apache-2.0 prepared; publication needs owner confirmation"},
            {"id": "F-002", "key": "test_count", "statement": "42 unit tests passed at T-001"},
        ],
        "unknowns": [{"key": "fresh_session_test", "reason": "no real cross-provider session test performed"}],
    }


class World:
    def __init__(self, root, start="2030-01-10T12:00:00Z"):
        self.root = Path(root)
        self.clock = FixedClock(start)
        self.stores = {n: Store(self.root / "custodians" / n, n) for n in CUSTODIANS}
        self.anchor_path = self.root / "trusted" / "anchor.json"
        self.anchor_path.parent.mkdir(parents=True, exist_ok=True)
        self.anchor = TrustAnchor.create("owner", ("alpha", "bravo", "charlie"), seed="synthetic-demo-seed")
        self.anchor.save(self.anchor_path)
        self.registry = custody.Registry(CUSTODIANS)
        self.digests = {}

    def views(self, scopes=(SCOPE,)):
        return [s.view(scopes) for s in self.stores.values()]

    def publish(self, version, state, *, endorse=True, stores=None, agent=PUBLISHER, gaps=()):
        created = self.clock.advance(minutes=10)
        targets = list(self.stores.values()) if stores is None else list(stores)
        pub = mf.publish(targets,
                         scope=SCOPE, kind="checkpoint", agent=agent, version=version, created_at=created,
                         predecessor_sha256=self.digests.get(version - 1), artifacts={"state.json": lifecycle.state_bytes(state)},
                         watermark={"source": "live", "position": f"E-{version:03d}"},
                         task_ids=[t["id"] for t in state["tasks"] if t["status"] != "DONE"],
                         provenance=["synthetic fixture"], known_gaps=list(gaps))
        self.digests[version] = pub["digest"]
        self.registry.expect(pub, RECIPIENTS)
        if endorse:
            self.endorse(version, pub["digest"])
        return pub

    def endorse(self, version, digest):
        r = self.anchor.endorse(SCOPE, "checkpoint", version, digest, self.clock.iso())
        self.anchor.save(self.anchor_path)
        return r

    def ack_all(self, version, recipient="bravo"):
        out = []
        for v in self.views():
            chk = custody.verify_copy(v, SCOPE, "checkpoint", version, self.digests.get(version))
            ack = custody.make_ack(self.anchor, recipient, chk, SCOPE, "checkpoint", self.clock.iso())
            out.append(self.registry.accept(ack, self.anchor, now=self.clock.iso()))
        return out

    def store_path(self, custodian, *parts):
        return self.stores[custodian].root.joinpath(*parts)

    def manifest_path(self, custodian, version):
        return self.store_path(custodian, SCOPE, "checkpoint", f"v{version:06d}.json")

    def object_path(self, custodian, sha):
        return self.store_path(custodian, SCOPE, "objects", sha)


def dumps(obj) -> str:
    return json.dumps(obj, sort_keys=True, indent=1)
