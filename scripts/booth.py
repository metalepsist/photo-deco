#!/usr/bin/env python3
"""photo-deco — 네컷 포토부스 단일 HTML 을 틀에서 만들고 검사한다.

  new    <폴더/index.html> [--title 이름]   틀(assets/booth.html)을 통째로 옮기고 이름을 넣는다. 옆에 assets/ 폴더를 만든다
  check  <index.html> [--shots [폴더]] [--no-browser]
                                            설정(booth-config)·스티커·바깥 주소·빠진 그림을 보고,
                                            가짜 카메라 브라우저로 입장 → 고르기 → 자동 연속 촬영 → 합성 PNG → 저장·드라이브·메일,
                                            카메라 없음 → 연습 화면까지 한 바퀴 돈다. --shots 면 화면마다 한 장씩 찍는다
                                            --no-browser: 브라우저 없이 설정·HTML 만 본다
  inline <index.html> [--out 파일]          assets/ 그림을 data URL 로 넣은 한 파일을 만든다 (원본은 그대로)

끝 코드: 0 통과 · 1 고칠 것이 있다(✗ 줄) · 2 실행 환경 문제(파일 없음·브라우저 없음)
"""
from __future__ import annotations

import argparse
import base64
import html as htmlmod
import json
import mimetypes
import re
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
TEMPLATE = SKILL / "assets/booth.html"

CONFIG_RE = re.compile(r"""<script\b[^>]*\bid=["']booth-config["'][^>]*>(.*?)</script\s*>""", re.S | re.I)
STICKER_RE = re.compile(r"""<img\b[^>]*\bdata-sticker=["']([^"']+)["'][^>]*>""", re.I)
NAME_LIKE = re.compile(r"^[\w가-힣-]+$")   # 글자·숫자로만 된 값은 그림 이름으로 본다(이모지·기호는 글자 스티커)
PATTERNS = {"plain", "dots", "stripes", "check", "snow"}
WIDE = {"phone-right", "phone-left", "phone-center", "plain"}
FALL = {"none", "snow", "confetti", "hearts"}
DEFAULT_NAME = "포토부스"
LAUNCH_ARGS = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--allow-file-access-from-files",
               "--autoplay-policy=no-user-gesture-required"]
PHONE = (390, 844)
DESK = (1280, 800)
SHOT_NAMES = ["폰-1-입장", "폰-2-고르기", "폰-3-촬영", "폰-4-받기", "폰-5-받기-최대컷", "폰-6-연습화면",
              "데스크톱-1-입장", "데스크톱-2-고르기", "데스크톱-4-받기"]
TEST_MAIL = "me@example.com"

INSTALL_HINT = ("브라우저 흐름 검사에는 Playwright 와 Chromium 이 필요하다:\n"
                "    python3 -m pip install playwright\n"
                "    python3 -m playwright install chromium\n"
                "설치 없이 설정·HTML 만 보려면 --no-browser 를 붙인다.")

# 공유 창이 없는 브라우저(데스크톱 대부분)처럼 — navigator.share 를 지운다. 보낸 일은 booth:send 이벤트로 모은다
NO_SHARE_JS = """
try { delete Navigator.prototype.share; delete Navigator.prototype.canShare; } catch (e) {}
window.__sent = [];
document.addEventListener("booth:send", (e) => window.__sent.push(e.detail));
"""
SHARE_JS = """() => {
  window.__shared = [];
  navigator.canShare = (d) => !!(d && d.files && d.files.length);
  navigator.share = async (d) => { window.__shared.push({n: d.files.length, type: d.files[0].type, name: d.files[0].name, size: d.files[0].size}); };
}"""
NO_CAMERA_JS = """
if (navigator.mediaDevices) navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException("거절", "NotAllowedError"));
"""

