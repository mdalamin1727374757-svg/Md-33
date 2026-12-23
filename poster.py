"""/poster : কমপক্ষে ২টি ছবি থেকে প্রচার-পোস্টার। ২টি = Before/After, ৩–৫টি = কোলাজ (শুধু অ্যাডমিন)।"""
import asyncio
import io
import time
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, Message
from PIL import Image, ImageDraw, ImageFont, ImageOps

import publisher
from admins import is_admin
from db import db

router = Router()
PRIORITY = 3  # সাধারণ ছবি-হ্যান্ডলারের আগে
_wait: dict = {}  # uid -> {"t", "title", "photos": {message_id: bytes}, "task"}
TTL = 600
MAX_PHOTOS = 5
ALBUM_WAIT = 3
GOLD, WHITE, DARK = (255, 200, 30), (255, 255, 255), (8, 8, 8)
W, H = 1536, 1024


def _font(size, name="Poppins-Bold.ttf"):
    return ImageFont.truetype(str(Path(__file__).with_name(name)), size)


def _place(canvas, raw, box):
    x0, y0, x1, y1 = box
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    canvas.paste(ImageOps.fit(img, (x1 - x0, y1 - y0), centering=(0.5, 0.2)), (x0, y0))


def _shade(canvas, x0, x1, top):
    """নিচের দিকে ধীরে কালো ছায়া, যাতে লেখা পড়া যায়।"""
    mask = Image.new("L", (1, H - top))
    for y in range(H - top):
        mask.putpixel((0, y), min(245, int(330 * y / (H - top))))
    canvas.paste(DARK, (x0, top, x1, H), mask.resize((x1 - x0, H - top)))


def _text(draw, xy, text, size, fill=WHITE, anchor="mm", name="Poppins-Bold.ttf"):
    draw.text(xy, text, font=_font(size, name), fill=fill, anchor=anchor, stroke_width=2, stroke_fill=DARK)


def _title(draw, x, y, title):
    _text(draw, (x + 30, y), "Cinematic", 62, WHITE, "lm", "Poppins-BoldItalic.ttf")
    size = 74
    while size > 30 and _font(size).getlength(title) > 650:
        size -= 2
    _text(draw, (x + 8, y + 78), title, size, GOLD, "lm")
    draw.rectangle((x + 8, y + 127, x + 658, y + 131), fill=GOLD)
    _text(draw, (x + 333, y + 157), "Blur Background  •  Enhance Colors  •  Premium Look", 24)


def _features(draw, x, y):
    for i, (kind, label) in enumerate((("sliders", "Lightroom\nPreset"), ("gem", "Premium\nQuality"), ("bolt", "Instant\nDownload"))):
        cx = x + i * 132
        draw.ellipse((cx - 36, y - 36, cx + 36, y + 36), fill=DARK, outline=GOLD, width=3)
        if kind == "gem":
            draw.polygon([(cx - 22, y - 6), (cx - 11, y - 18), (cx + 11, y - 18), (cx + 22, y - 6), (cx, y + 20)], outline=GOLD, width=3)
        elif kind == "bolt":
            draw.polygon([(cx + 6, y - 24), (cx - 14, y + 4), (cx - 1, y + 4), (cx - 7, y + 24), (cx + 15, y - 6), (cx + 2, y - 6)], fill=GOLD)
        else:
            for dy, knob in ((-13, 8), (0, -9), (13, 3)):
                draw.line((cx - 20, y + dy, cx + 20, y + dy), fill=GOLD, width=3)
                draw.ellipse((cx + knob - 5, y + dy - 5, cx + knob + 5, y + dy + 5), fill=GOLD)
        draw.multiline_text((cx, y + 68), label, font=_font(20), fill=WHITE, anchor="mm", align="center", spacing=2)


def _social(draw, cx, y):
    _text(draw, (cx, y - 14), "Telegram • TikTok • Facebook", 19)
    draw.rounded_rectangle((cx - 120, y + 8, cx + 120, y + 56), 24, fill=GOLD)
    draw.text((cx, y + 32), "Max Ideator", font=_font(28), fill=DARK, anchor="mm")


