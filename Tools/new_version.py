#!/usr/bin/env python3
"""Create the preview website of a new App version from the current working version.

python3 Tools/new_version.py 1.3.4 --ticket T-1420 [--publish]
Edits happen in .worktrees/app-<version> and end in one commit on branch app-<version>.
A failed run removes that worktree again, so it can simply be repeated.
--publish also merges it into main, pushes, and waits until the support pages are online.
The default website version never changes here. An existing version is left as it is.
"""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

SITE = 'https://kicucya.com/kotori'
VERSIONS = '_versions/kotori'
LABELS = 11  # Nine footers and two guide headings name the version.
CHECKS = (['_partials/sync.py', '--write'], ['Tools/build_guides.py'], ['Tools/build_versions.py'],
          ['_partials/sync.py', '--check', '--all'], ['Tools/build_guides.py', '--check', '--require-english'],
          ['Tools/build_versions.py', '--check'])


def run(*argv, cwd):
    result = subprocess.run(argv, cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise SystemExit(f'{" ".join(argv)} failed in {cwd}:\n{result.stdout}')
    return result.stdout.strip()


def number(version):
    return tuple(int(part) for part in version.split('.'))


def registry(root):
    return json.loads((root / VERSIONS / 'versions.json').read_text())


def create(root, version, ticket, source_commit):
    """Copy the working version's pages and register the copy as a preview."""
    data = registry(root)
    base = data['working']
    target = root / VERSIONS / f'v{version}'
    shutil.copytree(root / VERSIONS / f'v{base}', target, ignore=shutil.ignore_patterns('.DS_Store'))
    # Release notes wait for the approved App Store text, so their evidence does not carry over.
    (target / 'release-notes-evidence.json').unlink(missing_ok=True)
    label = re.compile(rf'(<span class="f-ver">[^<]*?|<p class="eyebrow">[^<]* · ){re.escape(base)}(?: \(Preview\))?(?=</)')
    labels = badges = 0
    for page in target.glob('*.html'):
        text, count = label.subn(rf'\g<1>{version}', page.read_text())
        labels += count
        text, count = re.subn(r'<div class="feat-item feat-item-new"><span class="feat-new">NEW</span>',
                              '<div class="feat-item">', text)
        badges += count
        page.write_text(text)
    if labels != LABELS:
        raise SystemExit(f'Expected {LABELS} version labels, found {labels}')
    data['working'] = version
    data['versions'].append({
        'version': version, 'display_name': f'{version} (Preview)', 'status': 'preview', 'source': f'v{version}',
        'source_commit': source_commit,
        'provenance': f'Created from the {base} website for App {version} so the versioned support pages exist before '
                      f'TestFlight ({ticket}). Layout, copy, screenshots and guide videos are reused from {base} with '
                      f'their original capture provenance; {badges} NEW badges are removed. Release notes wait for the '
                      f"approved {version} What's New. Publishing this version does not change the default website version."})
    (root / VERSIONS / 'versions.json').write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    return base


def online(version):
    for page in ('support-ja.html', 'support.html'):
        url = f'{SITE}/v{version}/{page}'
        try:
            with urlopen(url, timeout=15) as response:
                if response.status != 200 or response.url != url:
                    return False
        except URLError:
            return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('version')
    parser.add_argument('--ticket', required=True, help='work item recorded in the registry and the commit')
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    if not re.fullmatch(r'\d+\.\d+\.\d+', args.version):
        raise SystemExit('Use a version such as 1.3.4')
    main_root = Path(run('git', 'rev-parse', '--path-format=absolute', '--git-common-dir', cwd=Path(__file__).parent)).parent
    branch = f'app-{args.version}'
    run('git', 'fetch', '-q', 'origin', cwd=main_root)
    if run('git', 'branch', '--show-current', cwd=main_root) != 'main' or run('git', 'status', '--porcelain', '-uno', cwd=main_root):
        raise SystemExit(f'{main_root} must be a clean checkout of main')
    run('git', 'merge-base', '--is-ancestor', 'origin/main', 'main', cwd=main_root)
    versions = [v['version'] for v in registry(main_root)['versions']]
    created = subprocess.run(['git', 'rev-parse', '-q', '--verify', f'refs/heads/{branch}'], cwd=main_root,
                             stdout=subprocess.DEVNULL).returncode == 0
    if args.version in versions:
        print(f'{args.version} already exists on main.')
    elif created:
        print(f'{args.version} already exists on branch {branch}.')
    elif number(args.version) <= max(map(number, versions)):
        raise SystemExit(f'{args.version} is not newer than every registered version')
    else:
        work = main_root / '.worktrees' / branch
        run('git', 'worktree', 'add', '-q', '--detach', str(work), 'main', cwd=main_root)
        try:
            base = create(work, args.version, args.ticket, run('git', 'rev-parse', '--short', 'HEAD', cwd=work))
            for check in CHECKS:
                print(run(sys.executable, *check, cwd=work))
            run('git', 'add', VERSIONS, 'kotori', cwd=work)
            run('git', 'commit', '-q', '-m',
                f'Create Kotori {args.version} preview website for TestFlight support links ({args.ticket})', cwd=work)
            run('git', 'switch', '-q', '-c', branch, cwd=work)
        except BaseException:
            run('git', 'worktree', 'remove', '--force', str(work), cwd=main_root)
            raise
        print(f'Created {args.version} from {base}: {run("git", "log", "-1", "--format=%h %s", cwd=work)}')
    if not args.publish:
        print('Not published.')
        return
    if args.version not in versions:
        run('git', 'merge', '--ff-only', branch, cwd=main_root)
    run('git', 'push', 'origin', 'main', cwd=main_root)
    for _ in range(36):
        if online(args.version):
            print(f'Online: {SITE}/v{args.version}/support-ja.html and support.html')
            return
        time.sleep(5)
    raise SystemExit(f'Pushed, but {SITE}/v{args.version}/ is not online after 3 minutes')


if __name__ == '__main__':
    main()
