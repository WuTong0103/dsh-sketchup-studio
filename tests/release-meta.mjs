// Release metadata checks shared by local runs and CI.
// Verifies version consistency, locale parity, detail documents, referenced
// images, package manifest coverage and the absence of machine-specific paths
// or internal references in public files.
import assert from 'node:assert/strict'
import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const read = (rel) => readFileSync(join(ROOT, rel), 'utf8')
const readJson = (rel) => JSON.parse(read(rel))

// ---- version consistency -----------------------------------------------------
const pkg = readJson('package.json')
const version = pkg.version
assert.match(version, /^\d+\.\d+\.\d+$/u, 'package.json version')
assert.equal(read('sketchup/dsh_su_studio/VERSION').trim(), version, 'extension VERSION')
const pv = readJson('pipeline/version.json').current
assert.equal(pv.package_version.replace(/（.*/u, '').trim(), version, 'pipeline/version.json package_version')
assert.equal(pv.extension.match(/\d+\.\d+\.\d+/u)?.[0], version, 'pipeline/version.json extension')
assert.equal(pv.pipeline.match(/\d+\.\d+\.\d+/u)?.[0], version, 'pipeline/version.json pipeline')
for (const rel of ['README.md', 'README.en.md', 'RELEASE_NOTES.md', 'docs/GITHUB-RELEASE.md']) {
  assert.ok(read(rel).includes(version), `${rel} should mention version ${version}`)
}
const changelog = read('CHANGELOG.md')
const firstHeading = changelog.split(/\r?\n/u).find((line) => line.startsWith('## ')) || ''
assert.ok(firstHeading.includes(version), `CHANGELOG first entry should be ${version}`)
assert.ok(new RegExp(`^## \\[?${version.replaceAll('.', '\\.')}\\]?\\b`, 'mu').test(changelog), 'CHANGELOG top entry should be this version')

// ---- package files exist -----------------------------------------------------
assert.ok(Array.isArray(pkg.files) && pkg.files.length > 0, 'package.json files')
for (const entry of pkg.files) {
  assert.ok(existsSync(join(ROOT, entry)), `package.json files entry missing on disk: ${entry}`)
}
for (const required of ['index.js', 'cordis.patch.yml', 'lib', 'sketchup', 'skills', 'pipeline', 'docs', 'tests', 'locale', 'icon.svg', 'README.md', 'README.en.md', 'CHANGELOG.md', 'LICENSE', 'PROVENANCE.md', 'SECURITY.md', 'CONTRIBUTING.md', 'RELEASE_NOTES.md']) {
  if (required === 'RELEASE_NOTES.md') continue // GitHub release body; not shipped in the npm package
  assert.ok(pkg.files.includes(required), `package.json files should include ${required}`)
}

// ---- locale + detail documents ----------------------------------------------
const zh = readJson('locale/zh.json')
const en = readJson('locale/en.json')
assert.deepEqual(Object.keys(zh.meta).sort(), Object.keys(en.meta).sort(), 'locale meta keys must match')
for (const [name, meta] of [['zh', zh.meta], ['en', en.meta]]) {
  assert.ok(meta.title && meta.description && meta.detail, `locale/${name}.json meta incomplete`)
  const detail = read(meta.detail).trim()
  const lines = detail.split(/\r?\n/u).filter(Boolean)
  assert.equal(lines.length, 1, `${meta.detail} must contain exactly one image line`)
  const m = /^!\[[^\]]+\]\(([^)]+)\)$/u.exec(lines[0])
  assert.ok(m, `${meta.detail} is not a single markdown image`)
  assert.ok(existsSync(join(dirname(join(ROOT, meta.detail)), m[1])), `detail image missing: ${m[1]}`)
}

// ---- every image referenced from public markdown exists --------------------
for (const rel of ['README.md', 'README.en.md', 'RELEASE_NOTES.md', 'docs/DETAIL.md', 'docs/DETAIL.zh.md', 'PROVENANCE.md', 'SECURITY.md', 'CONTRIBUTING.md', 'docs/REGRESSION.md', 'docs/GITHUB-RELEASE.md']) {
  if (!existsSync(join(ROOT, rel))) continue
  const text = read(rel)
  for (const match of text.matchAll(/!\[[^\]]*\]\((?!https?:)([^)]+)\)/gu)) {
    const target = match[1].split('#')[0]
    assert.ok(existsSync(join(dirname(join(ROOT, rel)), target)), `${rel}: missing image ${target}`)
  }
}