def _brand(canvas, x, y, logo):
    """নিজের লোগো (/setlogo) থাকলে সেটি, না থাকলে লেখা।"""
    if logo:
        img = Image.open(io.BytesIO(logo)).convert("RGBA")
        img.thumbnail((200, 160))
        canvas.paste(img, (x, y), img)
        return
    draw = ImageDraw.Draw(canvas)
    _text(draw, (x + 100, y + 35), "Max Ideator", 34, GOLD)
    _text(draw, (x + 100, y + 72), "Think • Create • Inspire", 17)


def _arrow(draw, x, y):
    """x দাগের ওপর ডানমুখী তীর: বাঁয়ের আসল ছবি → ডানের এডিট করা ছবি।"""
    draw.polygon([(x - 54, y - 16), (x + 8, y - 16), (x + 8, y - 42), (x + 60, y), (x + 8, y + 42),
                  (x + 8, y + 16), (x - 54, y + 16)], fill=GOLD, outline=DARK, width=3)


def _boxes(count):
    """কোলাজের ডান পাশের ঘর।"""
    left, mid, right, half = 702, 1115, W, H // 2
    cells = {2: [(left, 0, right, half), (left, half, right, H)],
             3: [(left, 0, mid, half), (mid, 0, right, half), (left, half, right, H)],
             4: [(left, 0, mid, half), (mid, 0, right, half), (left, half, mid, H), (mid, half, right, H)]}
    return cells[count]


def make_poster(photos: list, title: str = "Lightroom Preset", logo: bytes = None) -> bytes:
    if not 2 <= len(photos) <= MAX_PHOTOS:
        raise ValueError("২ থেকে ৫টি ছবি লাগবে")
    if not title.isascii():  # ফন্টে বাংলা নেই, বাক্স দেখায়
        title = "Lightroom Preset"
    canvas = Image.new("RGB", (W, H), DARK)
    if len(photos) == 2:
        _place(canvas, photos[0], (0, 0, 766, H))
        _place(canvas, photos[1], (770, 0, W, H))
        _shade(canvas, 0, W, 700)
        draw = ImageDraw.Draw(canvas)
        draw.rectangle((766, 0, 769, H), fill=GOLD)
        for x, text, bg, fg in ((38, "Before", (40, 40, 40), WHITE), (730 + 70, "After", GOLD, DARK)):
            draw.rounded_rectangle((x, 32, x + 160, 90), 29, fill=bg)
            draw.text((x + 80, 61), text, font=_font(32, "Poppins-BoldItalic.ttf"), fill=fg, anchor="mm")
        draw.polygon([(714, 420), (776, 420), (776, 394), (828, 436), (776, 478), (776, 452), (714, 452)],
                     fill=GOLD, outline=DARK, width=3)  # দাগের ওপর: Before → After (এডিট করা ছবি)
        _title(draw, 40, 815, title)
        _features(draw, 862, 885)
        _social(draw, 1368, 890)
        _brand(canvas, 1310, 16, logo)
    else:
        _place(canvas, photos[0], (0, 0, 698, H))
        boxes = _boxes(len(photos) - 1)
        for raw, box in zip(photos[1:], boxes):
            _place(canvas, raw, box)
        _shade(canvas, 0, 698, 610)
        draw = ImageDraw.Draw(canvas)
        for x0, y0, x1, y1 in boxes:
            draw.rectangle((x0 - 4, y0 - 2, x1, y1 + 1), outline=GOLD, width=4)
        _arrow(draw, 700, 420)
        _title(draw, 16, 722, title)
        _features(draw, 62, 930)
        _social(draw, 546, 928)
        _brand(canvas, 20, 16, logo)
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=92)
    return out.getvalue()


async def _logo(bot: Bot):
    row = db.execute("SELECT value FROM shop_settings WHERE key='logo'").fetchone()
    if not row:
        return None
    try:
        return (await bot.download(row[0])).read()
    except Exception:
        return None


