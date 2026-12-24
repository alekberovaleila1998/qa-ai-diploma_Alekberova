"""Build a local submission archive; never run project code, models, or services."""
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tarfile

ROOT = Path.cwd()
OUT = ROOT / 'artifacts/submission/diploma-submission-draft-02'
PREFIX = 'lesson-07-agent'
ARCHIVE = OUT / 'diploma-submission-draft-02.tar.gz'
if ARCHIVE.exists() or (OUT / 'manifest.json').exists():
    raise SystemExit('Bundle already exists; choose a new directory and do not overwrite')

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

allowed_suffixes = {'.py', '.md', '.json', '.jsonc', '.jsonl', '.txt', '.sqlite3', '.gz', '.diff', '.log'}
secret_names = {'auth.json', 'credentials.json', 'secrets.json', 'id_rsa', 'id_ed25519'}
excluded_parts = {'.git', '.codex', '.aws', '__pycache__', '.pytest_cache', 'node_modules'}
files = set()
excluded = []
for folder in ('diploma', 'scripts', 'tests', 'profiles', 'schemas', 'evals',
               'docs', 'input', '.opencode', 'artifacts'):
    for path in (ROOT / folder).rglob('*'):
        relative = path.relative_to(ROOT)
        if relative.parts[:2] == ('artifacts', 'submission'):
            continue
        if excluded_parts.intersection(relative.parts):
            continue
        # Do not follow a project link into an arbitrary local directory/file.
        if path.is_symlink():
            excluded.append(str(relative))
            continue
        if not path.is_file():
            continue
        if (path.name.startswith('.env') or path.name.lower() in secret_names
                or any(word in path.name.lower() for word in ('credential', 'secret'))):
            excluded.append(str(relative))
            continue
        if path.suffix in allowed_suffixes or path.name == '.mock.lock':
            files.add(path)
        else:
            excluded.append(str(relative))
for name in ('AGENTS.md', 'opencode.jsonc', '.gitignore', 'README.md', 'SUBMISSION.md',
             'HOMEWORK_07_SUBMISSION.md', 'HOMEWORK_07_SUBMISSION.txt'):
    path = ROOT / name
    if path.is_file() and not path.is_symlink():
        files.add(path)

skill_link = ROOT / '.agents/skills/diploma-natural-writing'
expected_target = ROOT / 'profiles/diploma/.opencode/skills/diploma-natural-writing'
if not skill_link.is_symlink() or skill_link.resolve() != expected_target.resolve():
    raise SystemExit('Unexpected skill link; no archive created')
link_target = os.readlink(skill_link)
if Path(link_target).is_absolute():
    raise SystemExit('Skill link must be portable; no archive created')

hashes = {str(path.relative_to(ROOT)): sha(path) for path in sorted(files)}
# The package must contain every original file of the completed live proof,
# including raw CLI JSONL and MCP journals, not only the files selected by a filter.
required_live = json.loads((ROOT / 'artifacts/runs/diploma-codex-full-live-05/qa_original_artifact_hashes.json').read_text())
missing_live = sorted(set(required_live) - set(hashes))
changed_live = [n for n,h in required_live.items() if hashes.get(n) != h and n not in missing_live]
if missing_live or changed_live:
    raise SystemExit('Live evidence incomplete or changed: ' + json.dumps({'missing': missing_live, 'changed': changed_live}))

prior = {n: h for n, h in hashes.items() if n.startswith('artifacts/')}
protected = {n: h for n, h in hashes.items()
             if n in {'AGENTS.md', 'opencode.jsonc'} or n.startswith('.opencode/')}

# Check only the newly authored local Markdown links; never fetch remote URLs.
documents = [ROOT / 'SUBMISSION.md'] + sorted((ROOT / 'docs/diploma/submission').glob('*.md'))
checked_links = []
broken = []
for path in documents:
    for target in re.findall(r'(?<!!)\[[^\]]*\]\(([^)]+)\)', path.read_text()):
        target = target.strip().strip('<>')
        if target.startswith(('http://', 'https://', '#', 'mailto:')):
            continue
        destination = (path.parent / target.split('#', 1)[0]).resolve()
        record = {'document': str(path.relative_to(ROOT)), 'target': target}
        checked_links.append(record)
        if not destination.exists():
            broken.append(record)
if broken:
    raise SystemExit('Broken local links: ' + json.dumps(broken, ensure_ascii=False))