# 페이지가 바깥에서 불러오는 것 — 사진이 기기 밖으로 나가지 않는다는 약속을 지키고, 오프라인 행사장에서도 돌게 막는다
EXTERNAL_RE = re.compile(r"""<(?:script|img|link|iframe|video|audio|source)\b[^>]*\b(?:src|href)\s*=\s*["']?(?:https?:)?//""", re.I)
CSS_EXTERNAL_RE = re.compile(r"""@import|url\(\s*["']?(?:https?:)?//""", re.I)
SCRIPT_RE = re.compile(r"<script\b[^>]*>.*?</script\s*>", re.S | re.I)
# 상대 경로로 부르는 그림 — src="assets/…", url(assets/…)
LOCAL_SRC_RE = re.compile(r"""(\b(?:src|poster)\s*=\s*)(["'])(?!data:|blob:|https?:|//|#|mailto:)([^"']+)\2""", re.I)
LOCAL_URL_RE = re.compile(r"""url\(\s*(["']?)(?!data:|blob:|https?:|//|#)([^"')]+)\1\s*\)""", re.I)


class Stop(Exception):
    """실행 환경 문제 — 끝 코드 2."""


def die(msg: str) -> None:
    raise Stop(msg)


# ── 설정 ───────────────────────────────────────────────────────────────

def is_booth(text: str) -> bool:
    return bool(CONFIG_RE.search(text))


def read_config(text: str):
    """(설정 dict 또는 None, 오류 글 또는 None)."""
    m = CONFIG_RE.search(text)
    if not m:
        return None, '설정 블록 <script type="application/json" id="booth-config">이 없다 — `booth.py new …`로 다시 시작한다'
    try:
        cfg = json.loads(htmlmod.unescape(m.group(1)) if "&quot;" in m.group(1) else m.group(1))
    except json.JSONDecodeError as e:
        return None, f"설정(booth-config)이 JSON 이 아니다 — {e.lineno}번째 줄 {e.colno}칸: {e.msg}. 쉼표·따옴표를 고친다"
    if not isinstance(cfg, dict):
        return None, "설정(booth-config)은 { … } 한 덩어리여야 한다"
    return cfg, None


def config_problems(text: str):
    """설정만 보고 아는 것 — (bad, warn)."""
    cfg, err = read_config(text)
    if err:
        return [err], []
    bad: list = []
    warn: list = []
    stickers = set(STICKER_RE.findall(re.sub(r"<!--.*?-->", "", text, flags=re.S)))   # 주석 속 본보기 줄은 빼고
    intro = cfg.get("intro")
    if not isinstance(intro, dict) or not str(intro.get("title", "")).strip():
        bad.append("설정 intro.title(입장 화면 큰 제목)이 비었다")
    name = str(cfg.get("name", "")).strip()
    if not name:
        bad.append("설정 name(머리에 보이는 이름)이 비었다")
    elif name == DEFAULT_NAME:
        warn.append(f"설정 name 이 틀 그대로 '{DEFAULT_NAME}'다 — 사용자가 준 이름으로 바꾼다(없으면 그대로 둬도 된다)")
    cuts = cfg.get("cuts")
    if not isinstance(cuts, list) or not cuts or not all(isinstance(n, int) and 1 <= n <= 8 for n in cuts):
        bad.append("설정 cuts 는 1~8 사이 정수 목록이다 (예: [4, 8])")
    frames = cfg.get("frames")
    if not isinstance(frames, list) or not frames:
        bad.append("설정 frames 가 비었다 — 프레임을 하나 이상 둔다")
        frames = []
    ids = []
    for i, f in enumerate(frames):
        where = f"frames[{i}]"
        if not isinstance(f, dict):
            bad.append(f"설정 {where} 가 {{ … }}가 아니다")
            continue
        for k in ("id", "name", "paper", "ink"):
            if not str(f.get(k, "")).strip():
                bad.append(f"설정 {where}.{k} 가 비었다")
        ids.append(f.get("id"))
        if f.get("pattern", "plain") not in PATTERNS:
            bad.append(f"설정 {where}.pattern 은 {' · '.join(sorted(PATTERNS))} 중 하나다 ('{f.get('pattern')}')")
        keys = list(f.get("stickers") or []) + ([f["hero"]] if f.get("hero") else [])
        missing = [k for k in keys if isinstance(k, str) and NAME_LIKE.match(k) and k not in stickers]
        if missing:
            bad.append(f"설정 {where} 가 부르는 스티커 그림이 library 에 없다: {', '.join(missing[:4])} — "
                       f'<div class="library">에 <img data-sticker="{missing[0]}" src="assets/…" alt="…">를 넣거나 이름을 맞춘다')
    if len(ids) != len(set(ids)):
        bad.append("설정 frames 의 id 가 겹친다")
    if cfg.get("wide", "phone-right") not in WIDE:
        bad.append(f"설정 wide 는 {' · '.join(sorted(WIDE))} 중 하나다")
    deco = cfg.get("deco") or {}
    if isinstance(deco, dict) and deco.get("fall", "none") not in FALL:
        bad.append(f"설정 deco.fall 은 {' · '.join(sorted(FALL))} 중 하나다")
    mail = cfg.get("mail")
    if not isinstance(mail, dict) or not mail.get("subject"):
        bad.append("설정 mail.subject(메일 제목)가 비었다")
    if not str(cfg.get("file", "")).lower().endswith(".png"):
        bad.append("설정 file(내려받는 파일 이름)은 .png 로 끝난다")
    unused = sorted(stickers - {k for f in frames if isinstance(f, dict) for k in list(f.get("stickers") or []) + [f.get("hero")]})
    if unused:
        warn.append(f"library 의 스티커 그림 {len(unused)}개를 어느 프레임도 부르지 않는다: {', '.join(unused[:4])} — frames[].stickers 에 넣거나 뺀다")
    return bad, warn


