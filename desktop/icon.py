"""The JARVIS icon, drawn in code (no image files to keep in sync).
The centre colour follows the voice state, like the orb on the dashboard."""
from PIL import Image, ImageDraw

STATE_COLORS = {
    "off": (90, 106, 128), "starting": (255, 210, 125), "sleeping": (86, 112, 143),
    "listening": (76, 163, 255), "recognizing": (127, 208, 255), "thinking": (180, 140, 255),
    "speaking": (141, 224, 176), "mic_error": (255, 146, 146),
}


def make_icon(state="sleeping", size=64):
    color = STATE_COLORS.get(state, STATE_COLORS["sleeping"])
    big = size * 4                                   # draw large, then shrink: smooth edges
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, big - 4, big - 4), fill=(7, 17, 31, 255), outline=(76, 163, 255, 255),
              width=big // 14)
    c, r = big / 2, big * 0.2
    d.ellipse((c - r, c - r, c + r, c + r), fill=color + (255,))
    return img.resize((size, size), Image.LANCZOS)


def save_ico(path):
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    make_icon("listening", 256).save(path, format="ICO", sizes=sizes)
    return path