async def _build(message: Message, bot: Bot, uid: int):
    state = _wait.pop(uid, None)
    if not state:
        return
    photos = [state["photos"][k] for k in sorted(state["photos"])][:MAX_PHOTOS]
    try:
        result = await asyncio.to_thread(make_poster, photos, state["title"], await _logo(bot))
    except Exception as exc:
        return await message.answer(f"❌ পোস্টার বানানো যায়নি: {exc}")
    sent = await message.answer_photo(BufferedInputFile(result, "poster.jpg"), caption="🤖 AI ক্যাপশন লিখছে...")
    await publisher.stage_poster(bot, uid, message.chat.id, sent.message_id, sent.photo[-1].file_id, state["title"])


@router.message(Command("poster"))
async def start(message: Message, command: CommandObject):
    uid = message.from_user.id
    if not is_admin(uid) or message.chat.type != "private":
        return
    name = (command.args or "").strip()[:40]
    if name.lower() == "cancel":
        _wait.pop(uid, None)
        return await message.answer("বাতিল করা হলো।")
    _wait[uid] = {"t": time.time(), "title": name or "Lightroom Preset", "photos": {}, "task": None}
    await message.answer("কমপক্ষে ২টি, সর্বোচ্চ ৫টি ছবি পাঠান।\n২টি = Before/After (আগে Before), ৩–৫টি = কোলাজ (প্রথমটি Before, বড়; বাকিগুলো এডিট করা)।\n"
                         "একটা একটা পাঠালে শেষে লিখুন: তৈরি\n(বাতিল: /poster cancel)")


@router.message(Command("setlogo"), F.chat.type == "private")
async def setlogo(message: Message):
    if not is_admin(message.from_user.id):
        return
    source = message.reply_to_message
    file_id = None
    if source and source.photo:
        file_id = source.photo[-1].file_id
    elif source and source.document and (source.document.mime_type or "").startswith("image/"):
        file_id = source.document.file_id
    if not file_id:
        return await message.answer("লোগোর PNG ফাইল (File হিসেবে) পাঠিয়ে সেটিতে রিপ্লাই দিয়ে /setlogo লিখুন।")
    db.execute("INSERT OR REPLACE INTO shop_settings VALUES('logo',?)", (file_id,))
    await message.answer("✅ লোগো বসানো হয়েছে।")


def _state(message: Message):
    user = message.from_user
    state = _wait.get(user.id) if user else None
    if state and message.chat.type == "private" and time.time() - state["t"] < TTL:
        return state
    return None


@router.message(F.photo, lambda m: _state(m) is not None)
async def receive(message: Message, bot: Bot):
    uid = message.from_user.id
    data = (await bot.download(message.photo[-1])).read()
    state = _wait.get(uid)
    if not state or len(state["photos"]) >= MAX_PHOTOS:
        return
    state["photos"][message.message_id] = data
    state["t"] = time.time()
    if state["task"]:
        state["task"].cancel()
        state["task"] = None
    count = len(state["photos"])
    if count == MAX_PHOTOS:
        return await _build(message, bot, uid)
    if message.media_group_id:  # অ্যালবাম: সব ছবি আসার পর নিজে বানাবে
        async def later():
            await asyncio.sleep(ALBUM_WAIT)
            state["task"] = None
            if len(state["photos"]) >= 2:
                await _build(message, bot, uid)
            else:
                await message.answer("আরও অন্তত ১টি ছবি লাগবে।")

        state["task"] = asyncio.create_task(later())
        return
    await message.answer("আরও অন্তত ১টি ছবি লাগবে।" if count < 2 else f"{count}টি ছবি পেয়েছি। আরও পাঠান, অথবা লিখুন: তৈরি")


@router.message(F.text.in_({"তৈরি", "তৈরী", "done"}), lambda m: _state(m) is not None)
async def done(message: Message, bot: Bot):
    if len(_wait[message.from_user.id]["photos"]) < 2:
        return await message.answer("২টির কম ছবিতে পোস্টার হয় না। আরও ছবি পাঠান।")
    await _build(message, bot, message.from_user.id)
