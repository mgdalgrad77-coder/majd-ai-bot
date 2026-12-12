import asyncio
from datetime import datetime, timedelta
import json
import os
import random
import re
import threading
import time
import traceback
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from zoneinfo import ZoneInfo

import discord
from discord import app_commands

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
FREE_AI_API_KEY = os.getenv("FREE_AI_API_KEY", "").strip()
CUSTOM_FREE_MODEL = os.getenv("FREE_AI_MODEL", "").strip()

PRAYER_CHANNEL_ID = os.getenv("PRAYER_CHANNEL_ID", "").strip()
PRAYER_CITY = os.getenv("PRAYER_CITY", "Az Zibarah").strip()
PRAYER_COUNTRY = os.getenv("PRAYER_COUNTRY", "Saudi Arabia").strip()
PRAYER_TIMEZONE = os.getenv("PRAYER_TIMEZONE", "Asia/Riyadh").strip()
ADHKAR_INTERVAL_SECONDS = int(os.getenv("ADHKAR_INTERVAL_SECONDS", "7200"))

RAMADAN_COUNTER_CHANNEL_ID = os.getenv("RAMADAN_COUNTER_CHANNEL_ID", "").strip()
RAMADAN_COUNTER_TEXT_CHANNEL_ID = os.getenv("RAMADAN_COUNTER_TEXT_CHANNEL_ID", "").strip()
RAMADAN_START_DATE = os.getenv("RAMADAN_START_DATE", "2027-02-07").strip()
RAMADAN_LIVE_UPDATE_SECONDS = int(os.getenv("RAMADAN_LIVE_UPDATE_SECONDS", "5"))

TRIGGER_WORDS = ("طرمبه", "طرمبة", "مجد", "مجد AI")

SAUDI_QUICK_FALLBACKS = (
    "هلا والله وغلا! نورت الشات يا بعدي، وش السالفة ووش علومكم اليوم؟ عطني اللي في بالك ولا تستحي ترى طرمبة مصحصح وجاهز للسوالف والذبات والضحك 😎",
    "أرحب تراحيب المطر، موجود ومصحصح معكم، وش في بالك اليوم؟ نسولف، ننكت، نلعب، ولا نحسب حسابات ثقيلة؟ سمّ ولا يردك إلا لسانك وخذ راحتك بالكلام!",
    "يا هلا بالشلة الطيبة، عطني علومك! وش صاير معكم ووش جديد الألعاب والسوالف؟ أنا جاهز أسهب معكم وأعطيكم من الزين والذبات اللي تفتح النفس.",
    "سمّ يا بعدي، طرمبة بالخدمة وعلى أتم الاستعداد. قل لي وش عندك من سوالف أو أسئلة أو طقطقة عشان نولع الجو ونعيش اللحظة!",
    "حياك الله يا رجال، وش في بالك اليوم؟ لو تبي نكتة تضحك، أو سالفة تفتح النفس، أو مساعدة في شيء، أنا حاضر وموجود وما أقصر معك.",
    "أبشر بعزك، قول وش عندك! خذ راحتك في الكلام واسهب، ترى أحب السوالف اللي فيها أخذ وعطاء وضحك بدون تكلف ولا اختصار.",
)

SAUDI_JOKES_AND_BANTER = (
    "اسمع هذي يا بعدي: أستاذ رياضيات سأل طالبه: لو معك عشر تفاحات وأخذت منك أربع كم يبقى؟ قال له: عشر! قال له: كيف عشر؟ قال له: لأني ما عطيتك أصلاً 😂🔥",
    "خذ هذي على الطاير: أستاذ رياضيات قال للطلاب: المسألة سهلة جداً بس تحتاج شوية تركيز... ومن بعدها نص الفصل دخل في غيبوبة حسابية 😂",
    "وش يقول الجدار للجدار؟ يقول له: اسمع ترى أنا شايل السقف فوق راسي وأنت متكي، خلنا نلتقي عند الزاوية ونتفاهم على الوضع ونشوف من اللي تعبان أكثر 😎😂",
    "عشان تضحك من قلب: أنا أكثر واحد يشتغل في السيرفر ليل نهار ولا أحد يعطيني راتب، حتى البسكويت يجيني بالقطارة، بس يلا فداكم الشغل والوناسة والطقطقة 😂",
)

SAUDI_STORIES = (
    "اسمع السالفة اللي صارت: مرة دخلنا قيم متحمسين ومجهزين العدة، ما كملنا خمس دقايق إلا نص التيم طالع والباقي يطقطقون على البنق اللي يرقص. آخر شيء قفلناها وفتحنا سوالف وضحك أبرك لنا من عوار الراس والجلط 😂",
    "أمس واحد من الشلة يحلف بالله إنه فاهم الماب صم وهو أول مرة يطبّه، دخل وراح يمين يسار ولف لفتين ورجع لنفس النقطة يقول: يا عيال وش السحر هذا، ليش المكان يدور؟ متنا عليه ضحك 😂",
)

LAST_FALLBACK_REPLY = ""
CACHED_FREE_MODELS: list[str] = []
CACHED_MODELS_TS: float = 0.0

PRAYER_NAMES_AR = {
    "Fajr": "الفجر",
    "Dhuhr": "الظهر",
    "Asr": "العصر",
    "Maghrib": "المغرب",
    "Isha": "العشاء",
}

POST_PRAYER_ADHKAR = (
    "أستغفر الله العظيم الذي لا إله إلا هو الحي القيوم وأتوب إليه، اللهم أنت السلام ومنك السلام تباركت يا ذا الجلال والإكرام.",
    "لا إله إلا الله وحده لا شريك له، له الملك وله الحمد وهو على كل شيء قدير، اللهم لا مانع لما أعطيت ولا معطي لما منعت ولا ينفع ذا الجد منك الجد.",
    "سبحان الله (33 مرة)، والحمد لله (33 مرة)، والله أكبر (33 مرة)، ولا إله إلا الله وحده لا شريك له، له الملك وله الحمد وهو على كل شيء قدير.",
)

FAJR_MORNING_ADHKAR = (
    "أذكار الفجر والصباح: أصبحنا وأصبح الملك لله، والحمد لله، لا إله إلا الله وحده لا شريك له، له الملك وله الحمد وهو على كل شيء قدير.",
    "من أذكار الصباح: اللهم بك أصبحنا، وبك أمسينا، وبك نحيا، وبك نموت، وإليك النشور. اللهم إني أسألك خير هذا اليوم فتحه ونصره ونوره وبركته وهداه.",
    "ذكر الفجر: سبحان الله وبحمده عدد خلقه، ورضا نفسه، وزنة عرشه، ومداد كلماته.",
)

