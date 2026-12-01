# Changelog

## Unreleased

First batch of files, from `bryanzk/MyCodexEnv` at commit `ef3ab56`.

- Specification, host conformance table, and the Claude Code adapter document.
- Host-neutral Guard core, the Claude Code adapter, and its installer.
- Packet and evidence schemas, and the packet validator.
- `scripts/build_release_manifest.py`: build and verify the sha256 manifest of a
  release.
- The Guard core keeps every protected object in one registry and judges a
  path by the file the system reaches: a symlinked name, its destination, and a
  symlink followed by `..` are all covered. A generated test checks every
  object in the registry under nine ways of reaching it.
- The Guard runs the files it loads from source only, and the place where the
  interpreter keeps the compiled files of a protected directory is protected.
- Conformance table: receipts of the Restrict probes on the new Guard
  (2026-12-01), and two new probes in their cells.
- Known limit: a content search is judged by the directory it searches. A hard
  link to a credential file inside that directory is not found.
- Tests, and CI on Ubuntu with Python 3.12 and on macOS with the system Python.
- `docs/dhf-spec.en.md`: the English translation of the specification, written
  to the ASD-STE100 rules. The Chinese file stays the authority. A test keeps
  the two files aligned line by line.

Not yet in: the Codex adapter. `v0.1.0` is tagged after it.