def _local_refs(text: str) -> list:
    """페이지가 상대 경로로 부르는 그림 — 주석·스크립트(설정 블록 포함)는 빼고. 스크립트 안의 src= 는 blob 주소 같은 코드다."""
    body = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    body = SCRIPT_RE.sub("", body)
    refs = [m.group(3) for m in LOCAL_SRC_RE.finditer(body)] + [m.group(2) for m in LOCAL_URL_RE.finditer(body)]
    return list(dict.fromkeys(r.split("#", 1)[0].split("?", 1)[0] for r in refs if r.strip()))


def page_problems(site: Path, text: str):
    """HTML 만 보고 아는 것 — (bad, warn). 바깥 주소 불러오기, 없는 그림 파일."""
    bad: list = []
    body = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    styles = " ".join(re.findall(r"<style\b[^>]*>(.*?)</style\s*>", body, re.S | re.I))
    if EXTERNAL_RE.search(body) or CSS_EXTERNAL_RE.search(styles):
        bad.append("바깥 주소에서 무언가를 불러온다(스크립트·그림·서체) — 그림은 assets/ 에 두고 상대 경로로 부른다")
    gone = [r for r in _local_refs(text) if not (site.parent / r).is_file()]
    if gone:
        bad.append(f"부르는 그림 파일이 없다: {', '.join(gone[:4])} — {site.parent.name}/ 아래 그 경로에 둔다")
    return bad, []


# ── 흐름 검사(브라우저) ───────────────────────────────────────────────

def _screen(pg) -> str:
    return pg.evaluate("() => document.body.dataset.screen || ''")


def _overflow(pg) -> int:
    return pg.evaluate("() => document.documentElement.scrollWidth - innerWidth")


def _shoot_round(pg, cuts: int, sec: int):
    """셔터를 눌러 받기 화면까지 시계를 돌린다. 못 가면 이유를 돌려준다."""
    pg.click("#shutter")
    for _ in range((sec + 1) * cuts + 8):
        pg.clock.run_for(1000)
        pg.wait_for_timeout(30)
        if _screen(pg) == "s-result":
            break
    else:
        done = pg.evaluate("() => document.querySelectorAll('#dots .done').length")
        return f"셔터를 누른 뒤 받기 화면으로 넘어가지 않는다 (찍힌 칸 {done}/{cuts})"
    pg.wait_for_function("() => { const i = document.querySelector('#resultImg'); return i && i.complete && i.naturalWidth > 0; }", timeout=5000)
    return None


def _to_shoot(pg, cuts: int, frame):
    if _screen(pg) != "s-pick":
        return "고르기 화면이 열리지 않는다"
    if pg.locator(f'#cuts [data-cuts="{cuts}"]').count():
        pg.click(f'#cuts [data-cuts="{cuts}"]')
    if frame is not None and pg.locator(f'#frames [data-frame="{frame}"]').count():
        pg.click(f'#frames [data-frame="{frame}"]')
    pg.click("#toShoot")
    if _screen(pg) != "s-shoot":
        return "카메라 켜기를 눌러도 촬영 화면으로 가지 않는다"
    try:   # 카메라가 붙거나 연습 화면이 뜰 때까지
        pg.wait_for_function("() => { const v = document.querySelector('#video'); return (v && v.readyState >= 2) || !document.querySelector('#practice').hidden; }", timeout=6000)
    except Exception:  # noqa: BLE001 -- 카메라가 늦으면 그대로 찍어 본다(연습 화면 여부는 뒤에서 본다)
        pass
    return None


