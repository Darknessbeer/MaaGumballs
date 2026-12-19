#!/usr/bin/env python3
"""Resolve the three MaaFramework versions used by the Android build from one pin.

`requirements.txt` is the single source of truth. The native Android package and
the Python agent core must come from the same framework release; parsing the pin
with a digits-and-dots grep silently truncates pre-release versions such as
6.1.0rc1, so this module parses the complete requirement and translates PEP 440
pre-releases to the tags used by MaaXYZ/MaaFramework and MaaAgentCoreAndroid.

Only the standard library is used: the script runs before any project dependency
is installed and can also be used by local build scripts.
"""
from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REQUIREMENTS = ROOT / "requirements.txt"
DEFAULT_CORE_PYTHON = "3.13.15"

# PEP 440 final / a / b / rc releases, e.g. 6.0.0, 6.1.0rc1, 6.1.0b2.
# Post/dev/local releases have no matching MaaFramework/MaaAgentCoreAndroid tags.
_PIN_RE = re.compile(
    r"^(?P<release>\d+\.\d+\.\d+)"
    r"(?:(?P<pre>a|b|rc)(?P<pre_n>\d+))?$"
)
_PRE_LABEL = {"a": "alpha", "b": "beta", "rc": "rc"}


class PinError(ValueError):
    """The requirements file does not contain one usable exact maafw pin."""


def normalize_release(version: str) -> str:
    """Translate a Python package version to the GitHub release tag body."""
    match = _PIN_RE.fullmatch(version)
    if not match:
        raise PinError(
            f"maafw=={version} 不是受支持的正式版或 a/b/rc 预发布版本；"
            "请使用精确钉版（例如 maafw==6.0.0 或 maafw==6.1.0rc1），不要使用范围、post/dev/local 版本"
        )
    release = match.group("release")
    pre = match.group("pre")
    if pre is None:
        return release
    # PEP 440 spells it 6.1.0rc1; MaaFramework releases use v6.1.0-rc.1 and
    # MaaAgentCoreAndroid uses 3.13.15-maafw6.1.0-rc.1.
    return f"{release}-{_PRE_LABEL[pre]}.{match.group('pre_n')}"


def read_maafw_pin_text(text: str, source: str = "requirements.txt") -> str:
    """Return the complete version from the one active `maafw==...` line."""
    pins: list[tuple[int, str]] = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        name, separator, spec = line.partition("==")
        if re.fullmatch(r"maafw", name.strip(), re.IGNORECASE):
            if not separator or not spec.strip():
                raise PinError(f"{source}:{lineno}: maafw 必须写成精确的 maafw==<version>")
            pins.append((lineno, spec.strip()))
    if not pins:
        raise PinError(f"{source}: 找不到 maafw==<version> 钉版")
    if len(pins) > 1:
        where = ", ".join(str(line) for line, _ in pins)
        raise PinError(f"{source}: maafw 被钉了多次（行 {where}）")
    return pins[0][1]


def resolve_versions_from_text(text: str, core_python: str = DEFAULT_CORE_PYTHON, source: str = "requirements.txt") -> dict[str, str]:
    version = read_maafw_pin_text(text, source)
    # Reject whitespace, extras, environment markers, or a second constraint on
    # the same line instead of cutting them away and guessing a release.
    if re.search(r"\s", version) or "#" in version:
        raise PinError(f"{source}: maafw=={version} 含有额外约束；这里只接受一个精确版本")
    normalized = normalize_release(version)
    return {
        "version": normalized,
        "native_tag": f"v{normalized}",
        "core_tag": f"{core_python}-maafw{normalized}",
    }


def resolve_versions(requirements: Path, core_python: str = DEFAULT_CORE_PYTHON) -> dict[str, str]:
    return resolve_versions_from_text(requirements.read_text(encoding="utf-8"), core_python, str(requirements))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--requirements", type=Path, default=DEFAULT_REQUIREMENTS)
    parser.add_argument("--core-python", default=DEFAULT_CORE_PYTHON)
    parser.add_argument(
        "--github-output",
        default=os.environ.get("GITHUB_OUTPUT"),
        help="写入 GitHub Actions step outputs 的文件（默认取 GITHUB_OUTPUT）",
    )
    args = parser.parse_args()
    try:
        versions = resolve_versions(args.requirements, args.core_python)
    except (OSError, PinError) as error:
        parser.exit(1, f"[maa-pin] ERROR: {error}\n")

    for key, value in versions.items():
        print(f"{key}={value}")
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8", newline="\n") as output:
            for key, value in versions.items():
                output.write(f"{key}={value}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
