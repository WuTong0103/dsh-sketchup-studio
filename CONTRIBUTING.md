# Contributing

Thanks for improving **dsh-sketchup-studio · SketchUp Studio** — a SketchUp 2026
plugin built exclusively for DeepSeek Harness (DSH). Issues and pull requests are
welcome. Please read this page before opening a PR.

By contributing you agree that your contribution is licensed under the project's
[MIT licence](LICENSE).

## Before you start

- **Bugs / feature requests:** open an issue with the plugin version, DSH version
  (`su_status` → `bridge.version`), SketchUp version, Windows version, and a minimal
  reproduction. Do not paste your bridge token, `config.json`, private models or
  logs containing personal paths.
- **Security issues:** follow [SECURITY.md](SECURITY.md) — never open a public
  issue for a vulnerability.
- **Large design changes** (new tools, protocol changes, removing tools): open an
  issue to discuss first. The tool set is intentionally small (21 tools); prefer
  improving docs/hints or extending an existing tool over adding a new one.

## Development setup

Requirements: Windows, Node.js **≥ 22.12**, Python **3.12** for the drawing
pipeline, and (for live tests) SketchUp 2026.

```powershell
git clone <your-fork-url> dsh-sketchup-studio
cd dsh-sketchup-studio

# Offline suites (no SketchUp needed; DSH peers are replaced by test stubs)
node tests/run.mjs

# Python dependencies for the pipeline
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# All offline checks including the pipeline suite
pwsh scripts/check.ps1

# Packaging (dist\*.zip + dist\*.rbz)
.venv\Scripts\python.exe scripts/build-artifacts.py
```

Live checks need a real SketchUp + DSH session (see `docs/REGRESSION.md`):

```powershell
pwsh scripts/check.ps1 -Live          # starts/stops SketchUp through test/live.mjs
node --import ./tests/stubs/register.mjs tests/live-tools.mjs
pwsh scripts/post-upgrade-check.ps1
```

## Repository layout

```
index.js                 DSH host entry (21 su_* tools, 2 skills)
lib/                     bridge client + SketchUp extension deployment
sketchup/dsh_su_studio/  SketchUp Ruby extension (server / ops / su_kit / su_parts)
pipeline/                32 drawing→model scripts + schemas + tests + examples
skills/                  DSH skills (sketchup-modeling, sketchup-drawings)
tests/                   offline Node tests (stub DSH peers) + live tests
scripts/                 build, check and maintenance scripts
docs/                    plugin detail page assets, release maintainer notes, regression checklist
locale/                  DSH plugin-card copy (zh / en)
```

## Coding guidelines

- **JavaScript:** ESM (`"type": "module"`), Node ≥ 22.12, standard-library only
  except the two DSH peer packages. Keep tool parameter schemas within the DSH
  value-schema DSL (types `string`/`integer`/`number`/`boolean`/`json` plus
  `description`, `required`, `enum`). Do not add unsupported keywords such as
  `minimum` or `pattern` — the plugin will fail to activate.
- **Ruby:** SketchUp's embedded Ruby (3.2 in SketchUp 2026). Never block the
  SketchUp UI thread from the socket code; new SketchUp commands go in `ops.rb`
  (hot-reloadable) and must be reachable through `dsu_*` style `ACTIONS` entries.
  Build geometry in millimetres (see `su_kit`), use `start_operation` /
  `commit_operation`, and guard external API calls with `rescue`.
- **Python:** standard library first; `numpy` / `Pillow` are available in the DSH
  runtime, `trimesh` / `python-fcl` are optional (mesh audits only). Tests must
  skip gracefully when optional samples or dependencies are absent — never fail
  because a private drawing file is missing.
- **Docs:** keep `README.md` (中文) and `README.en.md` (English) in sync, and
  `locale/zh.json` + `locale/en.json` aligned. No machine-specific absolute paths,
  passwords, tokens, real customer/project names or AI transcripts in docs, tests
  or fixtures. Use environment variables for optional local samples.
- **Versioning:** a change to runtime code or published docs bumps the version in
  `package.json`, `sketchup/dsh_su_studio/VERSION`, `pipeline/version.json`,
  `README.md`, `README.en.md` and `CHANGELOG.md`. The runtime reports the same
  version through `su_status.provenance`.

## Tests and evidence

- Every bug fix needs a regression test when practical. Offline tests run in CI;
  live SketchUp tests are documented in `docs/REGRESSION.md` and run manually.
- **Never mark a test as passed unless you ran it.** State the environment
  (Windows build, SketchUp build, DSH version) and whether the test used the fake
  bridge, the real bridge or was a static check.
- CI (`.github/workflows/ci.yml`) runs the offline Node suites, pipeline tests,
  syntax/JSON checks and packaging. Live tests cannot run on hosted runners because
  they need a licensed SketchUp desktop installation.

## Pull requests

- One topic per PR; include a short "what/why" and the commands you ran.
- Update `CHANGELOG.md` under the next version heading.
- Screenshots or `su_views` output help for UI/camera geometry changes.
- By submitting, you confirm the work is yours or is compatible with the MIT
  licence and that you have added any new third-party component to
  `PROVENANCE.md` (name, source URL, version, licence, usage).

## Publishing a release (maintainers)

See `docs/GITHUB-RELEASE.md` for the tag, asset list, SHA-256 checks, repository
description/topics, and the pre-release checklist. Run the full offline + live
checks, rebuild `dist/` from the tagged commit, and record real results in
`docs/REGRESSION.md`.
