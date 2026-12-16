"""Draw journals/ui/share.png, the picture a link to the site shows on social sites (1200 x 630).

The OSCR wordmark in white and the word "Journals" in Lora Bold on OSCR blue, then the tagline in Source Sans Pro.
Run after a build (the TTF fonts are unpacked into dist/fonts/pdf):  python3 make_share.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
BLUE, WHITE, PALE = (7, 63, 140), (255, 255, 255), (214, 226, 242)
W, H = 1200, 630

img = Image.new("RGB", (W, H), BLUE)
logo = Image.open(HERE / "dist" / "oscr.png").convert("RGBA")
alpha = logo.getchannel("A")
white = Image.new("RGBA", logo.size, WHITE + (255,))
white.putalpha(alpha)
lh = 130
white = white.resize((round(logo.width * lh / logo.height), lh), Image.LANCZOS)
img.paste(white, (90, 170), white)
d = ImageDraw.Draw(img)
fonts = HERE / "dist" / "fonts" / "pdf"
lora = ImageFont.truetype(str(fonts / "Lora-Bold.ttf"), 112)
d.text((90 + white.width + 36, 170 + lh - 8), "Journals", font=lora, fill=WHITE, anchor="ls")
sans = ImageFont.truetype(str(fonts / "SourceSansPro-Regular.ttf"), 40)
d.text((92, 420), "Independent, signed peer review of the link", font=sans, fill=PALE)
d.text((92, 470), "between a paper and its code.", font=sans, fill=PALE)
d.rectangle((90, 560, 1110, 563), fill=PALE)
img.save(HERE / "share.png", optimize=True)
print("share.png", img.size)