manifest = {
    'kind': 'local-submission-draft', 'created_at': datetime.now(timezone.utc).isoformat(),
    'archive_root': PREFIX, 'entrypoint': 'SUBMISSION.md',
    'repository': 'https://github.com/alekberovaleila1998/qa-ai-lesson-07-agent',
    'base_head': '78e7fefdddd8dbd8e9e6c0b283964d78c71d3f9e',
    'publication': 'Not committed, pushed, submitted, or published by this build',
    'decisions': {'local_mocks_allowed': True, 'confirmation': 'на моках можно',
                  'opencode_requirement_closed': False},
    'evidence_versions': {'live': 'diploma-codex-full-live-05', 'unit_tests_before_live': 153,
                          'latest_unit_run': 'diploma-reporting-unit-01', 'latest_unit_tests': 157,
                          'post_live_change': 'CLI attempt/completion aggregation and its tests only'},
    'models_executed_by_build': False, 'tests_executed_by_build': False,
    'network_used_by_build': False,
    'files_sha256': hashes,
    'symlinks': {'.agents/skills/diploma-natural-writing': link_target},
    'excluded_project_files': sorted(set(excluded)),
    'excluded_by_design': ['.git', '.codex', '.aws', '.env*', 'credentials/auth files',
                           'Python/tool caches', 'artifacts/submission (build outputs)'],
    'note': 'A local inventory and integrity record, not a provider signature or a new evaluation.'}
payload = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
with (OUT / 'manifest.json').open('xb') as stream:
    stream.write(payload)

with tarfile.open(ARCHIVE, 'x:gz', dereference=False) as archive:
    for path in sorted(files):
        archive.add(path, arcname=PREFIX + '/' + str(path.relative_to(ROOT)), recursive=False)
    archive.add(skill_link, arcname=PREFIX + '/.agents/skills/diploma-natural-writing', recursive=False)
    info = tarfile.TarInfo(PREFIX + '/SUBMISSION_MANIFEST.json')
    info.size = len(payload)
    info.mode = 0o644
    archive.addfile(info, io.BytesIO(payload))

content_mismatches = []
with tarfile.open(ARCHIVE, 'r:gz') as archive:
    expected = {PREFIX + '/' + name for name in hashes}
    expected.add(PREFIX + '/.agents/skills/diploma-natural-writing')
    expected.add(PREFIX + '/SUBMISSION_MANIFEST.json')
    names = archive.getnames()
    archive_names_match = len(names) == len(expected) and set(names) == expected
    safe_paths = all(not Path(n).is_absolute() and '..' not in Path(n).parts for n in names)
    for name, digest in hashes.items():
        with archive.extractfile(PREFIX + '/' + name) as stream:
            if hashlib.sha256(stream.read()).hexdigest() != digest:
                content_mismatches.append(name)
    internal_manifest_matches = archive.extractfile(PREFIX + '/SUBMISSION_MANIFEST.json').read() == payload
    skill_link_matches = archive.getmember(PREFIX + '/.agents/skills/diploma-natural-writing').linkname == link_target

source_changes = [n for n, digest in hashes.items() if sha(ROOT / n) != digest]
result = {
    'created_at': datetime.now(timezone.utc).isoformat(), 'archive': ARCHIVE.name,
    'archive_sha256': sha(ARCHIVE), 'archive_bytes': ARCHIVE.stat().st_size,
    'project_files': len(hashes), 'required_live_artifacts_checked': len(required_live), 'missing_live_artifacts': missing_live, 'changed_live_artifacts': changed_live, 'relative_links_checked': len(checked_links),
    'broken_links': broken, 'archive_names_match': archive_names_match, 'safe_archive_paths': safe_paths,
    'archive_content_mismatches': content_mismatches, 'internal_manifest_matches': internal_manifest_matches,
    'portable_skill_link_matches': skill_link_matches, 'source_files_changed_during_build': source_changes,
    'historical_artifact_files_checked': len(prior),
    'historical_artifact_files_changed': [n for n, digest in prior.items() if sha(ROOT / n) != digest],
    'protected_hw8_files_checked': len(protected),
    'protected_hw8_files_changed': [n for n, digest in protected.items() if sha(ROOT / n) != digest],
    'models_executed': False, 'tests_executed': False, 'published': False}
result['status'] = 'PASS' if (archive_names_match and safe_paths and internal_manifest_matches
                             and skill_link_matches and not content_mismatches and not source_changes) else 'FAIL'
with (OUT / 'bundle_check.json').open('x') as stream:
    json.dump(result, stream, ensure_ascii=False, indent=2)
print(json.dumps(result, ensure_ascii=False, indent=2))
