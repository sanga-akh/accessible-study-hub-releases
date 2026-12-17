#!/usr/bin/env python3
"""Check the identity of a joined APK before it is published.

Fails loudly (non-zero exit) on any mismatch. Prints what it found so the
run log is the evidence.
"""
import hashlib
import struct
import sys
import zipfile


def fail(msg: str) -> None:
    print(f"::error::{msg}")
    sys.exit(1)


def apk_signing_cert_sha1(path: str) -> str:
    """SHA-1 of the first signing certificate in the APK Signing Block (v2/v3)."""
    data = open(path, "rb").read()
    magic = b"APK Sig Block 42"
    i = data.rfind(magic)
    if i < 0:
        fail("no APK Signing Block found (v1-only or unsigned APK)")
    size = struct.unpack("<Q", data[i - 8:i])[0]
    pos = i + 16 - size
    end = i - 8
    while pos < end:
        ln = struct.unpack("<Q", data[pos:pos + 8])[0]
        block_id = struct.unpack("<I", data[pos + 8:pos + 12])[0]
        value = data[pos + 12:pos + 8 + ln]
        if block_id in (0x7109871A, 0xF05368C0):  # v2, v3
            signers_len = struct.unpack("<I", value[0:4])[0]
            signer = value[4:4 + signers_len]
            signed_data_len = struct.unpack("<I", signer[0:4])[0]
            signed_data = signer[4:4 + signed_data_len]
            idx = signed_data.find(bytes([0x30, 0x82]))
            if idx < 0:
                fail("could not locate the certificate DER in the signing block")
            der_len = struct.unpack(">H", signed_data[idx + 2:idx + 4])[0]
            der = signed_data[idx:idx + 4 + der_len]
            return ":".join(f"{b:02X}" for b in hashlib.sha1(der).digest())
        pos += 8 + ln
    fail("no v2/v3 signature block found")


def main() -> None:
    if len(sys.argv) < 5:
        print(__doc__)
        fail("usage: verify_apk.py APK VERSION_NAME VERSION_CODE CERT_SHA1 [PREVIOUS_VERSION]")
    apk, version_name, version_code, cert_sha1 = sys.argv[1:5]
    previous_version = sys.argv[5] if len(sys.argv) > 5 else ""

    try:
        version_code_int = int(version_code)
    except ValueError:
        fail(f"versionCode input is not an integer: {version_code!r}")

    with zipfile.ZipFile(apk) as zf:
        try:
            manifest = zf.read("AndroidManifest.xml")
        except KeyError:
            fail("AndroidManifest.xml missing from the APK")

    name_hits = manifest.count(version_name.encode("utf-16-le"))
    code_hits = manifest.count(struct.pack("<I", version_code_int))
    print(f"versionName {version_name}: {name_hits} occurrence(s)")
    print(f"versionCode {version_code_int}: {code_hits} occurrence(s)")

    if name_hits != 1:
        fail(f"versionName {version_name} appears {name_hits} times, expected exactly 1")
    if code_hits != 1:
        fail(f"versionCode {version_code_int} appears {code_hits} times, expected exactly 1")

    if previous_version:
        prev_hits = manifest.count(previous_version.encode("utf-16-le"))
        print(f"previous versionName {previous_version}: {prev_hits} occurrence(s)")
        if prev_hits:
            fail(f"previous versionName {previous_version} is still present in the manifest")

    found_cert = apk_signing_cert_sha1(apk)
    print(f"signing certificate SHA-1: {found_cert}")
    if found_cert.replace(":", "").lower() != cert_sha1.replace(":", "").lower():
        fail(f"signing certificate SHA-1 is {found_cert}, expected {cert_sha1}")

    print("::notice::APK identity checks passed")


if __name__ == "__main__":
    main()
