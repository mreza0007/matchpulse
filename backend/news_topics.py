"""Conservative headline topic labels; never infer a player's medical status."""
import re

TOPICS = (
    ("injury", 3, (r"مصدوم", r"آسیب دید", r"دور از میادین", r"injur", r"fitness setback", r"ruled out", r"hamstring", r"surgery", r"medical report", r"lesi[oó]n", r"lesionado")),
    ("suspension", 3, (r"محروم", r"اخراج", r"suspend", r"red card ban", r"sancionad")),
    ("transfer", 2, (r"انتقال", r"نقل و انتقال", r"خرید بازیکن", r"transfer", r"signing", r"joins? ", r"fichaj")),
    ("official", 2, (r"رسمی", r"بیانیه", r"official", r"confirmed", r"comunicado oficial")),
)


def classify_news(headline):
    text = " ".join(str(headline or "").casefold().split())
    if not text:
        return {"topic": None, "importance": 0}
    for topic, importance, patterns in TOPICS:
        if any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns):
            return {"topic": topic, "importance": importance}
    return {"topic": None, "importance": 1}
