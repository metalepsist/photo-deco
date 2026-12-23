#!/usr/bin/env python3
"""포토부스 틀·booth.py 회귀 — 틀이 처음부터 검사를 통과하는지, new 가 틀 전체를 옮기는지,
설정(booth-config) 검사가 빠진 값·없는 스티커를 잡는지, 흐름 검사(가짜 카메라로 한 바퀴)가 촬영·받기 고장을 잡는지,
inline 이 그림을 파일 안에 넣는지, 브라우저가 없을 때 알아듣게 멈추는지.

    python3 -m unittest discover -s tests        # Playwright 가 없으면 흐름 시험만 건너뛴다
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "scripts/booth.py"
TEMPLATE = ROOT / "assets/booth.html"
# 1×1 webp — 스티커 그림 자리
WEBP = bytes.fromhex("52494646240000005745425056503820180000003001009d012a0100010002003425a400037000fefb94000000")

_NO_BROWSER = ("import runpy, sys; sys.modules['playwright'] = None; sys.argv = sys.argv[1:]; "
               "runpy.run_path(sys.argv[0], run_name='__main__')")


def run(*args, cwd):
    return subprocess.run([sys.executable, str(KIT), *args], cwd=cwd, capture_output=True, text=True)


def run_without_playwright(*args, cwd):
    """Playwright 가 깔린 곳에서도 없는 것처럼 돌린다."""
    return subprocess.run([sys.executable, "-c", _NO_BROWSER, str(KIT), *args], cwd=cwd, capture_output=True, text=True)


def has_browser() -> bool:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    try:
        with sync_playwright() as p:
            p.chromium.launch().close()
        return True
    except Exception:  # noqa: BLE001
        return False


def load():
    spec = importlib.util.spec_from_file_location("booth", KIT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bk = load()


def config_of(text: str) -> dict:
    cfg, err = bk.read_config(text)
    assert err is None, err
    return cfg


def with_config(site: Path, change) -> None:
    t = site.read_text("utf-8")
    cfg = config_of(t)
    change(cfg)
    body = json.dumps(cfg, ensure_ascii=False, indent=2)
    site.write_text(re.sub(r'(<script type="application/json" id="booth-config">\n).*?(\n</script>)',
                           lambda m: m.group(1) + body + m.group(2), t, count=1, flags=re.S), "utf-8")


def fails(r) -> list:
    return [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("✗")]


def warns(r) -> list:
    return [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("!")]


class Template(unittest.TestCase):
    def test_template_is_one_app_with_a_config(self):
        t = TEMPLATE.read_text("utf-8")
        self.assertEqual(len(re.findall(r"<h1\b", t)), 1)
        self.assertIn("/* 참고 디자인", t)
        self.assertIsNone(re.search(r"""<(link|script|img)[^>]+(href|src)=["']https?://""", t))
        self.assertNotRegex(t, r"@import|@font-face|fonts\.googleapis")
        for screen in ("s-intro", "s-pick", "s-shoot", "s-result"):
            self.assertIn(f'id="{screen}"', t)
        cfg = config_of(t)
        self.assertEqual(cfg["cuts"], [4, 8])
        self.assertEqual(cfg["countdown"], 3)
        bad, warn = bk.config_problems(t)
        self.assertEqual(bad, [])
        self.assertTrue(all("틀 그대로" in w for w in warn), warn)   # 이름만 틀 그대로라고 짚는다
        self.assertEqual(bk.page_problems(TEMPLATE, t)[0], [])     # 스크립트 안의 blob 주소는 그림 파일이 아니다
        self.assertTrue((ROOT / "assets/booth-preview.png").is_file())