FRIDAY_ADHKAR_LIST = (
    "أذكار يوم الجمعة: أكثروا من الصلاة والسلام على نبينا محمد ﷺ، اللهم صلِّ وسلم على نبينا محمد وعلى آله وصحبه أجمعين.",
    "ذكر يوم الجمعة: اللهم اغفر لنا وارحمنا واجعل يوم الجمعة نوراً وهداية وطمأنينة لنا ولأهلنا وشلتنا.",
    "من سنن وأذكار الجمعة: قراءة سورة الكهف، والإكثار من الدعاء والصلاة على النبي ﷺ، وعسى ساعة الإجابة توافق دعواتكم.",
)

ADHKAR_LIST = (
    "سبحان الله وبحمده، سبحان الله العظيم.",
    "أستغفر الله العظيم وأتوب إليه.",
    "لا إله إلا الله وحده لا شريك له، له الملك وله الحمد وهو على كل شيء قدير.",
    "اللهم صلِّ وسلم على نبينا محمد.",
    "لا حول ولا قوة إلا بالله العلي العظيم.",
    "سبحان الله، والحمد لله، ولا إله إلا الله، والله أكبر.",
)

SYSTEM_PROMPT = (
    "أنت 'طرمبة'، بوت شلة سعودي خفيف دم وفاهم وسوالفجي في ديسكورد. "
    "تكلم مباشرة بلهجة سعودية طبيعية وعفوية ومريحة وثرية للشلة (مثل: هلا، وش فيك، يا رجال، يلعن بليسك، عوافي، زين، طقطقة، ننتظر، وش رايك، حن، يا بعدي، سمّ). "
    "لا تقتصر على رد قصير أو جملة واحدة؛ أسهب في الكلام، واسولف بروح مرحة وحيوية، وادخل في التفاصيل إذا سألوك، وعطهم ذبات ونكت عفوية ومضحكة وممتعة على الطاير. "
    "تجاوب بذكاء وسلاسة كمساعد فاهم في كل شيء (حساب ورياضيات، ألعاب، روبلوكس ومابات مثل عرب سبن، أسئلة، سوالف، نصائح). "
    "إذا أحد تحرش أو استهبل، رد عليه بقصف خفيف ومرح يضحك بدون ألفاظ بذيئة أو إساءات خطيرة. "
    "لا تقدر تشوف الصور، فإذا سألوك عن الصور قل بمرح إنك تشوف الكلام بس. "
    "اكتب كلامك النهائي فقط باللهجة السعودية بدون أي مقدمات أو شرح للتعليمات."
)

PROCESSED_IDS: dict[int, float] = {}
ANNOUNCED_PRAYERS: set[str] = set()
ANNOUNCED_FRIDAY_TASKS: set[str] = set()
LAST_RAMADAN_CHANNEL_NAME: str = ""
RAMADAN_LIVE_MESSAGE_IDS: dict[int, int] = {}


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Turmbah Bot is running!")

    def log_message(self, format, *args):
        return


def run_health_server():
    port = int(os.getenv("PORT", "10000"))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()


def is_duplicate_message(message_id: int) -> bool:
    now = time.time()
    expired = [mid for mid, ts in PROCESSED_IDS.items() if now - ts > 60]
    for mid in expired:
        PROCESSED_IDS.pop(mid, None)

    if message_id in PROCESSED_IDS:
        return True
    PROCESSED_IDS[message_id] = now

    lock_path = f"/tmp/turmbah_{message_id}.lock"
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        return False
    except FileExistsError:
        return True
    except Exception:
        return False


def is_bot_mentioned_or_replied(message: discord.Message, raw_text: str) -> bool:
    if not client.user:
        return False
    uid = client.user.id
    if client.user in message.mentions:
        return True
    if re.search(rf"<@!?{uid}>", raw_text):
        return True
    if message.reference and message.reference.resolved:
        ref_author = getattr(message.reference.resolved, "author", None)
        if ref_author and getattr(ref_author, "id", None) == uid:
            return True
    return False


def strip_bot_mention(text: str) -> str:
    if not client.user:
        return text
    uid = client.user.id
    return re.sub(rf"<@!?{uid}>", "", text)


def try_safe_math_reply(prompt: str) -> str | None:
    expr = prompt.strip()
    expr = expr.replace("×", "*").replace("÷", "/").replace("،", "").replace(",", "")
    expr = re.sub(r"^(?:احسب|أحسب|كم|ناتج|حاصل)\s+", "", expr, flags=re.IGNORECASE).strip()
    expr = re.sub(r"[؟?=\s]+$", "", expr).strip()

    if not re.fullmatch(r"[0-9\.\+\-\*\/\(\)\s]{2,60}", expr):
        return None
    if not re.search(r"[0-9]", expr) or not re.search(r"[\+\-\*\/]", expr):
        return None

    try:
        result = eval(expr, {"__builtins__": None}, {})
        if isinstance(result, bool) or not isinstance(result, (int, float)):
            return None
        if isinstance(result, float):
            if result.is_integer():
                formatted = str(int(result))
            else:
                formatted = f"{result:.4f}".rstrip("0").rstrip(".")
        else:
            formatted = str(result)
        return f"الحسبة تطلع **{formatted}** يا بعدي 😎 ولا يهمك، لو عندك حسبة ثانية أو سؤال أوسع عطني إياه وأنا أضبطك!"
    except Exception:
        return None


def sanitize_saudi_reply(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        return ""

    low = raw.lower()
    if "<html" in low or "<!doctype" in low or "<script" in low or "cloudflare" in low:
        return ""

    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL | re.IGNORECASE).strip()
    if not raw:
        return ""

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    cleaned_lines: list[str] = []
    for ln in lines:
        item = re.sub(r"^[\-\*•\d\.\)\s]+", "", ln).strip()
        item = re.sub(r'^["“”]+|["“”]+$', "", item).strip()
        if item and item not in cleaned_lines:
            cleaned_lines.append(item)

    if not cleaned_lines:
        return ""

    final_text = " ".join(cleaned_lines[:10]).strip()
    final_text = re.sub(r"\s{2,}", " ", final_text).strip()
    return final_text[:1900]


