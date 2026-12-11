# E8D.1–D.2 — Native provisioning and local installation candidate

Baseline: 0dc3086b878720b0206314cc8db5793900e6d0af59c58a3cf5f8ad6ea08d0781. E8C.8 independent review left E8B-02 and E8B-04 open. This phase implements an opt-in **source-built local installer candidate** rather than distributing native binaries before licensing review. Initial target: dedicated non-root Ubuntu 26.04 x86-64, Python 3.11+, trusted local X11 session, sudo access and trusted Pixi 0.82.1 already installed. Internet and substantial CPU/disk capacity required; exact requirements are not yet measured. Existing recipes may install system packages and edit apt source configuration; use a disposable or dedicated workstation and review the recipes first. No automated paid compute or public distribution.

From a clean exact authorized repository checkout:

```sh
python3 -m scripts.e8d_provision bootstrap --root "$HOME/estudio-runtime" --project "$HOME/estudio-qualification" --allow-system-changes
mkdir "$HOME/my-estudio-project"
"$HOME/estudio-runtime/estudio-launch" "$HOME/my-estudio-project"
```

The runtime and qualification paths must not exist. Bootstrap checks the target and Pixi version, materializes verified ordinary vendored source blobs, runs the existing build recipes and installs the first-party coordinator in a single fixed prefix. The project is separate. Actual installed coordinator native smoke covers Tk connection, divider solve, AVR build and package, KiCad diagnostic/fabrication/assembly, FreeCAD rectangular solid, candidate/readiness export and saved-file stale refusal. The profile is written only after this qualification and records selected runtime entrypoint digests, package evidence, source commit and installed coordinator digest. Launch checks the recorded entrypoints and coordinator contents; these are local integrity checks, not signatures, full executable/library attestation, or a security boundary. The prefix is non-relocatable and not a bundled binary installer. On failure, retain the incomplete prefix for diagnosis; do not launch it. A new installation requires a fresh prefix; no in-place upgrade or automatic destructive cleanup.

CI uses the same init/prepare/build/finalize commands, with existing compiler cache keys and an explicitly authorized hosted runner. It additionally drives the installed coordinator's existing native GUI fixture. The workflow is not a clean independent customer installation or a test of the one-command apt setup; the initial build host is a GitHub runner. No compiled engines are uploaded. Source notices and package-manager evidence provide only a starting inventory for E8D.3; complete binary SBOM, transitive dependency licensing, corresponding source, signatures, exact dependency lock/reproducibility, clean-machine qualification, worker containment, crash recovery and human engineer pilot remain pending. Commercial release authorization is false. Five synthetic CPU tests; native CI pending.

Next: E8D.3–4 release-specific inventory and license/corresponding-source gates, then E8D.5–6 worker containment/recovery and E8D.7–8 supervised human pilot/independent qualification.
