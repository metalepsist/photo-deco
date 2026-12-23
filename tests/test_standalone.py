#!/usr/bin/env python3
"""이 저장소가 혼자 서는 클로드 코드 스킬인지 — SKILL.md 의 모양과 문서가 부르는 파일이 실제로 있는지 본다.
"""
from __future__ import annotations

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Standalone(unittest.TestCase):
    def test_skill_frontmatter_is_claude_code_shape(self):
        text = (ROOT / "SKILL.md").read_text("utf-8")
        m = re.match(r"---\n(.*?)\n---\n", text, re.S)
        self.assertIsNotNone(m, "SKILL.md 는 --- frontmatter 로 시작한다")
        keys = [l.split(":", 1)[0] for l in m.group(1).splitlines() if l and not l.startswith(" ")]
        self.assertEqual(keys, ["name", "description"])
        self.assertIn("name: photo-deco\n", m.group(1) + "\n")

    def test_skill_paths_exist(self):
        """SKILL.md·README 가 부르는 스킬 안 파일(scripts/·assets/·references/)이 실제로 있다."""
        for doc in ("SKILL.md", "README.md"):
            text = (ROOT / doc).read_text("utf-8")
            for ref in set(re.findall(r"(?:scripts|assets|references)/[\w가-힣.-]+\.(?:py|html|png|md)", text)):
                self.assertTrue((ROOT / ref).is_file(), f"{doc}: {ref}")


if __name__ == "__main__":
    unittest.main()
