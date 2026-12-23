"""ক্যাপশনের সাজ: **মোটা লাইন** আর "> " লাইনকে Telegram-এর bold ও quote বক্স বানায় (পাঠানোর মুহূর্তে)।"""
import re

from aiogram.types import MessageEntity

STYLE_PROMPT = """
উত্তরের গঠন হুবহু এমন হবে (মাঝে ফাঁকা লাইন, প্রতিটি কোট-লাইনের শুরুতে "> "):
**🔥 Premium Lightroom Preset Pack 🍃**

> যারা এই প্রিমিয়াম Preset ফাইলটি নিতে আগ্রহী, তারা দ্রুত ইনবক্স করুন।

> 💎 এটি একটি Paid Preset Pack।
> ফ্রিতে নেওয়ার জন্য কেউ ইনবক্স করবেন না।

**📩 আগ্রহীরা ইনবক্স করুন**
ছবি ও প্রিসেটের ধরনের সাথে মানানসই ইমোজি ব্যবহার করবে, শিরোনাম ও প্রথম কোটের ভাষা বিষয় অনুযায়ী বদলাতে পারো।
প্রিসেটটি ফ্রি বলে জানানো থাকলে Paid-এর কোট বাদ দেবে।"""


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def render(text: str):
    """(পরিষ্কার লেখা, entities); এই সাজের লেখা না হলে None।"""
    if not text or not re.search(r"(?m)^> ", text) or "**" not in text:
        return None
    lines, entities, offset, quote = [], [], 0, None

    def close():
        nonlocal quote
        if quote is not None:
            entities.append(MessageEntity(type="blockquote", offset=quote, length=offset - 1 - quote))
            quote = None

    for raw in text.split("\n"):
        if raw.startswith("> "):
            line = raw[2:]
            if quote is None:
                quote = offset
        else:
            close()
            line = raw
        bold = re.fullmatch(r"\*\*(.+)\*\*", line)
        if bold:
            line = bold.group(1)
            entities.append(MessageEntity(type="bold", offset=offset, length=_units(line)))
        lines.append(line)
        offset += _units(line) + 1
    close()
    return "\n".join(lines), entities


def _apply(item, text_field: str, entity_field: str):
    done = render(getattr(item, text_field, None))
    if not done or getattr(item, entity_field, None):
        return item
    return item.model_copy(update={text_field: done[0], entity_field: done[1], "parse_mode": None})


async def style_middleware(make_request, bot, method):
    fields = type(method).model_fields
    if "media" in fields and isinstance(getattr(method, "media", None), list):
        method = method.model_copy(update={"media": [_apply(m, "caption", "caption_entities") for m in method.media]})
    elif "caption" in fields:
        method = _apply(method, "caption", "caption_entities")
    elif "text" in fields and "entities" in fields:
        method = _apply(method, "text", "entities")
    return await make_request(bot, method)


_ANGLES = ("সিনেমাটিক মুড", "ন্যাচারাল স্কিন টোন", "রঙের গভীরতা", "গোল্ডেন আওয়ারের আমেজ", "পোর্ট্রেট ছবি",
           "সোশ্যাল মিডিয়ার ফিড", "এক ট্যাপে এডিট", "ব্যাকগ্রাউন্ডের আবহ", "ট্রাভেল ও আউটডোর ছবি", "উৎসবের ছবি")
_recent: list = []  # শেষ কয়েকটি ক্যাপশন, যাতে পুনরাবৃত্তি না হয়
_turn = 0


def fresh_request() -> str:
    """প্রতিবার ভিন্ন বিষয়, আর আগের ক্যাপশনগুলো এড়ানোর অনুরোধ।"""
    global _turn
    angle = _ANGLES[_turn % len(_ANGLES)]
    _turn += 1
    ask = (f"\nএবারের বিষয়: {angle}। শিরোনাম, ইমোজি ও কোটের বাক্য নতুনভাবে লেখো; গঠন আর অর্থ একই থাকবে "
           "(উপরের নমুনার বাক্য হুবহু কপি করবে না)।")
    if _recent:
        ask += "\nএই আগের ক্যাপশনগুলোর মতো লিখবে না:\n" + "\n---\n".join(_recent)
    return ask


def remember(text: str):
    _recent.append(text[:300])
    del _recent[:-5]
