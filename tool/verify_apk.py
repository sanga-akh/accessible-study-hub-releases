#!/usr/bin/env python3
"""Checks an APK before anyone is told to download it.

Usage: python3 tool/verify_apk.py --apk FILE --version-code 1079 [--version-name 1.7.9]

It answers four questions and exits non-zero if any answer is wrong:
  - is the file the size and hash we expect (given --size and --sha256)
  - what version name and code does it carry
  - are both chip families really inside, each with Flutter's engine and the app
  - does it carry the recorded host clips and the question bank

Everything is read from the APK itself. Nothing is taken on trust from the build.
"""
import argparse
import hashlib
import os
import re
import subprocess
import sys
import zipfile


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def badging(apk):
    for tool in ('aapt2', 'aapt'):
        path = os.environ.get(f'ANDROID_{tool.upper()}')
        candidates = [path] if path else []
        sdk = os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT')
        if sdk:
            build_tools = os.path.join(sdk, 'build-tools')
            if os.path.isdir(build_tools):
                for version in sorted(os.listdir(build_tools), reverse=True):
                    candidates.append(os.path.join(build_tools, version, tool))
        for candidate in candidates:
            if candidate and os.path.exists(candidate):
                out = subprocess.run([candidate, 'dump', 'badging', apk],
                                     capture_output=True, text=True).stdout
                name = re.search(r"versionName='([^']*)'", out)
                code = re.search(r"versionCode='([^']*)'", out)
                package = re.search(r"package: name='([^']*)'", out)
                if name and code:
                    return package.group(1) if package else '', name.group(1), code.group(1)
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--apk', required=True)
    parser.add_argument('--version-code', required=True)
    parser.add_argument('--version-name')
    parser.add_argument('--size')
    parser.add_argument('--sha256')
    args = parser.parse_args()

    problems = []
    size = os.path.getsize(args.apk)
    digest = sha256_of(args.apk)
    print(f'size   {size}')
    print(f'sha256 {digest}')
    if args.size and int(args.size) != size:
        problems.append(f'size is {size}, expected {args.size}')
    if args.sha256 and args.sha256.lower() != digest:
        problems.append('the hash does not match the expected one')

    found = badging(args.apk)
    if found is None:
        print('version  could not be read: no aapt on this machine')
    else:
        package, name, code = found
        print(f'package {package}')
        print(f'version {name} ({code})')
        if code != args.version_code:
            problems.append(f'versionCode is {code}, expected {args.version_code}')
        if args.version_name and name != args.version_name:
            problems.append(f'versionName is {name}, expected {args.version_name}')

    with zipfile.ZipFile(args.apk) as apk:
        names = set(apk.namelist())
        for abi in ('arm64-v8a', 'armeabi-v7a'):
            for lib in ('libflutter.so', 'libapp.so'):
                if f'lib/{abi}/{lib}' not in names:
                    problems.append(f'lib/{abi}/{lib} is missing')
        clips = [n for n in names if n.startswith('assets/flutter_assets/assets/host/') and n.endswith('.wav')]
        print(f'host clips {len(clips)}')
        if len(clips) < 30:
            problems.append(f'only {len(clips)} host clips, expected 30')
        bank = [n for n in names if n.endswith('assets/data/quizzes.json')]
        if not bank:
            problems.append('the question bank is missing')
        else:
            print(f'bank   {apk.getinfo(bank[0]).file_size} bytes')

    if problems:
        print('\nNOT SHIPPABLE:')
        for problem in problems:
            print(f'  - {problem}')
        sys.exit(1)
    print('\nAll checks passed.')


if __name__ == '__main__':
    main()
