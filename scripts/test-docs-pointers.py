#!/usr/bin/env python3
"""Offline pointer and hygiene check for DevKit documentation under docs/."""

from __future__ import annotations

from pathlib import Path
import re
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = REPO_ROOT / "docs"
SCRIPTS_DIR = REPO_ROOT / "scripts"
HOOKS_DIR = REPO_ROOT / "hooks"

SCRIPT_REF_RE = re.compile(r"`(?:[^`]*?/)?scripts/([A-Za-z0-9._/-]+)")
HOOK_REF_RE = re.compile(r"`(?:[^`]*?/)?hooks/([A-Za-z0-9._/-]+)")
MD_INLINE_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
MD_REF_DEF_RE = re.compile(r"(?m)^ {0,3}\[[^\]]+\]:[ \t]*(\S+)")


def _extract_md_destination(raw_inner: str) -> str:
    text = raw_inner.strip()
    if text.startswith("<") and ">" in text:
        return text[1 : text.index(">")].strip()
    return text.split(None, 1)[0] if text else ""
# Examples in docs/t3-workflows.md refer to scripts living in consumer repositories (e.g. Auger/Silo).
CONSUMER_REPO_SCRIPTS = {
    "sync-apiv2-fixtures.sh",
    "apple-test.sh",
    "sync-apiv2-fixtures.test.sh",
}


class DocsPointersTest(unittest.TestCase):
    def _doc_files(self) -> list[Path]:
        return sorted(
            p for p in DOCS_DIR.rglob("*.md")
            if not any(part in ("archive", "research") for part in p.relative_to(DOCS_DIR).parts)
        )

    def test_script_hook_and_markdown_links_exist(self) -> None:
        missing: list[str] = []
        for doc in self._doc_files():
            text = doc.read_text(encoding="utf-8")
            rel = str(doc.relative_to(REPO_ROOT))
            for m in SCRIPT_REF_RE.finditer(text):
                name = m.group(1).rstrip("/")
                if "<" in name or "*" in name or name in CONSUMER_REPO_SCRIPTS:
                    continue
                if not (SCRIPTS_DIR / name).exists():
                    missing.append(f"{rel}: missing scripts/{name}")
            for m in HOOK_REF_RE.finditer(text):
                name = m.group(1).rstrip("/")
                if "<" in name or "*" in name:
                    continue
                if not (HOOKS_DIR / name).exists():
                    missing.append(f"{rel}: missing hooks/{name}")
            stripped = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
            raw_dests = [
                _extract_md_destination(m.group(1))
                for m in MD_INLINE_LINK_RE.finditer(stripped)
            ] + [
                _extract_md_destination(m.group(1))
                for m in MD_REF_DEF_RE.finditer(stripped)
            ]
            for raw_target in raw_dests:
                target = raw_target.split("#", 1)[0]
                if not target or target.startswith(("http://", "https://", "mailto:", "/")):
                    continue
                resolved = (doc.parent / target).resolve()
                if not resolved.exists():
                    missing.append(f"{rel}: broken relative link {raw_target}")
        self.assertEqual(missing, [], "\n".join(missing))

    def test_no_dead_keychain_skill_or_hardcoded_macos_home_in_docs(self) -> None:
        violations: list[str] = []
        macos_home = "/" + "Users/ryanfoyle"
        for doc in self._doc_files():
            text = doc.read_text(encoding="utf-8")
            rel = str(doc.relative_to(REPO_ROOT))
            if "$keychain" in text:
                violations.append(f"{rel}: dead $keychain skill pointer")
            if macos_home in text:
                violations.append(f"{rel}: hardcoded macOS home path {macos_home}")
        self.assertEqual(violations, [], "\n".join(violations))


if __name__ == "__main__":
    unittest.main()