def _result_info(pg) -> dict:
    return pg.evaluate("""async () => {
      const img = document.querySelector('#resultImg');
      let type = '';
      try { type = (await (await fetch(img.src)).blob()).type; } catch (e) { type = 'fetch-fail'; }
      return {w: img.naturalWidth, h: img.naturalHeight, type, title: document.querySelector('#resultTitle').textContent.trim(), alt: img.alt};
    }""")


def booth_flow(site: Path, shots):
    """(bad, warn, info, 찍은 화면) — 브라우저로 한 바퀴. 브라우저가 없으면 Stop."""
    try:
        from playwright.sync_api import sync_playwright  # noqa: PLC0415
    except ImportError:
        die("Playwright 가 없다. " + INSTALL_HINT)
    text = site.read_text("utf-8")
    cfg, err = read_config(text)
    if err or cfg is None:
        return [], [], [], []
    cuts = [n for n in cfg.get("cuts") or [4] if isinstance(n, int)] or [4]
    frames = [f.get("id") for f in cfg.get("frames") or [] if isinstance(f, dict)]
    sec = max(1, round(float(cfg.get("countdown") or 3)))
    bad: list = []
    warn: list = []
    info: list = []
    made: list = []
    errors: list = []
    url = site.resolve().as_uri()

    def snap(pg, name: str, full: bool = False) -> None:
        if shots is None:
            return
        shots.mkdir(parents=True, exist_ok=True)
        p = shots / f"{name}.png"
        pg.screenshot(path=str(p), full_page=full)
        made.append(p)

    def page(b, size, init: str = NO_SHARE_JS):
        ctx = b.new_context(viewport={"width": size[0], "height": size[1]}, accept_downloads=True)
        ctx.add_init_script(init)
        pg = ctx.new_page()
        pg.route(re.compile(r"^(?!file:|data:|blob:|about:|mailto:)"), lambda route: route.abort())
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
        pg.clock.install()
        pg.goto(url, timeout=8000)
        pg.evaluate("() => document.fonts.ready")
        return ctx, pg

    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(args=LAUNCH_ARGS)
        except Exception as e:  # noqa: BLE001 -- 브라우저 실행 파일이 없을 때가 대부분이다
            die(f"Chromium 을 띄우지 못했다 ({str(e).splitlines()[0][:160]}). " + INSTALL_HINT)
        try:
            # ── 폰: 가장 작은 컷 수로 한 바퀴 + 받기 셋 ──
            ctx, pg = page(b, PHONE)
            if _screen(pg) != "s-intro":
                bad.append("처음 화면이 입장 화면(s-intro)이 아니다 — 설정이나 스크립트 오류로 앱이 시작되지 않았다")
                return bad, warn, info, made
            snap(pg, "폰-1-입장", full=True)
            over = {}
            over["입장"] = _overflow(pg)
            pg.click("[data-go='s-pick']")
            pg.clock.run_for(400)
            over["고르기"] = _overflow(pg)
            snap(pg, "폰-2-고르기", full=True)
            why = _to_shoot(pg, cuts[0], frames[0] if frames else None)
            if why:
                bad.append(f"폰: {why}")
                return bad, warn, info, made
            if pg.evaluate("() => !document.querySelector('#practice').hidden"):
                warn.append("가짜 카메라로도 연습 화면이 떴다 — getUserMedia 호출을 본다")
            over["촬영"] = _overflow(pg)
            pg.clock.run_for(300)
            snap(pg, "폰-3-촬영")
            why = _shoot_round(pg, cuts[0], sec)
            if why:
                bad.append(f"폰 {cuts[0]}컷: {why}")
                return bad, warn, info, made
            r = _result_info(pg)
            over["받기"] = _overflow(pg)
            if r["type"] != "image/png":
                bad.append(f"합성 사진이 PNG 가 아니다 ({r['type'] or '없음'})")
            if not r["w"] or r["h"] <= r["w"]:
                bad.append(f"합성 사진 크기가 이상하다 ({r['w']}×{r['h']}) — 세로로 긴 한 장이어야 한다")
            snap(pg, "폰-4-받기", full=True)
            info.append(f"{cuts[0]}컷 합성 {r['w']}×{r['h']} PNG · 제목 '{r['title']}'")
            # 저장
            try:
                with pg.expect_download(timeout=4000) as dl:
                    pg.click("#toSave")
                d = dl.value
                size = Path(d.path()).stat().st_size if d.path() else 0
                if not d.suggested_filename.lower().endswith(".png") or size < 1000:
                    bad.append(f"이 기기에 저장: 내려받은 파일이 이상하다 ({d.suggested_filename}, {size}바이트)")
            except Exception:  # noqa: BLE001 -- 내려받기가 안 일어난 것 자체가 검사 결과다
                bad.append("이 기기에 저장을 눌러도 PNG 가 내려받아지지 않는다")
            # 드라이브 — 공유 창 없음
            try:
                with pg.expect_download(timeout=4000):
                    pg.click("#toDrive")
                note = pg.locator("#driveNote")
                if not note.is_visible() or "drive.google.com" not in (note.locator("a").get_attribute("href") or ""):
                    bad.append("구글 드라이브: 공유 창이 없을 때 내려받은 뒤 drive.google.com 안내가 보이지 않는다")
            except Exception:  # noqa: BLE001 -- 내려받기가 안 일어난 것 자체가 검사 결과다
                bad.append("구글 드라이브: 공유 창이 없을 때 사진이 내려받아지지 않는다")
            # 메일 — 공유 창 없음 → 주소 창 → 내려받기 + mailto
            pg.click("#toMail")
            if not pg.locator("#mailForm").is_visible():
                bad.append("메일로 받기: 공유 창이 없을 때 메일 주소 창이 열리지 않는다")
            else:
                pg.fill("#email", TEST_MAIL)
                try:
                    with pg.expect_download(timeout=4000):
                        pg.click("#mailForm [type=submit]")
                except Exception:  # noqa: BLE001 -- 내려받기가 안 일어난 것 자체가 검사 결과다
                    bad.append("메일로 받기: 주소를 넣고 열기를 눌러도 사진이 내려받아지지 않는다")
                pg.wait_for_timeout(100)
                sent = pg.evaluate("() => window.__sent || []")
                want = "mailto:" + TEST_MAIL.replace("@", "%40")
                if not [s for s in sent if s.get("kind") == "mail" and str(s.get("url", "")).startswith(want)]:
                    bad.append("메일로 받기: 넣은 주소로 mailto 메일 쓰기 창을 열지 않는다")
            # 공유 창이 있을 때
            pg.evaluate(SHARE_JS)
            pg.click("#toMail")
            pg.click("#toDrive")
            pg.wait_for_timeout(100)
            shared = pg.evaluate("() => window.__shared || []")
            if len(shared) < 2 or any(s["n"] != 1 or s["type"] != "image/png" or not s["name"].endswith(".png") for s in shared):
                bad.append(f"공유 창(Web Share)이 있을 때 메일·드라이브가 PNG 파일 하나를 넘기지 않는다 ({shared})")
            # 다시 찍기 → 가장 큰 컷 수
            big = max(cuts)
            pg.click("#again")
            if big != cuts[0] or len(frames) > 1:
                why = _to_shoot(pg, big, frames[-1] if frames else None) or _shoot_round(pg, big, sec)
                if why:
                    bad.append(f"다시 찍기 → {big}컷: {why}")
                else:
                    r2 = _result_info(pg)
                    info.append(f"{big}컷 합성 {r2['w']}×{r2['h']} PNG")
                    if big > 4 and r2["w"] <= r["w"]:
                        warn.append(f"{big}컷 합성이 두 줄로 놓이지 않았다 ({r2['w']}×{r2['h']})")
                    snap(pg, "폰-5-받기-최대컷", full=True)
            elif _screen(pg) != "s-pick":
                bad.append("다시 찍기를 눌러도 고르기 화면으로 가지 않는다")
            wide = [f"{k} {v}px" for k, v in over.items() if v > 2]
            if wide:
                bad.append("폰(390)에서 가로로 넘친다: " + " / ".join(wide))
            ctx.close()

            # ── 카메라 실패 → 연습 화면 ──
            ctx, pg = page(b, PHONE, NO_SHARE_JS + NO_CAMERA_JS)
            pg.click("[data-go='s-pick']")
            why = _to_shoot(pg, cuts[0], None)
            if why:
                bad.append(f"카메라 없음: {why}")
            else:
                pg.clock.run_for(300)
                ok = pg.evaluate("() => !document.querySelector('#practice').hidden && document.querySelector('#camnote').textContent.trim().length > 0")
                if not ok:
                    bad.append("카메라를 못 쓸 때 연습 화면과 안내 글이 나오지 않는다")
                snap(pg, "폰-6-연습화면")
                why = _shoot_round(pg, cuts[0], sec)
                if why:
                    bad.append(f"카메라 없음(연습 화면): {why}")
            ctx.close()

            # ── 데스크톱: 폰 프레임 안에 받기 단추가 들어오나 ──
            ctx, pg = page(b, DESK)
            snap(pg, "데스크톱-1-입장")
            if _overflow(pg) > 2:
                bad.append(f"데스크톱(1280)에서 가로로 넘친다 ({_overflow(pg)}px)")
            pg.click("[data-go='s-pick']")
            pg.clock.run_for(400)
            snap(pg, "데스크톱-2-고르기")
            why = _to_shoot(pg, cuts[0], None) or _shoot_round(pg, cuts[0], sec)
            if not why:
                fit = pg.evaluate("""() => {
                  const box = (document.querySelector('.app') || document.body).getBoundingClientRect();   // 앱이 스크롤되는 칸 — 그 아래(바닥 글·프레임)에 가리면 안 보인다
                  const bottom = Math.min(box.bottom, innerHeight);
                  return ['#toMail', '#toDrive', '#toSave', '#again'].filter(s => { const r = document.querySelector(s).getBoundingClientRect(); return r.bottom > bottom + 1; });
                }""")
                if fit:
                    warn.append("데스크톱(1280×800) 받기 화면에서 " + ", ".join(fit) + " 가 폰 프레임 아래로 밀려 스크롤해야 보인다 — "
                                "/* 참고 디자인 */ 아래에서 .result img 의 max-height 를 줄인다")
                snap(pg, "데스크톱-4-받기")
            else:
                bad.append(f"데스크톱: {why}")
            ctx.close()
        finally:
            b.close()
    if errors:
        bad.append("포토부스 흐름 중 브라우저 오류: " + errors[0][:140])
    if not bad:
        info.append("포토부스 흐름 통과 — 입장·고르기·자동 연속 촬영·합성 PNG·저장·드라이브·메일(공유 창 있음/없음)·카메라 없음(연습 화면)")
    return bad, warn, info, made


