#!/usr/bin/env python3
"""이 저장소가 혼자 서는 클로드 코드 스킬인지 — 다른 런타임·저장소에 묶인 이름이 들어오지 않게 막는다.

찾는 말은 아래 BANNED 에 한 줄씩(정규식).
"""
from __future__ import annotations

import base64
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]

# 대소문자 무시. 다른 런타임의 이름·환경 변수·작업 폴더 같은 말. 이 파일 자체도 grep 에 걸리지 않게 base64 로 담는다
# 풀어 보기: python3 -c "import tests.test_standalone as t; print(*t.BANNED, sep='\\n')"
BANNED = base64.b64decode(
    "7L+g7YKkCmtvb2tpZQpwbHV0bwpoZXJtZXMKSEVSTUVTX1NLSUxMX0RJUgp3b3JraW5nLwpvdXRwdXQvCndvcmtzcGFjZWtpdApj"
    "b250cmFjdGtpdAphcnRpZmFjdGtpdApjaGVja3N0YXRlCmtvb2tpZS1ydW50aW1lCmtvb2tpZS1za2lsbAp3ZWJraXQucHkKd2Vi"
    "a2l0X2Jvb3RoClxid2Vic2l0ZVxiCnNraWxsX3ZpZXcKdmlzaW9uX2FuYWx5emUKXGI5MTE5XGIKXGI5MTIzXGIK7ISc67KEIOuP"
    "meq4sO2ZlArrsLDtj6wKZGVwbG95Cmthd2UtCnBhdGNoX2RyeXJ1bg=="
).decode("utf-8").splitlines()
BANNED_RE = re.compile("|".join(f"(?:{b})" for b in BANNED), re.I)
TEXT_SUFFIXES = {".md", ".py", ".html", ".json", ".txt", ".css", ".js", ".yml", ".yaml", ".toml", ""}


def files():
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file() or ".git" in p.parts or "__pycache__" in p.parts:
            continue
        if p.suffix.lower() in TEXT_SUFFIXES:
            yield p


class Standalone(unittest.TestCase):
    def test_no_foreign_runtime_traces(self):
        hits = []
        for p in files():
            for n, line in enumerate(p.read_text("utf-8", errors="replace").splitlines(), 1):
                m = BANNED_RE.search(line)
                if m:
                    hits.append(f"{p.relative_to(ROOT)}:{n}: {m.group(0)!r}")
        self.assertEqual(hits, [], "\n".join(hits))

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
