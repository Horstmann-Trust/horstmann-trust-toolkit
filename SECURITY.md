# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| Latest release | Yes |
| Older releases | No — please update |

The toolkit is released as a rolling series; security fixes ship in
the newest release only.

## Reporting a vulnerability

**Please do not report security issues through public GitHub issues.**

Use **"Report a vulnerability"** on the repository's
[Security tab](https://github.com/Horstmann-Trust/horstmann-trust-toolkit/security/advisories)
(GitHub private vulnerability reporting). If that isn't possible,
open an issue asking for a private contact route *without* including
any details of the vulnerability.

We aim to acknowledge reports within a few days and will work with
you on a fix and coordinated disclosure.

## Scope & threat model

The toolkit is a **local desktop application**: studbook files are
read from disk and cleaned output is written back to disk. There is
no network upload path for studbook data and no server component.

Areas where reports are especially welcome:

- **File parsing** — `.zims`/`.ped`/`.zip`/`.sqcproj` handling
  (path traversal on extraction, zip-bombs, malformed input). Inputs
  are size-capped and archive members are validated before extraction.
- **Data leakage** — any path where studbook data could leave the
  machine unexpectedly. The optional AI features are opt-in: local
  generation uses localhost Ollama only, and the anonymizer masks
  locations/house names/GANs/local IDs before text goes to an
  external AI.
- **Script injection** — content rendered into HTML reports or the
  Qt UI from imported files.
- **Bundled data risks** — the apps never modify ZIMS source data;
  bugs that could corrupt a user's working files matter to us.

Third-party components (PySide6/Qt, NumPy) are out of scope unless
the toolkit's own usage introduces the issue.

## Code signing

The installers are currently unsigned; Windows SmartScreen may warn.
This is a known limitation, not a vulnerability — verify the download
comes from this repository's Releases page.