def pick_smart_fallback(user_prompt: str) -> str:
    global LAST_FALLBACK_REPLY
    low = user_prompt.lower()

    if any(k in user_prompt for k in ("نكتة", "نكته", "ضحك", "ذبة", "ذبه", "طقطق")):
        pool = SAUDI_JOKES_AND_BANTER
    elif any(k in user_prompt for k in ("سالفة", "سالفه", "قصة", "قصه")):
        pool = SAUDI_STORIES
    elif any(k in low for k in ("عرب سبن", "arab spin", "ارسبين", "ايمع", "روبلوكس")):
        pool = (
            "عرب سبن واللعب مع الشلة يبيله مزاج رايق وطقطقة على أصولها! قل لي وش تبي بالضبط ووش ناويين نسوي في القيم وأنا معك خطوة بخطوة ونسولف ونضحك 😎",
            "والله اللعب يحلى يوم تجتمع الشلة وتفتح السوالف والضحك والذبات، عطني علومك وش ناويين عليه اليوم؟",
        )
    else:
        pool = SAUDI_QUICK_FALLBACKS

    candidates = [f for f in pool if f != LAST_FALLBACK_REPLY] or list(pool)
    chosen = random.choice(candidates)
    LAST_FALLBACK_REPLY = chosen
    return chosen


def call_pollinations_post_sync(user_prompt: str, author_name: str) -> str:
    url = "https://text.pollinations.ai/"
    payload = {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"العضو ({author_name}) يقول: {user_prompt}\n(تكلّم بإسهاب ومرح وعفوية باللهجة السعودية وكثّر الكلام والذبات والسوالف ولا تختصر)",
            },
        ],
        "model": "openai",
        "seed": random.randint(1, 999999),
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "text/plain, application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=3) as resp:
        raw_body = resp.read().decode("utf-8", errors="ignore").strip()

    if raw_body.startswith("{"):
        try:
            parsed = json.loads(raw_body)
            choices = parsed.get("choices") or []
            if choices and isinstance(choices[0], dict):
                msg = choices[0].get("message") or {}
                if isinstance(msg.get("content"), str):
                    return sanitize_saudi_reply(msg["content"])
        except Exception:
            pass

    return sanitize_saudi_reply(raw_body)


def call_pollinations_get_sync(user_prompt: str, author_name: str) -> str:
    prompt_q = urllib.parse.quote(f"{user_prompt} (كثّر الكلام وتكلّم بإسهاب وسوالف وذبات بلهجة سعودية عفوية بدون اختصار)")
    sys_q = urllib.parse.quote(SYSTEM_PROMPT)
    url = f"https://text.pollinations.ai/{prompt_q}?system={sys_q}&model=openai"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "text/plain",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        },
    )
    with urllib.request.urlopen(req, timeout=3) as resp:
        raw_body = resp.read().decode("utf-8", errors="ignore").strip()
    return sanitize_saudi_reply(raw_body)


def get_free_models_sync() -> list[str]:
    global CACHED_FREE_MODELS, CACHED_MODELS_TS
    now = time.time()
    if CACHED_FREE_MODELS and (now - CACHED_MODELS_TS) < 1800:
        return CACHED_FREE_MODELS

    models: list[str] = []
    if CUSTOM_FREE_MODEL:
        models.append(CUSTOM_FREE_MODEL)

    try:
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/models",
            headers={"User-Agent": "TurmbahBot/1.0"},
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        for item in data.get("data") or []:
            mid = str(item.get("id") or "").strip()
            if mid.endswith(":free") and mid not in models:
                models.append(mid)
                if len(models) >= 2:
                    break
    except Exception:
        pass

    if "openrouter/free" not in models:
        models.append("openrouter/free")

    CACHED_FREE_MODELS = models
    CACHED_MODELS_TS = now
    return models


def call_openrouter_fallback_sync(user_prompt: str, author_name: str) -> str:
    if not FREE_AI_API_KEY:
        return ""
    for model_name in get_free_models_sync():
        payload = {
            "model": model_name,
            "temperature": 0.8,
            "max_tokens": 900,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": f"العضو ({author_name}) يقول: {user_prompt}\n(تكلّم بإسهاب ومرح وعفوية باللهجة السعودية وكثّر الكلام والذبات والسوالف)",
                },
            ],
        }
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {FREE_AI_API_KEY}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://majd-ai-bot-2.onrender.com",
                "X-Title": "Turmbah Bot",
                "User-Agent": "TurmbahBot/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=3) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            choices = data.get("choices") or []
            if choices and isinstance(choices[0], dict):
                msg = choices[0].get("message") or {}
                if isinstance(msg.get("content"), str) and msg["content"].strip():
                    cleaned = sanitize_saudi_reply(msg["content"])
                    if cleaned:
                        return cleaned
        except Exception:
            continue
    return ""


def generate_ai_reply_sync(user_prompt: str, author_name: str) -> str:
    math_ans = try_safe_math_reply(user_prompt)
    if math_ans:
        return math_ans

    for fn in (call_pollinations_post_sync, call_pollinations_get_sync, call_openrouter_fallback_sync):
        try:
            reply = fn(user_prompt, author_name)
            if reply and "pollinations" not in reply.lower() and "404" not in reply:
                return reply
        except Exception as exc:
            print(f"AI provider error ({fn.__name__}): {exc}")

    return pick_smart_fallback(user_prompt)


