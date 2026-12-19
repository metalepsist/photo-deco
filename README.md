# photo-deco

A Claude Code skill that builds a four-cut photo booth web page as a single HTML file.
The page takes several shots in a row with the camera and combines them into one PNG decorated with a frame and stickers. People can then email it, save it to Google Drive or save it to their device. Claude starts from a template and only fills in the settings. Photos are made on the device, and there is no server.

![Template preview](assets/booth-preview.png)

## Layout

```text
photo-deco/              repository root = skill folder
├─ SKILL.md              the steps Claude follows
├─ assets/booth.html     photo booth template (screens, camera, compositing and saving are all in here)
├─ references/설정.md    explains each setting in booth-config, with examples
├─ scripts/booth.py      new · check · inline
└─ tests/                unittest
```

## Install

```bash
git clone https://github.com/metalepsist/photo-deco ~/.claude/skills/photo-deco
```

To use it in one project only, clone it into `<project>/.claude/skills/photo-deco`. After you reopen Claude Code, it will use the skill for requests like "네컷 포토부스 만들어줘" ("Make me a four-cut photo booth").

## Requirements

- Python 3.9 or later (`python3`)
- Playwright and Chromium for the flow check (`check`):

```bash
python3 -m pip install playwright
python3 -m playwright install chromium
```

Without them, `check` prints install instructions and stops with exit code 2. Until you install them, `check --no-browser` can still check the settings and HTML.

## Usage

In Claude Code: "겨울 행사용 네컷 포토부스 만들어줘. 이름은 메리네컷, 그림은 ./재료/assets 에 있어" ("Make a four-cut photo booth for a winter event. Call it 메리네컷. The pictures are in ./재료/assets")

To run it yourself:

```bash
S=~/.claude/skills/photo-deco
python3 $S/scripts/booth.py new 부스/index.html --title "메리네컷"   # copies the template + creates assets/
# fill in booth-config, the :root colors and the sticker lines in 부스/index.html (see references/설정.md)
python3 $S/scripts/booth.py check 부스/index.html --shots             # full run with a fake camera + 9 screenshots → 부스-화면/
python3 $S/scripts/booth.py inline 부스/index.html                    # one file with the pictures embedded → 부스/index-한파일.html
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Without Playwright and Chromium, only the flow tests are skipped.