# ── 명령 ───────────────────────────────────────────────────────────────

def cmd_new(a) -> int:
    out = Path(a.file)
    if out.suffix.lower() != ".html":
        die("출력은 .html 파일이어야 한다. 예: 부스/index.html")
    if out.exists() and not a.force:
        die(f"이미 있다: {out} — 덮어쓰려면 --force")
    title = a.title or DEFAULT_NAME
    text = TEMPLATE.read_text("utf-8")
    text = re.sub(r"<title>[^<]*</title>", f"<title>{htmlmod.escape(title)}</title>", text, count=1)
    text = re.sub(r'<meta name="description" content="[^"]*">', f'<meta name="description" content="{htmlmod.escape(title)}">', text, count=1)
    text = re.sub(r'("name":\s*)"[^"]*"', lambda m: m.group(1) + json.dumps(title, ensure_ascii=False), text, count=1)
    (out.parent / "assets").mkdir(parents=True, exist_ok=True)   # 그림을 바로 cp 할 수 있게
    out.write_text(text, "utf-8")
    cfg_line = text[:text.find('id="booth-config"')].count("\n") + 1
    print(f"만듦: {out}")
    print(f"  설정은 {cfg_line}줄의 <script id=\"booth-config\"> 한 블록이다 — 이름·입장 문구·컷 수·프레임·스티커·장식을 여기서 바꾼다")
    print("  색·배경 그림은 맨 위 :root (--stage-img:url(assets/배경.webp) 처럼), 스티커 그림은 <div class=\"library\">에 <img data-sticker=\"이름\" src=\"assets/…\" alt=\"…\">")
    print(f"  다 채우면: python3 {Path(__file__).name} check {out} --shots")
    return 0


