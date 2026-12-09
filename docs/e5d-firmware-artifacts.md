# E5D — firmware artifact packages

A bounded deterministic (for identical input bytes) ZIP contains exact source, config, native HEX, ELF and extracted binary, plus canonical SHA-256 manifest and source/HEX revision identities. Build evidence must match the native adapter's observed hashes. The durable bridge stages a separate package revision, requires approval and rejects transitive staleness. Guarded export performs validation, no-overwrite publication and readback while holding the database transaction. No ZIP extraction or flashing.

Qualification extends the existing E5C two native builds instead of recompiling the same fixtures. Contract tests cover synthetic ZIP roundtrip, tampering, wrong lineage, extra paths, compression, approval, retry, collision and stale export. Native CI pending. The package is not signed, a reproducible compiler build, a full supply-chain attestation or a hardware release certification. Local project and compiler remain trusted.
