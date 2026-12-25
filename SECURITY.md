# Security policy

## Supported versions

| Version | Status |
|---|---|
| 1.53.x | Supported |
| ≤ 1.52.x | No security fixes planned; upgrade |

Environment covered by this policy: **Windows 11** with **SketchUp 2026**
(26.2.243 / Ruby 3.2.2 tested) and **DeepSeek Harness 0.3.0-rc.1**. The declared
compatibility range in `package.json` is `@deepseek-ai/dsh-tools`
`^0.1.0-rc.6 || ^0.2.0-rc.2 || ^0.2.1-alpha.1 || ^0.3.0-rc.1` (with
`@deepseek-ai/schemastery` `^3.18.1 || ^3.18.5-alpha.1`, Node.js `>=22.12.0`);
other versions in that range were not tested on real hardware.
**SketchUp 2024/2025 and Windows 10 are not yet verified.**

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
- **Workspace path guard — defence in depth, NOT a sandbox.** File-tool arguments
  (`su_save`, `su_capture`, `su_import`, `su_export`, the `su_run` script path) are confined
  to the DSH session workspace. The Ruby bridge independently guards `save`, `capture`/`shot`,
  `import`, `export`, `open` and `run`. Existing targets are resolved with real paths;
  targets that do not exist yet resolve their nearest existing ancestor and then check the
  remaining path. Symlinks and Windows directory junctions that escape the workspace,
  dangling links, path-resolution errors, empty/invalid paths and the external
  `...workspace-evil` prefix trick are denied (fail closed). DSH host tools do not expose
  `allow_outside`; only a direct bridge client passing the real boolean
  `allow_outside: true` opts out (the string `"true"` or `1` does not). This guard protects
  file-tool path arguments from mistakes/escapes — it is **not** a complete code sandbox and
  must not be described as one.
- **Arbitrary Ruby/Python by design — your code is not confined.** `su_run` and `su_eval`
  execute Ruby inside your SketchUp process with your user rights; `su_pipeline` runs
  bundled/local Ruby and Python scripts with the same rights. That code can read or write
  any file, use the network, start processes or call OS APIs directly, regardless of the
  workspace path guard. Only use the plugin from a DSH session and with scripts/agents you
  would trust with your user account and SketchUp models.
- **Local artefacts.** Backups (`%LOCALAPPDATA%\dsh-su-studio\backups`), logs and
  camera stores are written under the user profile, not into the repository.
- **No telemetry / no plugin-initiated network access.** The plugin itself collects no
  telemetry and does not send models, files or usage data anywhere; the bridge is loopback
  TCP only. Network access can still come from DSH itself, from tools you invoke (ODA File
  Converter, D5 Lite, `pip`/`npm` installs, GitHub Actions) — those are separate programs
  with their own behaviour and policies.

## Known limitations by design

- The bridge traffic is **not encrypted** (loopback TCP). Rely on local-only
  binding and token authentication; do not expose the port through proxies/tunnels.
- `su_stop` and `su_run` can modify or quit the open SketchUp document; `su_run`
  creates a model backup by default (`backupKeep`, `backupMaxMb`). Always keep your
  own copies of valuable models.
- The drawing pipeline and `su_eval` execute arbitrary code from prompts/scripts;
  review generated scripts for destructive operations (clearing a model, deleting
  files) before running them on important documents.
- The path guard resolves links at check time (not an atomic OS-level sandbox). A local
  attacker who can race/replace directories between the check and the write, or who runs
  their own Ruby through `su_run`/`su_eval`, is outside its protection. Treat it as a
  defence against file-tool mistakes, not as isolation from untrusted local code.
- **Observed SketchUp crash (unresolved, upstream triage pending).** On SketchUp 2026.2.243,
  importing a DAE via `su_import` and then running an undoable `su_run`/`su_eval` (including
  `preview`) or an audit can crash SketchUp (BugSplat). The same sequence reproduced before
  the workspace-guard changes, so it is not caused by the path guard. Save/restart SketchUp
  after a DAE import before using undo/preview/audit, or avoid that combination; keep your
  own backups. Positive import of an in-workspace DAE is currently NOT TESTED in the live
  guard regression for this reason; the import entry point is still checked for rejection
  outside the workspace.

## Out of scope

- Vulnerabilities in SketchUp, DeepSeek Harness, ODA File Converter, D5 Lite or
  Python packages (report them to their maintainers; we can link if useful).
- Issues caused by deliberately exposing port `47321` to an untrusted network.
- Lost work caused by using the plugin without backups.
