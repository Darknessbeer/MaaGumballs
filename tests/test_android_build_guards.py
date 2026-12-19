"""Regression tests for the Android dependency/version guards (stdlib unittest)."""
from __future__ import annotations

import importlib.util
import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_tool(name: str):
    path = ROOT / "tools" / "android" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"android_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


maa_pin = load_tool("maa_pin")
verify_apk = load_tool("verify_apk")


class MaaPinTests(unittest.TestCase):
    def resolve(self, text: str) -> dict[str, str]:
        return maa_pin.resolve_versions_from_text(text)

    def test_repository_pin_is_v6_and_maps_to_matching_native_and_core_tags(self) -> None:
        self.assertEqual(
            maa_pin.resolve_versions(ROOT / "requirements.txt"),
            {
                "version": "6.0.0",
                "native_tag": "v6.0.0",
                "core_tag": "3.13.15-maafw6.0.0",
            },
        )

    def test_prerelease_suffix_is_not_truncated(self) -> None:
        versions = self.resolve("maafw==6.1.0rc1\nloguru>=0.7.0\n")
        self.assertEqual(versions["native_tag"], "v6.1.0-rc.1")
        self.assertEqual(versions["core_tag"], "3.13.15-maafw6.1.0-rc.1")
        self.assertEqual(maa_pin.normalize_release("6.0.0b2"), "6.0.0-beta.2")
        self.assertEqual(maa_pin.normalize_release("6.0.0a1"), "6.0.0-alpha.1")

    def test_ranges_and_ambiguous_constraints_are_rejected(self) -> None:
        for pin in ("maafw>=6.0.0", "maafw~=6.0", "maafw==6.0.*", "maafw==6.0.0; python_version>'3'"):
            with self.subTest(pin=pin), self.assertRaises(maa_pin.PinError):
                self.resolve(pin + "\n")

    def test_post_dev_and_duplicate_pins_are_rejected(self) -> None:
        for pin in ("maafw==6.0.0.post1", "maafw==6.0.1.dev2"):
            with self.subTest(pin=pin), self.assertRaises(maa_pin.PinError):
                self.resolve(pin + "\n")
        with self.assertRaises(maa_pin.PinError):
            self.resolve("maafw==5.14.3\nmaafw==6.0.0\n")


class VerifyApkTests(unittest.TestCase):
    def make_apk(self, version: str = "6.0.0", binding: str = "6.0.0", omit: str | None = None) -> bytes:
        outer = io.BytesIO()
        with zipfile.ZipFile(outer, "w") as archive:
            for library in verify_apk.REQUIRED_LIBS:
                if library == omit:
                    continue
                payload = b"ELF" + (f"v{version}\x00".encode() if library == "libMaaFramework.so" else b"")
                archive.writestr(verify_apk.LIB_PREFIX + library, payload)
            inner = io.BytesIO()
            with zipfile.ZipFile(inner, "w") as bundle:
                manifest = {"provides": {"maafw": binding, "numpy": "2.3.2"}}
                bundle.writestr(verify_apk.AGENT_MANIFEST, json.dumps(manifest))
            archive.writestr(verify_apk.AGENT_BUNDLE_ENTRY, inner.getvalue())
        return outer.getvalue()

    def test_complete_matching_runtime_passes(self) -> None:
        self.assertEqual(verify_apk.verify_apk_bytes(self.make_apk(), "6.0.0"), [])

    def test_missing_inference_runtime_is_rejected(self) -> None:
        problems = verify_apk.verify_apk_bytes(self.make_apk(omit="libncnn.so"), "6.0.0")
        self.assertTrue(any("libncnn.so" in problem for problem in problems), problems)
        problems = verify_apk.verify_apk_bytes(self.make_apk(omit="libonnxruntime.so"), "6.0.0")
        self.assertTrue(any("libonnxruntime.so" in problem for problem in problems), problems)

    def test_old_native_framework_is_rejected(self) -> None:
        problems = verify_apk.verify_apk_bytes(self.make_apk(version="5.14.3", binding="5.14.3"), "6.0.0")
        self.assertTrue(any("libMaaFramework.so" in problem for problem in problems), problems)
        self.assertTrue(any("agent Python binding" in problem for problem in problems), problems)

    def test_mixed_native_v6_with_old_agent_binding_is_rejected(self) -> None:
        problems = verify_apk.verify_apk_bytes(self.make_apk(version="6.0.0", binding="5.13.0"), "6.0.0")
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("agent Python binding", problems[0])


if __name__ == "__main__":
    unittest.main()
