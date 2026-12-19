#!/usr/bin/env python3
"""Fail the Android build when the packaged runtime drifts from requirements.txt.

The old smoke test only checked four Maa core libraries. It passed even when
libncnn.so / libMaaControlUnit.so or the OCR/ONNX Runtime stack was absent, and
never compared the native framework and Python agent binding versions. Those
are exactly the pieces that silently regressed OCR performance.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import zipfile
from pathlib import Path

ABI = "arm64-v8a"
LIB_PREFIX = f"lib/{ABI}/"

# Required for the Android shell plus its FastDeploy/ONNX Runtime/OpenCV engine
# and the v6 NCNN backend. Optional control units and debug trace libraries are
# deliberately not listed.
REQUIRED_LIBS = (
    "libMaaFramework.so",
    "libMaaUtils.so",
    "libMaaControlUnit.so",
    "libMaaAndroidNativeControlUnit.so",
    "libMaaAgentClient.so",
    "libMaaAgentServer.so",
    "libMaaToolkit.so",
    "libncnn.so",
    "libfastdeploy_ppocr.so",
    "libonnxruntime.so",
    "libopencv_world4.so",
    "libc++_shared.so",
)

FRAMEWORK_ENTRY = LIB_PREFIX + "libMaaFramework.so"
AGENT_BUNDLE_ENTRY = "assets/agent/bundle.zip"
AGENT_MANIFEST = f"{ABI}/agent-core.json"


def verify_apk_bytes(data: bytes, expected_version: str) -> list[str]:
    """Return human-readable problems for an in-memory APK; empty means valid."""
    problems: list[str] = []
    expected_tag = f"v{expected_version}".encode()
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (OSError, zipfile.BadZipFile) as error:
        return [f"无法读取 APK: {error}"]

    with archive:
        names = set(archive.namelist())
        missing = [name for name in REQUIRED_LIBS if LIB_PREFIX + name not in names]
        if missing:
            problems.append(f"{ABI} 缺少运行库: {', '.join(missing)}")

        if FRAMEWORK_ENTRY in names:
            framework = archive.read(FRAMEWORK_ENTRY)
            # MaaFramework embeds its release string as a C string. A stripped
            # .so keeps it; looking for a NUL terminator avoids v6.0.0 matching
            # an unrelated v6.0.0-beta.1 symbol/string.
            if expected_tag + b"\x00" not in framework:
                problems.append(
                    f"libMaaFramework.so 不是期望的 {expected_version}（未找到 {expected_tag.decode()} 版本串）"
                )

        actual_binding = None
        try:
            with zipfile.ZipFile(io.BytesIO(archive.read(AGENT_BUNDLE_ENTRY))) as bundle:
                manifest = json.loads(bundle.read(AGENT_MANIFEST).decode("utf-8"))
            actual_binding = str(manifest.get("provides", {}).get("maafw", ""))
        except KeyError as error:
            problems.append(f"APK 中缺少 agent 运行时元数据: {error}")
        except (zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError, AttributeError) as error:
            problems.append(f"无法解析 agent 运行时元数据: {error}")
        else:
            if actual_binding != expected_version:
                problems.append(
                    f"agent Python binding 版本不一致: APK={actual_binding!r}, 期望={expected_version!r}"
                )
    return problems


def verify_apk(apk: Path, expected_version: str) -> list[str]:
    """Return human-readable problems for an APK file; empty means valid."""
    try:
        data = apk.read_bytes()
    except OSError as error:
        return [f"无法读取 APK {apk}: {error}"]
    return verify_apk_bytes(data, expected_version)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--expected-maafw", required=True, help="PEP 440 版本，例如 6.0.0 或 6.1.0rc1")
    args = parser.parse_args()

    problems = verify_apk(args.apk, args.expected_maafw)
    if problems:
        for problem in problems:
            print(f"::error::{problem}")
            print(f"[ERROR] {problem}", file=sys.stderr)
        return 1
    print(
        f"[OK] {args.apk}: MaaFramework v{args.expected_maafw}、agent binding {args.expected_maafw}、"
        f"{len(REQUIRED_LIBS)} 个必需运行库均在 APK 内"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