def cmd_check(a) -> int:
    site = Path(a.file)
    if not site.is_file():
        die(f"파일을 못 찾았다: {site}")
    text = site.read_text("utf-8")
    bad, warn = config_problems(text)
    b2, w2 = page_problems(site, text)
    bad += b2
    warn += w2
    info: list = []
    shots = None
    if a.shots is not None:
        shots = Path(a.shots) if a.shots else site.parent.parent / f"{site.parent.name}-화면"
    if a.no_browser:
        info.append("브라우저 없이 설정·HTML 만 봤다 (--no-browser) — 촬영·받기 흐름은 보지 않았다")
    elif not bad:
        b3, w3, i3, made = booth_flow(site, shots)
        bad += b3
        warn += w3
        info += i3
        if made:
            info.append(f"화면 {len(made)}장을 찍었다: {shots.resolve()}/ — 먼저 폰-4-받기.png·데스크톱-1-입장.png 두 장을 본다")
    else:
        info.append("✗ 가 있어 브라우저 흐름은 돌지 않았다 — 고치고 다시 check")
    print(site)
    for s in bad:
        print(f"  ✗ {s}")
    for s in warn:
        print(f"  ! {s}")
    for s in info:
        print(f"  · {s}")
    print("통과" if not bad else f"고칠 것 {len(bad)}개")
    return 1 if bad else 0