class NewAndCheck(unittest.TestCase):
    def setUp(self):
        self.ws = Path(tempfile.mkdtemp(prefix="booth-"))

    def new(self, title="봄네컷") -> Path:
        r = run("new", "부스/index.html", "--title", title, cwd=self.ws)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("booth-config", r.stdout)
        return self.ws / "부스/index.html"

    def test_new_copies_the_whole_app_and_names_it(self):
        site = self.new()
        t = site.read_text("utf-8")
        self.assertIn("<title>봄네컷</title>", t)
        self.assertIn('<meta name="description" content="봄네컷">', t)
        self.assertEqual(config_of(t)["name"], "봄네컷")
        self.assertTrue((site.parent / "assets").is_dir())   # 그림을 바로 cp 할 수 있게
        strip = lambda s: re.sub(r'<title>.*?</title>|<meta name="description"[^>]*>|"name": "[^"]*"', "", s)  # noqa: E731
        self.assertEqual(strip(t), strip(TEMPLATE.read_text("utf-8")))
        r = run("new", "부스/index.html", cwd=self.ws)
        self.assertEqual(r.returncode, 2)
        self.assertIn("이미 있다", r.stderr)

    def test_fresh_page_passes_static_check(self):
        self.new()
        r = run("check", "부스/index.html", "--no-browser", cwd=self.ws)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(fails(r), [])
        self.assertIn("--no-browser", r.stdout)

    def test_without_playwright_check_stops_with_install_hint(self):
        self.new()
        r = run_without_playwright("check", "부스/index.html", cwd=self.ws)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("Playwright 가 없다", r.stderr)
        self.assertIn("python3 -m playwright install chromium", r.stderr)
        self.assertIn("--no-browser", r.stderr)

    def test_config_problems_are_failures(self):
        site = self.new()
        t = site.read_text("utf-8")
        site.write_text(t.replace('"cuts": [4, 8],', '"cuts": [4, 8]'), "utf-8")   # 쉼표 빠짐
        r = run("check", "부스/index.html", "--no-browser", cwd=self.ws)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(any("JSON 이 아니다" in l for l in fails(r)), r.stdout)
        site.write_text(t, "utf-8")
        with_config(site, lambda c: c["frames"][0].update(stickers=["여우", "🎄"], hero="북극곰"))
        r = run("check", "부스/index.html", "--no-browser", cwd=self.ws)
        self.assertTrue(any("library 에 없다: 여우, 북극곰" in l for l in fails(r)), r.stdout)   # 이모지는 글자 스티커라 짚지 않는다
        # library 에 그림을 넣으면 통과, 부르지 않는 그림은 주의
        for n in ("여우", "북극곰", "거위"):
            (site.parent / f"assets/{n}.webp").write_bytes(WEBP)
        lib = "".join(f'\n        <img data-sticker="{n}" src="assets/{n}.webp" alt="{n}">' for n in ("여우", "북극곰", "거위"))
        site.write_text(site.read_text("utf-8").replace('<div class="library" id="library" hidden>\n', '<div class="library" id="library" hidden>' + lib + "\n"), "utf-8")
        r = run("check", "부스/index.html", "--no-browser", cwd=self.ws)
        self.assertEqual(fails(r), [], r.stdout)
        self.assertTrue(any("어느 프레임도 부르지 않는다: 거위" in w for w in warns(r)), r.stdout)
        # 그림 파일이 없어지면 짚는다
        (site.parent / "assets/거위.webp").unlink()
        r = run("check", "부스/index.html", "--no-browser", cwd=self.ws)
        self.assertTrue(any("그림 파일이 없다: assets/거위.webp" in l for l in fails(r)), r.stdout)
        (site.parent / "assets/거위.webp").write_bytes(WEBP)
        with_config(site, lambda c: c.update(frames=[]))
        self.assertTrue(any("frames 가 비었다" in l for l in fails(run("check", "부스/index.html", "--no-browser", cwd=self.ws))))
        with_config(site, lambda c: c.update(frames=[{"id": "a", "name": "가", "paper": "#fff", "ink": "#000", "pattern": "zigzag"}], file="x.jpg"))
        out = run("check", "부스/index.html", "--no-browser", cwd=self.ws).stdout
        self.assertIn("pattern 은", out)
        self.assertIn(".png 로 끝난다", out)

    def test_external_requests_are_failures(self):
        site = self.new()
        t = site.read_text("utf-8")
        site.write_text(t.replace("</head>", '<link rel="stylesheet" href="https://fonts.example.com/a.css"></head>', 1), "utf-8")
        r = run("check", "부스/index.html", "--no-browser", cwd=self.ws)
        self.assertTrue(any("바깥 주소" in l for l in fails(r)), r.stdout)

    def test_page_without_config_says_so(self):
        (self.ws / "부스").mkdir()
        (self.ws / "부스/index.html").write_text('<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>부스</title></head>'
                                                 '<body><h1>부스</h1></body></html>', "utf-8")
        r = run("check", "부스/index.html", "--no-browser", cwd=self.ws)
        self.assertTrue(any("booth-config" in l for l in fails(r)), r.stdout)

    def test_inline_puts_pictures_inside_one_file(self):
        site = self.new()
        (site.parent / "assets/여우.webp").write_bytes(WEBP)
        (site.parent / "assets/full.webp").write_bytes(WEBP + bytes(30000))   # 큰 그림 — 앞에서 넣은 글이 뒤 스크립트의 자리를 밀어도 스크립트를 건드리지 않는다
        t = site.read_text("utf-8").replace("--stage-img:none;", "--stage-img:url(assets/full.webp);")
        t = t.replace('<div class="library" id="library" hidden>\n', '<div class="library" id="library" hidden><img data-sticker="여우" src="assets/여우.webp" alt="여우">\n')
        site.write_text(t, "utf-8")
        with_config(site, lambda c: c["frames"][0].update(stickers=["여우"]))
        r = run("inline", "부스/index.html", cwd=self.ws)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        one = self.ws / "부스/index-한파일.html"
        out = one.read_text("utf-8")
        self.assertEqual(out.count("data:image/webp;base64,"), 2)
        self.assertNotIn("assets/", re.sub(r"<script\b.*?</script>|<!--.*?-->", "", out, flags=re.S))
        self.assertEqual(site.read_text("utf-8").count("data:image/webp"), 0)   # 원본은 그대로
        self.assertEqual(config_of(out)["frames"][0]["stickers"], ["여우"])
        # 단일 파일은 assets/ 없이도 검사를 통과한다
        only = Path(tempfile.mkdtemp(prefix="booth-one-"))
        (only / "index.html").write_text(out, "utf-8")
        self.assertEqual(fails(run("check", str(only / "index.html"), "--no-browser", cwd=only)), [])
        # 없는 그림이면 아무것도 쓰지 않는다
        site.write_text(t.replace("assets/여우.webp", "assets/없음.webp"), "utf-8")
        one.unlink()
        r = run("inline", "부스/index.html", cwd=self.ws)
        self.assertEqual(r.returncode, 2)
        self.assertIn("assets/없음.webp", r.stderr)
        self.assertFalse(one.exists())