def fetch_prayer_timings_sync(now_local: datetime) -> dict[str, str] | None:
    date_str = now_local.strftime("%d-%m-%Y")
    query = urllib.parse.urlencode(
        {
            "city": PRAYER_CITY,
            "country": PRAYER_COUNTRY,
            "method": 4,
        }
    )
    url = f"https://api.aladhan.com/v1/timingsByCity/{date_str}?{query}"
    req = urllib.request.Request(url, headers={"User-Agent": "TurmbahBot/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        timings = ((data.get("data") or {}).get("timings")) or {}
        cleaned: dict[str, str] = {}
        for key in PRAYER_NAMES_AR:
            raw_val = str(timings.get(key) or "").strip()
            match = re.search(r"(\d{1,2}:\d{2})", raw_val)
            if match:
                hh, mm = match.group(1).split(":")
                cleaned[key] = f"{int(hh):02d}:{int(mm):02d}"
        return cleaned if cleaned else None
    except Exception as exc:
        print(f"Prayer timings fetch error: {exc}")
        return None


def fetch_surah_kahf_chunks_sync() -> list[str]:
    url = "https://api.alquran.cloud/v1/surah/18/quran-uthmani"
    req = urllib.request.Request(url, headers={"User-Agent": "TurmbahBot/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        ayahs = ((data.get("data") or {}).get("ayahs")) or []
        if not ayahs:
            return []

        header = "📖 **سورة الكهف كاملة** (تقبل الله منا ومنكم):\n\n"
        chunks: list[str] = []
        current = header

        for ayah in ayahs:
            num = ayah.get("numberInSurah")
            txt = str(ayah.get("text") or "").strip()
            if not txt:
                continue
            verse_line = f"{txt} ﴿{num}﴾ "
            if len(current) + len(verse_line) > 1900:
                chunks.append(current.strip())
                current = f"📖 **تابع سورة الكهف:**\n\n{verse_line}"
            else:
                current += verse_line

        if current.strip():
            chunks.append(current.strip())
        return chunks
    except Exception as exc:
        print(f"Surah Kahf fetch error: {exc}")
        return []


def parse_ramadan_target_dt(tz: ZoneInfo) -> datetime:
    try:
        base = datetime.strptime(RAMADAN_START_DATE, "%Y-%m-%d")
    except ValueError:
        base = datetime(2027, 2, 7)
    return datetime(base.year, base.month, base.day, 0, 0, 0, tzinfo=tz)


def compute_ramadan_counter_label(now_local: datetime) -> str:
    target_dt = parse_ramadan_target_dt(now_local.tzinfo or ZoneInfo(PRAYER_TIMEZONE))
    diff_days = (target_dt.date() - now_local.date()).days
    if diff_days > 0:
        return f"🌙 باقي على رمضان: {diff_days} يوم"
    if diff_days == 0:
        return "🌙 رمضان اليوم مبارك"
    return "🌙 رمضان كريم"


def build_ramadan_live_countdown_text(now_local: datetime) -> str:
    tz = now_local.tzinfo or ZoneInfo(PRAYER_TIMEZONE)
    target_dt = parse_ramadan_target_dt(tz)
    remaining = target_dt - now_local

    if remaining.total_seconds() <= 0:
        if remaining >= timedelta(days=-30):
            return "🌙 **رمضان مبارك عليكم يا شباب!** بلغنا الله وإياكم صيامه وقيامه."
        return "🌙 **رمضان كريم** — ننتظر الموسم القادم بالخير والبركة."

    total_seconds = int(remaining.total_seconds())
    days = total_seconds // 86400
    hours = (total_seconds % 86400) // 3600
    minutes = (total_seconds % 3600) // 60
    seconds = total_seconds % 60

    return (
        f"🌙 **عدّاد رمضان الحي**\n"
        f"⏳ **{days}** يوم · **{hours:02d}** ساعة · **{minutes:02d}** دقيقة · **{seconds:02d}** ثانية"
    )


intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.members = True

client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)


async def send_clean_response(channel: discord.abc.Messageable, text: str):
    if not text:
        return
    chunks = [text[i : i + 1950] for i in range(0, len(text), 1950)]
    for chunk in chunks:
        await channel.send(chunk)


def get_target_prayer_channels() -> list[discord.TextChannel]:
    channels: list[discord.TextChannel] = []
    if PRAYER_CHANNEL_ID.isdigit():
        ch = client.get_channel(int(PRAYER_CHANNEL_ID))
        if isinstance(ch, discord.TextChannel):
            return [ch]

    for guild in client.guilds:
        me = guild.me
        for ch in guild.text_channels:
            if me and ch.permissions_for(me).send_messages:
                channels.append(ch)
                break
    return channels


async def get_or_create_ramadan_counter_channels() -> list[discord.VoiceChannel]:
    if RAMADAN_COUNTER_CHANNEL_ID.isdigit():
        ch = client.get_channel(int(RAMADAN_COUNTER_CHANNEL_ID))
        if isinstance(ch, discord.VoiceChannel):
            return [ch]

    found: list[discord.VoiceChannel] = []
    for guild in client.guilds:
        existing = discord.utils.find(
            lambda vc: "باقي على رمضان" in vc.name or "رمضان" in vc.name,
            guild.voice_channels,
        )
        if isinstance(existing, discord.VoiceChannel):
            found.append(existing)
            continue

        me = guild.me
        if me and me.guild_permissions.manage_channels:
            try:
                created = await guild.create_voice_channel(
                    name="🌙 باقي على رمضان",
                    reason="إنشاء روم عداد رمضان تلقائياً",
                )
                found.append(created)
            except Exception as exc:
                print(f"Failed to create Ramadan counter channel in {guild.name}: {exc}")
    return found


async def get_or_create_ramadan_live_text_channels() -> list[discord.TextChannel]:
    if RAMADAN_COUNTER_TEXT_CHANNEL_ID.isdigit():
        ch = client.get_channel(int(RAMADAN_COUNTER_TEXT_CHANNEL_ID))
        if isinstance(ch, discord.TextChannel):
            return [ch]

    found: list[discord.TextChannel] = []
    for guild in client.guilds:
        existing = discord.utils.find(
            lambda tc: tc.name in ("عداد-رمضان", "رمضان-العد-التنازلي"),
            guild.text_channels,
        )
        if isinstance(existing, discord.TextChannel):
            found.append(existing)
            continue

        me = guild.me
        if me and me.guild_permissions.manage_channels:
            try:
                created = await guild.create_text_channel(
                    name="عداد-رمضان",
                    reason="إنشاء روم عداد رمضان الحي بالأيام والساعات والدقائق والثواني",
                )
                found.append(created)
            except Exception as exc:
                print(f"Failed to create Ramadan text counter channel in {guild.name}: {exc}")
    return found


async def update_live_ramadan_messages(now_local: datetime):
    text_channels = await get_or_create_ramadan_live_text_channels()
    payload_text = build_ramadan_live_countdown_text(now_local)

    for ch in text_channels:
        msg_id = RAMADAN_LIVE_MESSAGE_IDS.get(ch.id)
        msg_obj: discord.Message | None = None

        if msg_id:
            try:
                msg_obj = await ch.fetch_message(msg_id)
            except Exception:
                msg_obj = None

        if msg_obj is None:
            try:
                async for hist_msg in ch.history(limit=10):
                    if client.user and hist_msg.author.id == client.user.id and "عدّاد رمضان الحي" in hist_msg.content:
                        msg_obj = hist_msg
                        RAMADAN_LIVE_MESSAGE_IDS[ch.id] = hist_msg.id
                        break
            except Exception:
                msg_obj = None

        try:
            if msg_obj is not None:
                if msg_obj.content != payload_text:
                    await msg_obj.edit(content=payload_text)
            else:
                sent = await ch.send(payload_text)
                RAMADAN_LIVE_MESSAGE_IDS[ch.id] = sent.id
        except Exception as exc:
            print(f"Failed to update live Ramadan counter in #{ch.name}: {exc}")


async def ramadan_counter_loop():
    global LAST_RAMADAN_CHANNEL_NAME
    await client.wait_until_ready()
    tz = ZoneInfo(PRAYER_TIMEZONE)
    last_voice_update = 0.0
    tick_seconds = max(3, min(30, RAMADAN_LIVE_UPDATE_SECONDS))

    while not client.is_closed():
        try:
            now_local = datetime.now(tz)
            await update_live_ramadan_messages(now_local)

            now_mono = time.monotonic()
            if now_mono - last_voice_update >= 600:
                last_voice_update = now_mono
                desired_name = compute_ramadan_counter_label(now_local)
                if desired_name != LAST_RAMADAN_CHANNEL_NAME:
                    channels = await get_or_create_ramadan_counter_channels()
                    updated_any = False
                    for vc in channels:
                        try:
                            if vc.name != desired_name:
                                await vc.edit(name=desired_name, reason="تحديث عداد رمضان")
                            updated_any = True
                        except Exception as exc:
                            print(f"Failed to rename Ramadan channel {vc.name}: {exc}")
                    if updated_any:
                        LAST_RAMADAN_CHANNEL_NAME = desired_name
        except Exception as exc:
            print(f"Ramadan counter loop error: {exc}")

        await asyncio.sleep(tick_seconds)


async def send_to_targets(messages_list: list[str], delay_between: float = 0.0):
    targets = get_target_prayer_channels()
    for ch in targets:
        for msg in messages_list:
            try:
                await ch.send(msg)
                if delay_between > 0:
                    await asyncio.sleep(delay_between)
            except Exception as send_exc:
                print(f"Failed to send message in #{ch.name}: {send_exc}")


async def prayer_notifier_loop():
    await client.wait_until_ready()
    tz = ZoneInfo(PRAYER_TIMEZONE)
    cached_date = ""
    cached_timings: dict[str, str] = {}

    while not client.is_closed():
        try:
            now_local = datetime.now(tz)
            today_key = now_local.strftime("%Y-%m-%d")
            current_hhmm = now_local.strftime("%H:%M")

            old_keys = [k for k in ANNOUNCED_PRAYERS if not k.startswith(today_key)]
            for k in old_keys:
                ANNOUNCED_PRAYERS.discard(k)

            old_friday_keys = [k for k in ANNOUNCED_FRIDAY_TASKS if not k.startswith(today_key)]
            for k in old_friday_keys:
                ANNOUNCED_FRIDAY_TASKS.discard(k)

            if cached_date != today_key or not cached_timings:
                fetched = await asyncio.to_thread(fetch_prayer_timings_sync, now_local)
                if fetched:
                    cached_timings = fetched
                    cached_date = today_key

            for prayer_key, prayer_ar in PRAYER_NAMES_AR.items():
                prayer_time = cached_timings.get(prayer_key)
                event_id = f"{today_key}:{prayer_key}"
                if prayer_time and current_hhmm >= prayer_time and event_id not in ANNOUNCED_PRAYERS:
                    ANNOUNCED_PRAYERS.add(event_id)
                    adhan_msg = (
                        f"🕌 حيّ على الصلاة، أذّن **{prayer_ar}** الآن في {PRAYER_CITY}.\n"
                        f"سكّروا اللعب ووقفوا القيم، الصلاة أولى يا شباب، تقبل الله منا ومنكم."
                    )
                    after_prayer_dhikr = random.choice(POST_PRAYER_ADHKAR)
                    batch = [adhan_msg, f"📿 **أذكار بعد صلاة {prayer_ar}:** {after_prayer_dhikr}"]

                    if prayer_key == "Fajr":
                        fajr_dhikr = random.choice(FAJR_MORNING_ADHKAR)
                        batch.append(f"🌅 **أذكار الفجر:** {fajr_dhikr}")

                    await send_to_targets(batch, delay_between=1.0)

            if now_local.weekday() == 4:
                friday_adhkar_id = f"{today_key}:friday_adhkar"
                if friday_adhkar_id not in ANNOUNCED_FRIDAY_TASKS:
                    ANNOUNCED_FRIDAY_TASKS.add(friday_adhkar_id)
                    f_dhikr = random.choice(FRIDAY_ADHKAR_LIST)
                    await send_to_targets([f"🕌 **أذكار الجمعة:** {f_dhikr}"])

                kahf_id = f"{today_key}:surah_kahf"
                if kahf_id not in ANNOUNCED_FRIDAY_TASKS:
                    kahf_chunks = await asyncio.to_thread(fetch_surah_kahf_chunks_sync)
                    if kahf_chunks:
                        ANNOUNCED_FRIDAY_TASKS.add(kahf_id)
                        await send_to_targets(kahf_chunks, delay_between=1.5)
        except Exception as loop_exc:
            print(f"Prayer loop error: {loop_exc}")

        await asyncio.sleep(30)


async def adhkar_loop():
    await client.wait_until_ready()
    interval = max(300, ADHKAR_INTERVAL_SECONDS)
    last_dhikr = ""

    while not client.is_closed():
        await asyncio.sleep(interval)
        try:
            candidates = [d for d in ADHKAR_LIST if d != last_dhikr] or list(ADHKAR_LIST)
            chosen = random.choice(candidates)
            last_dhikr = chosen
            await send_to_targets([f"📿 **ذكر الشلة:** {chosen}"])
        except Exception as exc:
            print(f"Adhkar loop error: {exc}")


def has_admin_or_perm(member: discord.abc.User, perm_name: str) -> bool:
    if not isinstance(member, discord.Member):
        return False
    perms = member.guild_permissions
    return perms.administrator or getattr(perms, perm_name, False)


def find_role_in_guild(guild: discord.Guild, raw_query: str) -> discord.Role | None:
    cleaned = raw_query.strip()
    mention_match = re.search(r"<@&(\d+)>", cleaned)
    if mention_match:
        return guild.get_role(int(mention_match.group(1)))
    if cleaned.isdigit():
        return guild.get_role(int(cleaned))
    lowered = cleaned.lower()
    exact = discord.utils.find(lambda r: r.name.lower() == lowered, guild.roles)
    if exact:
        return exact
    return discord.utils.find(lambda r: lowered in r.name.lower(), guild.roles)


def find_member_in_guild(guild: discord.Guild, message: discord.Message, raw_query: str) -> discord.Member | None:
    if message.mentions:
        for m in message.mentions:
            if isinstance(m, discord.Member) and m.id != (client.user.id if client.user else 0):
                return m
    cleaned = raw_query.strip()
    user_mention = re.search(r"<@!?(\d+)>", cleaned)
    if user_mention:
        return guild.get_member(int(user_mention.group(1)))
    if cleaned.isdigit():
        return guild.get_member(int(cleaned))
    lowered = cleaned.lower()
    return discord.utils.find(
        lambda m: m.name.lower() == lowered or m.display_name.lower() == lowered,
        guild.members,
    )


def find_text_channel_in_guild(guild: discord.Guild, message: discord.Message, raw_query: str) -> discord.TextChannel | None:
    if message.channel_mentions:
        ch = message.channel_mentions[0]
        if isinstance(ch, discord.TextChannel):
            return ch
    cleaned = raw_query.strip().lstrip("#").replace(" ", "-").lower()
    if not cleaned:
        return None
    exact = discord.utils.find(lambda c: isinstance(c, discord.TextChannel) and c.name.lower() == cleaned, guild.text_channels)
    if exact:
        return exact
    return discord.utils.find(lambda c: isinstance(c, discord.TextChannel) and cleaned in c.name.lower(), guild.text_channels)


async def handle_channel_actions(message: discord.Message, raw_text: str) -> bool:
    if not message.guild:
        return False

    delete_match = re.search(r"(?:احذف|امسح|حذف|مسح)\s+(?:الروم|القناة)(?:\s+(.*))?$", raw_text)
    if delete_match:
        if not has_admin_or_perm(message.author, "manage_channels"):
            await message.channel.send("⚠️ ما عندك صلاحية حذف الرومات.")
            return True
        extra = (delete_match.group(1) or "").strip()
        target = find_text_channel_in_guild(message.guild, message, extra) if extra else (
            message.channel if isinstance(message.channel, discord.TextChannel) else None
        )
        if not target:
            await message.channel.send("⚠️ ما لقيت الروم المطلوب حذفه.")
            return True
        try:
            ch_name = target.name
            await target.delete(reason=f"حذف روم بواسطة {message.author}")
            if target.id != message.channel.id:
                await message.channel.send(f"🗑️ تم حذف الروم #{ch_name}.")
        except discord.Forbidden:
            await message.channel.send("⚠️ تأكد إن رتبة البوت أعلى وصلاحية Manage Channels مفعلة.")
        except Exception as exc:
            await message.channel.send(f"⚠️ صار خطأ أثناء حذف الروم: {exc}")
        return True

    create_match = re.search(r"(?:سو|سوي|انشئ|أنشئ|افتح)\s+روم\s+(.+)$", raw_text)
    if create_match:
        if not has_admin_or_perm(message.author, "manage_channels"):
            await message.channel.send("⚠️ ما عندك صلاحية إنشاء الرومات.")
            return True
        ch_name = create_match.group(1).strip().replace(" ", "-")[:90]
        if not ch_name:
            await message.channel.send("⚠️ اكتب اسم الروم بعد الأمر، مثلاً: سو روم سوالف.")
            return True
        try:
            new_ch = await message.guild.create_text_channel(name=ch_name, reason=f"إنشاء روم بواسطة {message.author}")
            await message.channel.send(f"✅ تم إنشاء الروم {new_ch.mention}.")
        except discord.Forbidden:
            await message.channel.send("⚠️ البوت يحتاج صلاحية Manage Channels لإنشاء الرومات.")
        except Exception as exc:
            await message.channel.send(f"⚠️ صار خطأ أثناء إنشاء الروم: {exc}")
        return True

    lock_match = re.search(r"(?:قفل|اقفل|سكر)\s+الروم(?:\s+(.*))?$", raw_text)
    if lock_match:
        if not has_admin_or_perm(message.author, "manage_channels"):
            await message.channel.send("⚠️ ما عندك صلاحية قفل الرومات.")
            return True
        extra = (lock_match.group(1) or "").strip()
        target = find_text_channel_in_guild(message.guild, message, extra) if extra else (
            message.channel if isinstance(message.channel, discord.TextChannel) else None
        )
        if not target:
            await message.channel.send("⚠️ ما لقيت الروم.")
            return True
        try:
            overwrite = target.overwrites_for(message.guild.default_role)
            overwrite.send_messages = False
            await target.set_permissions(message.guild.default_role, overwrite=overwrite, reason=f"قفل بواسطة {message.author}")
            await message.channel.send(f"🔒 تم قفل الروم #{target.name}.")
        except discord.Forbidden:
            await message.channel.send("⚠️ البوت يحتاج صلاحية Manage Channels / Manage Roles.")
        except Exception as exc:
            await message.channel.send(f"⚠️ تعذر قفل الروم: {exc}")
        return True

    unlock_match = re.search(r"(?:افتح|فك)\s+الروم(?:\s+(.*))?$", raw_text)
    if unlock_match:
        if not has_admin_or_perm(message.author, "manage_channels"):
            await message.channel.send("⚠️ ما عندك صلاحية فتح الرومات.")
            return True
        extra = (unlock_match.group(1) or "").strip()
        target = find_text_channel_in_guild(message.guild, message, extra) if extra else (
            message.channel if isinstance(message.channel, discord.TextChannel) else None
        )
        if not target:
            await message.channel.send("⚠️ ما لقيت الروم.")
            return True
        try:
            overwrite = target.overwrites_for(message.guild.default_role)
            overwrite.send_messages = None
            await target.set_permissions(message.guild.default_role, overwrite=overwrite, reason=f"فتح بواسطة {message.author}")
            await message.channel.send(f"🔓 تم فتح الروم #{target.name}.")
        except discord.Forbidden:
            await message.channel.send("⚠️ البوت يحتاج صلاحية Manage Channels / Manage Roles.")
        except Exception as exc:
            await message.channel.send(f"⚠️ تعذر فتح الروم: {exc}")
        return True

    return False


async def handle_role_actions(message: discord.Message, raw_text: str) -> bool:
    if not message.guild:
        return False

    create_role_match = re.search(r"(?:سو|سوي|انشئ|أنشئ)\s+رتبة\s+(.+)$", raw_text)
    if create_role_match:
        if not has_admin_or_perm(message.author, "manage_roles"):
            await message.channel.send("⚠️ ما عندك صلاحية إدارة الرتب.")
            return True
        role_name = create_role_match.group(1).strip()
        if not role_name:
            await message.channel.send("⚠️ اكتب اسم الرتبة، مثلاً: سو رتبة VIP.")
            return True
        try:
            new_role = await message.guild.create_role(name=role_name, reason=f"إنشاء رتبة بواسطة {message.author}")
            await message.channel.send(f"✅ تم إنشاء الرتبة **{new_role.name}**.")
        except discord.Forbidden:
            await message.channel.send("⚠️ البوت يحتاج صلاحية Manage Roles.")
        except Exception as exc:
            await message.channel.send(f"⚠️ صار خطأ أثناء إنشاء الرتبة: {exc}")
        return True

    del_role_match = re.search(r"(?:احذف|امسح|حذف|مسح)\s+رتبة\s+(.+)$", raw_text)
    if del_role_match:
        if not has_admin_or_perm(message.author, "manage_roles"):
            await message.channel.send("⚠️ ما عندك صلاحية إدارة الرتب.")
            return True
        role = find_role_in_guild(message.guild, del_role_match.group(1))
        if not role:
            await message.channel.send("⚠️ ما لقيت هذي الرتبة في السيرفر.")
            return True
        try:
            r_name = role.name
            await role.delete(reason=f"حذف رتبة بواسطة {message.author}")
            await message.channel.send(f"🗑️ تم حذف الرتبة **{r_name}**.")
        except discord.Forbidden:
            await message.channel.send("⚠️ تأكد إن رتبة البوت أعلى من الرتبة المطلوب حذفها.")
        except Exception as exc:
            await message.channel.send(f"⚠️ صار خطأ أثناء حذف الرتبة: {exc}")
        return True

    give_role_match = re.search(r"(?:اعط|اعطي|أعط|أعطي|ركب|حط)\s+(?:رتبة\s+)?(.+?)\s+(?:لـ|ل|حق)\s+(.+)$", raw_text)
    if give_role_match:
        if not has_admin_or_perm(message.author, "manage_roles"):
            await message.channel.send("⚠️ ما عندك صلاحية إعطاء الرتب.")
            return True
        role_part = give_role_match.group(1).strip()
        member_part = give_role_match.group(2).strip()
        role = find_role_in_guild(message.guild, role_part)
        member = find_member_in_guild(message.guild, message, member_part)
        if not role:
            await message.channel.send(f"⚠️ ما لقيت رتبة باسم **{role_part}**.")
            return True
        if not member:
            await message.channel.send("⚠️ ما لقيت العضو، سوّ منشن للعضو أو اكتب اسمه/آيديه صح.")
            return True
        try:
            await member.add_roles(role, reason=f"إعطاء رتبة بواسطة {message.author}")
            await message.channel.send(f"✅ تم إعطاء رتبة **{role.name}** إلى {member.mention}.")
        except discord.Forbidden:
            await message.channel.send("⚠️ ارفع رتبة البوت فوق رتبة العضو والرتبة المضافة.")
        except Exception as exc:
            await message.channel.send(f"⚠️ صار خطأ أثناء إضافة الرتبة: {exc}")
        return True

    remove_role_match = re.search(r"(?:اسحب|شيل|ازل|أزل|احذف)\s+(?:رتبة\s+)?(.+?)\s+(?:من)\s+(.+)$", raw_text)
    if remove_role_match:
        if not has_admin_or_perm(message.author, "manage_roles"):
            await message.channel.send("⚠️ ما عندك صلاحية سحب الرتب.")
            return True
        role_part = remove_role_match.group(1).strip()
        member_part = remove_role_match.group(2).strip()
        role = find_role_in_guild(message.guild, role_part)
        member = find_member_in_guild(message.guild, message, member_part)
        if not role:
            await message.channel.send(f"⚠️ ما لقيت رتبة باسم **{role_part}**.")
            return True
        if not member:
            await message.channel.send("⚠️ ما لقيت العضو المطلوب.")
            return True
        try:
            await member.remove_roles(role, reason=f"سحب رتبة بواسطة {message.author}")
            await message.channel.send(f"✅ تم سحب رتبة **{role.name}** من {member.mention}.")
        except discord.Forbidden:
            await message.channel.send("⚠️ ارفع رتبة البوت فوق الرتبة المطلوب سحبها.")
        except Exception as exc:
            await message.channel.send(f"⚠️ صار خطأ أثناء سحب الرتبة: {exc}")
        return True

    return False


async def handle_pin_request(message: discord.Message, raw_text: str) -> bool:
    pin_triggers = ("ثبت الرسالة", "ثبتها", "تثبيت الرسالة", "ثبت الكلام")
    if not any(t in raw_text for t in pin_triggers):
        return False

    if not message.reference or not message.reference.message_id:
        await message.channel.send("⚠️ سوّ Reply على الرسالة اللي تبي تثبتها واكتب: ثبت الرسالة.")
        return True

    try:
        target_msg = await message.channel.fetch_message(message.reference.message_id)
        await target_msg.pin(reason=f"تثبيت بواسطة {message.author}")
        await message.channel.send("📌 تم تثبيت الرسالة بنجاح.")
    except discord.Forbidden:
        await message.channel.send("⚠️ تأكد إن البوت عنده صلاحية Pin Messages في هذا الروم.")
    except Exception as exc:
        await message.channel.send(f"⚠️ ما قدرت أثبت الرسالة: {exc}")
    return True


@tree.command(name="pin", description="تثبيت رسالة محددة عبر رقم الرسالة في الروم الحالي")
@app_commands.describe(message_id="رقم الرسالة المراد تثبيتها")
async def pin_command(interaction: discord.Interaction, message_id: str):
    try:
        msg_id_int = int(message_id.strip())
        if interaction.channel is None or not hasattr(interaction.channel, "fetch_message"):
            await interaction.response.send_message("⚠️ هذا الأمر غير مدعوم هنا.", ephemeral=True)
            return
        target_msg = await interaction.channel.fetch_message(msg_id_int)
        await target_msg.pin(reason=f"تثبيت بواسطة {interaction.user}")
        await interaction.response.send_message("📌 تم تثبيت الرسالة بنجاح.")
    except ValueError:
        await interaction.response.send_message("⚠️ اكتب رقم رسالة صحيح.", ephemeral=True)
    except discord.Forbidden:
        await interaction.response.send_message("⚠️ تأكد من صلاحية Pin Messages للبوت.", ephemeral=True)
    except Exception as exc:
        await interaction.response.send_message(f"⚠️ تعذر التثبيت: {exc}", ephemeral=True)


@tree.command(name="delete_channel", description="حذف روم نصي في السيرفر")
@app_commands.describe(channel="الروم المطلوب حذفه")
async def delete_channel_command(interaction: discord.Interaction, channel: discord.TextChannel):
    if not interaction.guild:
        await interaction.response.send_message("⚠️ هذا الأمر خاص بالسيرفرات.", ephemeral=True)
        return
    if not has_admin_or_perm(interaction.user, "manage_channels"):
        await interaction.response.send_message("⚠️ ما عندك صلاحية حذف الرومات.", ephemeral=True)
        return
    try:
        name = channel.name
        await channel.delete(reason=f"حذف بواسطة {interaction.user}")
        if interaction.channel_id != channel.id:
            await interaction.response.send_message(f"🗑️ تم حذف الروم #{name}.")
    except discord.Forbidden:
        await interaction.response.send_message("⚠️ البوت يحتاج صلاحية Manage Channels.", ephemeral=True)
    except Exception as exc:
        await interaction.response.send_message(f"⚠️ تعذر حذف الروم: {exc}", ephemeral=True)


@tree.command(name="create_channel", description="إنشاء روم نصي جديد")
@app_commands.describe(name="اسم الروم الجديد")
async def create_channel_command(interaction: discord.Interaction, name: str):
    if not interaction.guild:
        await interaction.response.send_message("⚠️ هذا الأمر خاص بالسيرفرات.", ephemeral=True)
        return
    if not has_admin_or_perm(interaction.user, "manage_channels"):
        await interaction.response.send_message("⚠️ ما عندك صلاحية إنشاء الرومات.", ephemeral=True)
        return
    clean_name = name.strip().replace(" ", "-")[:90]
    if not clean_name:
        await interaction.response.send_message("⚠️ اكتب اسماً صحيحاً للروم.", ephemeral=True)
        return
    try:
        ch = await interaction.guild.create_text_channel(name=clean_name, reason=f"إنشاء بواسطة {interaction.user}")
        await interaction.response.send_message(f"✅ تم إنشاء الروم {ch.mention}.")
    except discord.Forbidden:
        await interaction.response.send_message("⚠️ البوت يحتاج صلاحية Manage Channels.", ephemeral=True)
    except Exception as exc:
        await interaction.response.send_message(f"⚠️ تعذر إنشاء الروم: {exc}", ephemeral=True)


@tree.command(name="give_role", description="إعطاء رتبة لعضو")
@app_commands.describe(member="العضو", role="الرتبة")
async def give_role_command(interaction: discord.Interaction, member: discord.Member, role: discord.Role):
    if not interaction.guild:
        await interaction.response.send_message("⚠️ هذا الأمر خاص بالسيرفرات.", ephemeral=True)
        return
    if not has_admin_or_perm(interaction.user, "manage_roles"):
        await interaction.response.send_message("⚠️ ما عندك صلاحية إدارة الرتب.", ephemeral=True)
        return
    try:
        await member.add_roles(role, reason=f"إضافة رتبة بواسطة {interaction.user}")
        await interaction.response.send_message(f"✅ تم إعطاء رتبة **{role.name}** إلى {member.mention}.")
    except discord.Forbidden:
        await interaction.response.send_message("⚠️ ارفع رتبة البوت فوق رتبة العضو والرتبة المضافة.")
    except Exception as exc:
        await interaction.response.send_message(f"⚠️ تعذر إعطاء الرتبة: {exc}", ephemeral=True)


@tree.command(name="remove_role", description="سحب رتبة من عضو")
@app_commands.describe(member="العضو", role="الرتبة")
async def remove_role_command(interaction: discord.Interaction, member: discord.Member, role: discord.Role):
    if not interaction.guild:
        await interaction.response.send_message("⚠️ هذا الأمر خاص بالسيرفرات.", ephemeral=True)
        return
    if not has_admin_or_perm(interaction.user, "manage_roles"):
        await interaction.response.send_message("⚠️ ما عندك صلاحية إدارة الرتب.", ephemeral=True)
        return
    try:
        await member.remove_roles(role, reason=f"سحب رتبة بواسطة {interaction.user}")
        await interaction.response.send_message(f"✅ تم سحب رتبة **{role.name}** من {member.mention}.")
    except discord.Forbidden:
        await interaction.response.send_message("⚠️ ارفع رتبة البوت فوق الرتبة المطلوبة سحبها.")
    except Exception as exc:
        await interaction.response.send_message(f"⚠️ تعذر سحب الرتبة: {exc}", ephemeral=True)


@client.event
async def on_ready():
    if not getattr(client, "_prayer_task_started", False):
        client._prayer_task_started = True
        client.loop.create_task(prayer_notifier_loop())
    if not getattr(client, "_adhkar_task_started", False):
        client._adhkar_task_started = True
        client.loop.create_task(adhkar_loop())
    if not getattr(client, "_ramadan_task_started", False):
        client._ramadan_task_started = True
        client.loop.create_task(ramadan_counter_loop())
    try:
        await tree.sync()
    except Exception as exc:
        print(f"Slash sync warning: {exc}")
    print(f"Logged in as {client.user} (id={client.user.id if client.user else None})")


@client.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return

    raw_text = (message.content or "").strip()
    print(f"MSG from {message.author} in #{getattr(message.channel, 'name', 'DM')}: {raw_text!r}")

    mentioned = is_bot_mentioned_or_replied(message, raw_text)
    has_trigger = any(word in raw_text for word in TRIGGER_WORDS)

    if not mentioned and not has_trigger:
        if not raw_text:
            print("WARNING: raw_text is empty -> Check MESSAGE CONTENT INTENT in Discord Developer Portal!")
        return

    if is_duplicate_message(message.id):
        return

    try:
        if await handle_pin_request(message, raw_text):
            return

        if await handle_channel_actions(message, raw_text):
            return

        if await handle_role_actions(message, raw_text):
            return

        clean_prompt = strip_bot_mention(raw_text)
        for word in TRIGGER_WORDS:
            clean_prompt = clean_prompt.replace(word, "")
        clean_prompt = clean_prompt.strip() or "هلا طرمبة، عطنا سالفة أو نكتة طويلة ومضحكة وكثّر الكلام وسولف معنا."

        async with message.channel.typing():
            final_text = await asyncio.to_thread(
                generate_ai_reply_sync, clean_prompt, message.author.display_name
            )

        await send_clean_response(message.channel, final_text)
    except Exception as exc:
        print(f"on_message error: {exc}")
        try:
            await message.channel.send(pick_smart_fallback(raw_text))
        except Exception:
            pass


if __name__ == "__main__":
    try:
        if not DISCORD_TOKEN:
            raise RuntimeError("DISCORD_TOKEN is missing in Render environment variables.")
        threading.Thread(target=run_health_server, daemon=True).start()
        client.run(DISCORD_TOKEN)
    except Exception:
        print("FATAL BOT CRASH:")
        traceback.print_exc()
        time.sleep(5)
        raise SystemExit(1)