// ---- privacy hygiene of public files ----------------------------------------
// pipeline/examples must contain only the documented synthetic/generic fixtures.
// Any unexpected file (for example, a re-added legacy development sample) fails.
const REQUIRED_SYNTHETIC = [
  'pipeline/examples/facade_sample.json',
  'pipeline/examples/drawings/sample_plan.dxf',
  'pipeline/examples/textures/sample-led.png',
  'scripts/make-synthetic-examples.py',
]
const ALLOWED_EXAMPLE_FILES = new Set([
  'pipeline/examples/asset_brief.example.json',
  'pipeline/examples/cad_map_example.json',
  'pipeline/examples/facade_panel.json',
  'pipeline/examples/facade_sample.json',
  'pipeline/examples/facade_section.json',
  'pipeline/examples/project_brief.example.json',
  'pipeline/examples/drawings/sample_plan.dxf',
  'pipeline/examples/textures/sample-led.png',
])
for (const rel of REQUIRED_SYNTHETIC) {
  assert.ok(existsSync(join(ROOT, rel)), `synthetic fixture missing: ${rel}`)
}
function walkAllFiles(dir, base, out = []) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const abs = join(dir, entry.name)
    if (entry.isDirectory()) walkAllFiles(abs, base, out)
    else out.push(abs.slice(base.length + 1).replaceAll('\\', '/'))
  }
  return out
}
for (const rel of walkAllFiles(join(ROOT, 'pipeline/examples'), join(ROOT, 'pipeline/examples'))) {
  assert.ok(ALLOWED_EXAMPLE_FILES.has('pipeline/examples/' + rel), `unexpected example asset: pipeline/examples/${rel}`)
}

const ALLOWED_PLACEHOLDER_PATHS = [
  /^C:[\\/]Program\b/u,
  /^C:[\\/]Users[\\/]x[\\/]/u,
  /^C:[\\/]test-workspace/u,
  /^C:[\\/]definitely-missing-plugins-dir/u,
  /^C:[\\/]w[\\/]/u,
  /^C:[\\/]Windows[\\/]/u,
  /^C:[\\/]Downloads[\\/]/u,
  /^D:[\\/]path[\\/]to[\\/]/u,
  /^D:[\\/]test[\\/]/u,
]
const SKIP_DIRS = new Set(['.git', '.venv', 'vendor', 'dist', '.local-backup', '.live-tools-work', '__pycache__'])
const TEXT = new Set(['.md', '.js', '.mjs', '.json', '.py', '.rb', '.ps1', '.yml', '.yaml', '.txt', '.csv', '.svg'])
function walk(dir, out = []) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    if (entry.isDirectory()) {
      if (!SKIP_DIRS.has(entry.name) && !/^(asset-brief-|asset-import-|oda-test-|preflight-|tmp|pip-|\.live-.*work)/u.test(entry.name)) walk(join(dir, entry.name), out)
    } else if (TEXT.has(entry.name.slice(entry.name.lastIndexOf('.')))) out.push(join(dir, entry.name))
  }
  return out
}
for (const file of walk(ROOT)) {
  const rel = file.slice(ROOT.length + 1).replaceAll('\\', '/')
  if (rel === 'LOCAL-REBUILD.md' || rel === 'tests/release-meta.mjs') continue
  const text = readFileSync(file, 'utf8')
  for (const match of text.matchAll(/\b[A-Za-z]:[\\/][^\s"'`<>|)]*/gu)) {
    // Source literals may escape backslashes (C:\\Program Files); normalise them.
    const candidate = match[0].replaceAll('\\\\', '\\')
    assert.ok(
      ALLOWED_PLACEHOLDER_PATHS.some((re) => re.test(candidate)),
      `${rel} contains a non-placeholder drive path: ${match[0].slice(0, 32)}…`,
    )
  }
}

console.log(`RELEASE META PASSED (version ${version}, ${pkg.files.length} package files)`)
