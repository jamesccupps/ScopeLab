"""Makes docs/images/social-preview.png (1280 x 640, for link previews of the project page) from docs/images/chat.png.
Runs where Pillow and matplotlib's fonts are, e.g. the workbench image:
  docker run --rm --entrypoint python -v "<ScopeLab>/docs/images:/img" -v "<ScopeLab>/tests/integration/demo:/demo:ro" \
    scopelab-workbench:test /demo/social_preview.py /img"""
import pathlib
import sys

import matplotlib
from PIL import Image, ImageDraw, ImageFilter, ImageFont

out_dir = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "docs/images")
fonts = pathlib.Path(matplotlib.get_data_path()) / "fonts" / "ttf"
bold = ImageFont.truetype(str(fonts / "DejaVuSans-Bold.ttf"), 64)
mid = ImageFont.truetype(str(fonts / "DejaVuSans.ttf"), 25)
small = ImageFont.truetype(str(fonts / "DejaVuSans.ttf"), 19)

W, H = 1280, 640
BG, TEXT, DIM, ACCENT = (11, 14, 19), (230, 235, 241), (154, 166, 180), (60, 207, 180)
img = Image.new("RGB", (W, H), BG)
d = ImageDraw.Draw(img)

# the screenshot on the right, with rounded corners and a soft shadow
shot = Image.open(out_dir / "chat.png").convert("RGB")
sw = 700
shot = shot.resize((sw, int(shot.height * sw / shot.width)), Image.LANCZOS)
sh = min(shot.height, 520)
shot = shot.crop((0, 0, sw, sh))
mask = Image.new("L", (sw, sh), 0)
ImageDraw.Draw(mask).rounded_rectangle((0, 0, sw - 1, sh - 1), 14, fill=255)
sx, sy = W - sw - 40, (H - sh) // 2
shadow = Image.new("L", (W, H), 0)
ImageDraw.Draw(shadow).rounded_rectangle((sx + 6, sy + 10, sx + sw + 6, sy + sh + 10), 16, fill=140)
img.paste((0, 0, 0), (0, 0), shadow.filter(ImageFilter.GaussianBlur(14)))
img.paste(shot, (sx, sy), mask)
d.rounded_rectangle((sx, sy, sx + sw - 1, sy + sh - 1), 14, outline=(40, 48, 60), width=2)

# the logo and the words on the left
x, y = 56, 150
d.rounded_rectangle((x, y, x + 64, y + 64), 16, fill=ACCENT)
d.polygon([(x + 32, y + 12), (x + 48, y + 18), (x + 48, y + 30), (x + 44, y + 42), (x + 32, y + 52),
           (x + 20, y + 42), (x + 16, y + 30), (x + 16, y + 18)], fill=BG)
d.text((x, y + 84), "ScopeLab", font=bold, fill=TEXT)
lines = ["Your own AI security lab,", "on your own computer."]
for i, line in enumerate(lines):
    d.text((x, y + 172 + i * 34), line, font=mid, fill=TEXT)
for i, line in enumerate(["Kali tools · Ghidra · a sandbox VM", "Local or cloud models", "Only the targets you allow"]):
    d.text((x, y + 260 + i * 28), line, font=small, fill=DIM)
d.text((x, H - 56), "Free and open source · MIT", font=small, fill=ACCENT)

img.save(out_dir / "social-preview.png", optimize=True)
print("wrote", out_dir / "social-preview.png")
