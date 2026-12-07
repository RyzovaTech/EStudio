# Estudio — E0 integration foundation

**One Studio. Complete Engineering.**

Estudio is a proposed local-first native electronics engineering workspace. The product combines existing specialist engines, not replacement circuit solvers, CAD tools or compilers. The value is end-to-end workflow completion, native editing continuity, version-aware data exchange and release evidence.

Commercial direction: open source, paid one-time official distribution; no mandatory subscription. Final license and pricing require founder approval. Open-source redistribution rights must be respected. This private development starter is not a licensed public release.

## What actually works in E0
A dependency-free Python 3.11+ reference implementation of the shared revision graph. It records engine-owned artifact revisions by content hash, binds derived artifacts to exact upstream revisions, propagates staleness transitively, rejects stale inputs and dependency cycles, and reports whether requested release artifacts are current. It does not launch, modify or embed any upstream engine, write native documents, validate electrical designs, or certify fabrication. Its state is in memory; calls are synchronous and intended for one trusted coordinator. The Python reference is not a final native shell/runtime decision.

```sh
python -m unittest discover -s tests -v
python -m estudio.demo
```

See [architecture and milestones](docs/architecture.md) and [upstream candidates](docs/upstreams.md). No upstream sources are bundled or licensed by this starter. Do not publish, enable payment, flash devices or dispatch manufacturing jobs until independently approved.
