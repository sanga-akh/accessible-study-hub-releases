#!/usr/bin/env python3
"""Publishes one release: the APK as a release asset, then the manifest.

Usage:
  python3 tool/publish_release.py --apk /downloads/ash-1.7.9.apk --tag v1.7.9 \
      --title v1.7.9 --version-name 1.7.9 --version-code 1079 --notes-file /tmp/notes.txt
  add --dry-run to check everything without writing anything.

The token is read from the file named by GH_TOKEN_FILE (default
/home/sandbox/.vault/github-personal-access-token-app-releases-cc2939/password).
It is never printed, never put in a URL, and never passed on a command line.

The order matters: the asset is uploaded first, then the manifest is pointed at
it. If the asset upload fails, the manifest still describes the previous
release, so no phone is ever told to download something that is not there.
"""
import argparse
import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

OWNER = 'sanga-akh'
REPO = 'accessible-study-hub-releases'
API = 'https://api.github.com'
TOKEN_FILE = os.environ.get(
    'GH_TOKEN_FILE',
    '/home/sandbox/.vault/github-personal-access-token-app-releases-cc2939/password',
)


def token():
    with open(TOKEN_FILE) as handle:
        value = handle.read().strip()
    if not value:
        sys.exit('The token file is empty.')
    return value


def call(method, path, body=None, raw=None, content_type='application/json', auth=True):
    url = path if path.startswith('http') else API + path
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header('Accept', 'application/vnd.github+json')
    if content_type:
        request.add_header('Content-Type', content_type)
    if auth:
        request.add_header('Authorization', 'Bearer ' + token())
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            payload = response.read()
            return response.status, (json.loads(payload) if payload else None)
    except urllib.error.HTTPError as error:
        detail = error.read().decode('utf-8', 'replace')[:400]
        return error.code, {'error': detail}


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apk', required=True)
    parser.add_argument('--tag', required=True)
    parser.add_argument('--title', required=True)
    parser.add_argument('--version-name', required=True)
    parser.add_argument('--version-code', required=True)
    parser.add_argument('--notes-file', required=True)
    parser.add_argument('--mandatory', default='true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()

    size = os.path.getsize(args.apk)
    digest = sha256_of(args.apk)
    notes = open(args.notes_file).read().strip()
    asset_name = f'AccessibleStudyHub-{args.version_name}.apk'
    print(f'APK {args.apk}')
    print(f'  size    {size}')
    print(f'  sha256  {digest}')
    print(f'  asset   {asset_name}')

    # 1. Nothing must already exist under this tag.
    status, existing = call('GET', f'/repos/{OWNER}/{REPO}/releases/tags/{args.tag}')
    if status == 200:
        sys.exit(f'Release {args.tag} already exists: {existing.get("html_url")}')
    print(f'  tag     {args.tag} is free (GitHub said {status})')

    # 2. The manifest as it stands, so the change can be checked.
    status, manifest_file = call('GET', f'/repos/{OWNER}/{REPO}/contents/manifest.json?ref=main')
    if status != 200:
        sys.exit(f'Could not read the manifest: {status} {manifest_file}')
    current = json.loads(base64.b64decode(manifest_file['content']).decode())
    manifest_sha = manifest_file['sha']
    print(f'  manifest now points at {current.get("versionName")} ({current.get("versionCode")})')

    new_manifest = {
        'versionCode': int(args.version_code),
        'versionName': args.version_name,
        'apkUrl': f'https://github.com/{OWNER}/{REPO}/releases/download/{args.tag}/{asset_name}',
        'sizeBytes': size,
        'sha256': digest,
        'notes': notes,
        'mandatory': args.mandatory == 'true',
    }

    if args.dry_run:
        print('\nDry run. Nothing was written. What a real run would do:')
        print(f'  1. create release {args.tag} titled {args.title}')
        print(f'  2. upload {asset_name} ({size} bytes) to it')
        print('  3. point manifest.json on main at it:')
        print(json.dumps(new_manifest, indent=2)[:600])
        return

    # 3. The release itself, without the asset, so the upload has somewhere to go.
    status, release = call('POST', f'/repos/{OWNER}/{REPO}/releases', {
        'tag_name': args.tag,
        'target_commitish': 'main',
        'name': args.title,
        'body': notes,
        'draft': False,
        'prerelease': False,
    })
    if status not in (200, 201):
        sys.exit(f'Creating the release failed: {status} {release}')
    print(f'  release {release["html_url"]}')

    # 4. The APK, whole, in one upload.
    upload_url = release['upload_url'].split('{')[0]
    with open(args.apk, 'rb') as handle:
        asset_bytes = handle.read()
    status, asset = call('POST', f'{upload_url}?name={asset_name}', raw=asset_bytes,
                         content_type='application/vnd.android.package-archive')
    if status not in (200, 201):
        sys.exit(f'Uploading the APK failed: {status} {asset}')
    print(f'  asset uploaded, {asset["size"]} bytes, state {asset["state"]}')
    if asset['size'] != size:
        sys.exit(f'The uploaded asset is {asset["size"]} bytes, expected {size}.')

    # 5. Only now the manifest, so the update check never points at nothing.
    status, updated = call('PUT', f'/repos/{OWNER}/{REPO}/contents/manifest.json', {
        'message': f'Point the update check at {args.version_name}',
        'content': base64.b64encode((json.dumps(new_manifest, indent=2) + '\n').encode()).decode(),
        'sha': manifest_sha,
        'branch': 'main',
    })
    if status not in (200, 201):
        sys.exit(f'Updating the manifest failed: {status} {updated}')
    print('  manifest updated on main')

    # 6. Read it all back.
    status, check = call('GET', f'/repos/{OWNER}/{REPO}/releases/tags/{args.tag}')
    print(f'\nRead back: release answers {status}, {check.get("html_url")}')
    assets = check.get('assets') or []
    for item in assets:
        print(f'  asset {item["name"]} {item["size"]} bytes')
    status, manifest_now = call('GET', f'/repos/{OWNER}/{REPO}/contents/manifest.json?ref=main')
    live = json.loads(base64.b64decode(manifest_now['content']).decode())
    print(f'  manifest on main now says {live.get("versionName")} ({live.get("versionCode")}), '
          f'{live.get("sizeBytes")} bytes, {live.get("sha256")}')


if __name__ == '__main__':
    main()
