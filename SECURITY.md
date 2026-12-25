# Security policy

## Supported versions

| Version | Status |
|---|---|
| 1.53.x | Supported |
| ≤ 1.52.x | No security fixes planned; upgrade |

Environment covered by this policy: **Windows** with **SketchUp 2026** (26.2.243
tested) and **DeepSeek Harness 0.1.0-rc.6 – 0.3.x**.

## Reporting a vulnerability

**Do not open a public issue for a security problem.** Use GitHub's private
vulnerability reporting (the repository's **Security → Report a vulnerability**
tab) with:

- the affected version and DSH version;
- the SketchUp version and Windows version;
- steps to reproduce, or a proof of concept that does not include your real models;
- impact and suggested severity.

Please do not attach your `config.json`, bridge token, private `.skp` files, logs,
or AI conversation transcripts. We will acknowledge a report and coordinate a fix
and disclosure; no bug bounty is offered.

## Security model (what this plugin does)

- **Local bridge only.** The SketchUp extension listens on `127.0.0.1:47321`
  (configurable) and is not reachable from other hosts. Requests are newline
  delimited JSON over a plain TCP socket on loopback.
- **Token authentication.** A random 64-hex-character token is generated on first
  run and stored in `%LOCALAPPDATA%\dsh-su-studio\config.json`. Node and Python
  clients send it with every request; the server compares it in constant time and
  answers `unauthorized` when it is missing or wrong. `su_install_extension` with
  `rotate_token: true` issues a new token. The token is never written into the
  repository.
- **Bounded transport.** Requests are capped at 1 MiB, at most 16 clients are
  served, and idle clients are dropped after 30 seconds; the log rotates at 2 MB.
- **Workspace confinement.** File paths handled by the plugin are checked to stay
  inside the configured DSH workspace, with real-path resolution to block symlink
  escapes. Treat the workspace setting as a security boundary.
- **Arbitrary Ruby by design.** `su_run` and `su_eval` execute Ruby inside your
  SketchUp process with your user rights. This is the purpose of the plugin — only
  use it from a DSH session and agent you trust with your SketchUp models.
- **Local artefacts.** Backups (`%LOCALAPPDATA%\dsh-su-studio\backups`), logs and
  camera stores are written under the user profile, not into the repository.
- **No telemetry / no uploads.** The plugin itself does not send models, files or
  telemetry anywhere. Network access, if any, comes from the tools or render CLIs
  you invoke or from DSH itself.

## Known limitations by design

- The bridge traffic is **not encrypted** (loopback TCP). Rely on local-only
  binding and token authentication; do not expose the port through proxies/tunnels.
- `su_stop` and `su_run` can modify or quit the open SketchUp document; `su_run`
  creates a model backup by default (`backupKeep`, `backupMaxMb`). Always keep your
  own copies of valuable models.
- The drawing pipeline and `su_eval` execute arbitrary code from prompts/scripts;
  review generated scripts for destructive operations (clearing a model, deleting
  files) before running them on important documents.

## Out of scope

- Vulnerabilities in SketchUp, DeepSeek Harness, ODA File Converter, D5 Lite or
  Python packages (report them to their maintainers; we can link if useful).
- Issues caused by deliberately exposing port `47321` to an untrusted network.
- Lost work caused by using the plugin without backups.
