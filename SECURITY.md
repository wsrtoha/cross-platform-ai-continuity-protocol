# Security

This is an offline, synthetic reference. It holds no real keys, credentials or production data. The demonstration keys are derived from a public seed and protect nothing.

Do not use it as-is to protect real systems: keys are symmetric HMAC keys, the anchor file is trusted without an external monotonic counter, and the store API is cooperative, not a sandbox. See [docs/threat-model.md](docs/threat-model.md) and [docs/known-limitations.md](docs/known-limitations.md).

To report a defect in the reference logic, open an issue with a minimal reproduction using the synthetic fixtures. Examples of such a defect: a way to make recovery accept an unendorsed manifest, or to make reconciliation execute or replay an action. Do not include real identifiers or secrets.