@unittest.skipUnless(has_browser(), "Playwright·Chromium 없음 — README 의 설치를 따르면 돈다")
class Flow(unittest.TestCase):
    def test_flow_check_drives_the_booth_end_to_end(self):
        """check 가 가짜 카메라로 한 바퀴 — 통과하면 화면마다 한 장씩 찍고, 저장·연습 화면 고장은 무엇이 안 되는지로 짚는다."""
        ws = Path(tempfile.mkdtemp(prefix="booth-flow-"))
        self.assertEqual(run("new", "부스/index.html", "--title", "봄네컷", cwd=ws).returncode, 0)
        site = ws / "부스/index.html"
        r = run("check", "부스/index.html", "--shots", cwd=ws)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(fails(r) + warns(r), [], r.stdout)
        self.assertIn("포토부스 흐름 통과", r.stdout)
        self.assertRegex(r.stdout, r"4컷 합성 \d+×\d+ PNG")
        self.assertRegex(r.stdout, r"8컷 합성 \d+×\d+ PNG")
        shots = ws / "부스-화면"
        self.assertEqual(sorted(p.stem for p in shots.glob("*.png")), sorted(bk.SHOT_NAMES))
        t = site.read_text("utf-8")
        # 저장이 내려받지 않는다
        broken = t.replace('$("#toSave").addEventListener("click", () => { download();', '$("#toSave").addEventListener("click", () => {')
        self.assertNotEqual(broken, t)
        site.write_text(broken, "utf-8")
        r = run("check", "부스/index.html", cwd=ws)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertTrue(any("이 기기에 저장" in l for l in fails(r)), r.stdout)
        # 카메라가 없을 때 연습 화면이 안 뜬다
        broken = t.replace("state.practice = true; video.hidden = true; practice.hidden = false;", "state.practice = true;")
        self.assertNotEqual(broken, t)
        site.write_text(broken, "utf-8")
        r = run("check", "부스/index.html", cwd=ws)
        self.assertTrue(any("연습 화면" in l for l in fails(r)), r.stdout)


if __name__ == "__main__":
    unittest.main()
