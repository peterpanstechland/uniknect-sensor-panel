"""Rasterize the UI's small font subset; Noto CJK and DejaVu retain their licenses."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SMALL = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 10)
BIG = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 20)
CJK = ImageFont.truetype("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 12, index=2)


def rows(ch, font, w, h):
    im = Image.new("L", (w, h))
    # Keep punctuation on the same baseline as digits, instead of top-aligning
    # every individual glyph's bounding box (which makes 26.8 look like 26'8).
    top = font.getbbox("国" if font is CJK else "0")[1]
    ImageDraw.Draw(im).text((0, -top), ch, font=font, fill=255)
    return [sum((1 << x) for x in range(w) if im.getpixel((x, y)) >= 90) for y in range(h)]


def main():
    chars = sorted(set(ch for ch in (ROOT / "firmware/ui.c").read_text() if ord(ch) > 127))
    def values(r): return "{" + ",".join(str(v) for v in r) + "}"
    text = "/* Generated font subset. See docs/font-licenses.md. */\n#pragma once\n"
    text += "static const unsigned char font_ascii[95][12]={\n" + ",\n".join(values(rows(chr(c), SMALL, 6, 12)) for c in range(32, 127)) + "};\n"
    text += "static const char big_chars[]=\"0123456789.-:%\";\n"
    text += "static const unsigned short font_big[][22]={\n" + ",\n".join(values(rows(c, BIG, 12, 22)) for c in "0123456789.-:%") + "};\n"
    text += "static const struct {unsigned code;unsigned short rows[14];} font_cjk[]={\n"
    text += ",\n".join("{%d,%s}" % (ord(c), values(rows(c, CJK, 12, 14))) for c in chars) + "};\n"
    (ROOT / "firmware/fonts.h").write_text(text)
    print("CJK glyphs", len(chars))


if __name__ == "__main__": main()