def _data_url(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or ("image/webp" if path.suffix.lower() == ".webp" else "application/octet-stream")
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def cmd_inline(a) -> int:
    site = Path(a.file)
    if not site.is_file():
        die(f"파일을 못 찾았다: {site}")
    text = site.read_text("utf-8")
    base = site.parent.resolve()
    gone = []

    def resolve(ref: str):
        p = (base / ref.split("#", 1)[0].split("?", 1)[0]).resolve()
        try:
            p.relative_to(base)
        except ValueError:
            gone.append(f"{ref} (페이지 폴더 밖)")
            return None
        if not p.is_file():
            gone.append(ref)
            return None
        return p

    count = [0]

    def src(m):
        p = resolve(m.group(3))
        if p is None:
            return m.group(0)
        count[0] += 1
        return f"{m.group(1)}{m.group(2)}{_data_url(p)}{m.group(2)}"

    def url(m):
        p = resolve(m.group(2))
        if p is None:
            return m.group(0)
        count[0] += 1
        return f'url("{_data_url(p)}")'

    # 스크립트(설정 블록 포함)·주석은 손대지 않는다 — 그 안의 src= 는 그림 주소가 아니라 코드다. 그 밖의 조각만 바꾼다
    parts = re.split(r"(<script\b[^>]*>.*?</script\s*>|<!--.*?-->)", text, flags=re.S | re.I)
    new = "".join(part if i % 2 else LOCAL_URL_RE.sub(url, LOCAL_SRC_RE.sub(src, part)) for i, part in enumerate(parts))
    if gone:
        die("그림 파일을 못 찾아 아무것도 쓰지 않았다: " + ", ".join(gone[:5]))
    out = Path(a.out) if a.out else site.with_name(f"{site.stem}-한파일.html")
    if out.resolve() == site.resolve():
        die("--out 이 원본과 같다 — 원본은 그대로 두고 다른 이름으로 쓴다")
    out.write_text(new, "utf-8")
    print(f"만듦: {out} (그림 {count[0]}곳을 파일 안에 넣었다, {len(new.encode('utf-8')) // 1024}KB) — 이 파일 하나만 보내면 된다")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="booth.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("new", help="틀에서 포토부스 페이지를 만든다")
    p.add_argument("file")
    p.add_argument("--title")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_new)
    p = sub.add_parser("check", help="설정·HTML 검사 + 브라우저 흐름 검사")
    p.add_argument("file")
    p.add_argument("--shots", nargs="?", const="", default=None, help="화면마다 한 장씩 찍는다 (기본: <페이지 폴더>-화면/)")
    p.add_argument("--no-browser", action="store_true", help="브라우저 없이 설정·HTML 만 본다")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("inline", help="assets/ 그림을 파일 안에 넣은 한 파일을 만든다")
    p.add_argument("file")
    p.add_argument("--out")
    p.set_defaults(fn=cmd_inline)
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except Stop as e:
        print(f"멈춤: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
