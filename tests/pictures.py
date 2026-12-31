"""Draws made-up screenshots to time things on: pages with text, buttons, soft shades and a grainy photo. usage: pictures.py <folder>. Needs Pillow."""
import os
import random
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFont

R = random.Random(8)
WORDS = "open save resize the picture and send it to a model that reads pages then click on next to go on with this order now".split()
os.makedirs(sys.argv[1], exist_ok=True)
for n, (w, h) in enumerate([(2560, 1600), (1920, 1080), (2880, 1800), (1440, 2400)]):
    dark = n == 2
    page = Image.new("RGB", (w, h), (24, 26, 31) if dark else (255, 255, 255))
    d = ImageDraw.Draw(page)
    ink = (225, 228, 232) if dark else (32, 33, 36)
    d.rectangle((0, 0, w, 90), fill=(38, 41, 48) if dark else (241, 243, 244))
    shade = Image.merge("RGB", [Image.linear_gradient("L").resize((w, 260)).point(lambda v, k=k: k + v // 5) for k in (40, 90, 170)])
    page.paste(shade, (0, 90))
    photo = Image.merge("RGB", [ImageChops.add(Image.radial_gradient("L").resize((w // 3, h // 3), Image.BICUBIC), Image.effect_noise((w // 3, h // 3), 24), 2) for _ in range(3)])
    page.paste(photo, (w - w // 3 - 60, 420))
    y = 400
    while y < h - 60:
        size = R.choice([15, 15, 15, 18, 28])
        font = ImageFont.truetype("DejaVuSans.ttf", size)
        d.text((60, y), " ".join(R.choices(WORDS, k=(w // 2) // (size * 3))), fill=ink, font=font)
        if R.random() < .2:
            y += size * 2
            d.rounded_rectangle((60, y, 260, y + 44), 8, fill=(26, 115, 232))
            d.text((84, y + 12), "Add to order", fill="white", font=ImageFont.truetype("DejaVuSans.ttf", 16))
            y += 50
        y += size * 2
    page.save(os.path.join(sys.argv[1], f"{n + 1}.png"))
