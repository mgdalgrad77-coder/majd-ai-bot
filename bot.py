import os
import json
import time
import fcntl
import random
import asyncio
import threading
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import List, Dict, Any
from http.server import BaseHTTPRequestHandler, HTTPServer

import discord
from discord.ext import commands
from discord import app_commands
from google import genai
from google.genai import types

# ==========================================
# 1. إعدادات المفاتيح والبيئة (Environment Variables)
# ==========================================
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GEMINI_API_KEY = (os.getenv("GEMINI_API_KEY") or "").strip()

LEADER_USER_ID_RAW = os.getenv("LEADER_USER_ID", "").strip()
LEADER_USER_ID: int | None = int(LEADER_USER_ID_RAW) if LEADER_USER_ID_RAW.isdigit() else None

ai_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

PRIMARY_AI_MODELS = [
    "gemini-3.8-flash",
]

_PROCESSED_MESSAGE_IDS: set[int] = set()
_IN_FLIGHT_MESSAGE_IDS: set[int] = set()
_RECENT_USER_PROMPTS: Dict[tuple[int, int, str], float] = {}
_MESSAGE_GUARD_LOCK = asyncio.Lock()

HAIL_TZ = ZoneInfo("Asia/Riyadh")
PRAYER_ANNOUNCE_CHANNEL = "🕌・الأذان"
DHIKR_ANNOUNCE_CHANNEL = "📿・الأذكار"

PRAYER_MESSAGES: Dict[str, tuple[str, str]] = {
    "Fajr": (
        "الفجر",
        "🌅 **أذّن الفجر في حائل ({time})**\n"
        "هدّوا السوالف وشدّوا حيلكم لصلاة الفجر، تقبّل الله منا ومنكم يا شباب! 🤍",
    ),
    "Dhuhr": (
        "الظهر",
        "☀️ **أذّن الظهر في حائل ({time})**\n"
        "حيّوا على صلاة الظهر يا شلة، الله يتقبل منا ومنكم ويعطيكم العافية! ✨",
    ),
    "Asr": (
        "العصر",
        "🌤️ **أذّن العصر في حائل ({time})**\n"
        "لا يفوتكم أجر صلاة العصر، تقبّل الله منا ومنكم جميعاً! 🌿",
    ),
    "Maghrib": (
        "المغرب",
        "🌇 **أذّن المغرب في حائل ({time})**\n"
        "حيّوا على صلاة المغرب يا شلة، الله يتقبل منا ومنكم ويعطيكم العافية! ✨",
    ),
    "Isha": (
        "العشاء",
        "🌙 **أذّن العشاء في حائل ({time})**\n"
        "قوموا لصلاة العشاء والله يكتب لنا ولكم الأجر والقبول! 🤍",
    ),
}

# ==========================================
# 2. تصميم الرتب المزخرفة للشلة + طرمبة
# ==========================================
ROLES_BLUEPRINT: List[Dict[str, Any]] = [
    {"name": "👑・قـائـد الـسـيـرفـر", "color": discord.Color.from_rgb(255, 30, 66), "hoist": True, "match_names": []},
    {"name": "🤖・طـرمـبـة", "color": discord.Color.from_rgb(0, 212, 255), "hoist": True, "match_names": ["طرمبة", "طـرمـبـة"]},
    {"name": "⚡・مـحـمـد", "color": discord.Color.from_rgb(52, 152, 219), "hoist": True, "match_names": ["محمد", "مـحـمـد"]},
    {"name": "🔥・أحـمـد", "color": discord.Color.from_rgb(231, 76, 60), "hoist": True, "match_names": ["أحمد", "احمد", "أحـمـد"]},
    {"name": "🎯・عـبـد الـرحـمـن", "color": discord.Color.from_rgb(241, 196, 15), "hoist": True, "match_names": ["عبد الرحمن", "عبدالرحمن", "عـبـد الـرحـمـن"]},
    {"name": "🛡️・خـالـد", "color": discord.Color.from_rgb(46, 204, 113), "hoist": True, "match_names": ["خالد", "خـالـد"]},
    {"name": "🚀・عـلـي", "color": discord.Color.from_rgb(155, 89, 182), "hoist": True, "match_names": ["علي", "عـلـي"]},
]

# ==========================================
# 3. هيكل القوائم والرومات + الرومات المقفلة
# ==========================================
SERVER_BLUEPRINT = [
    {
        "category": "💬・الشات",
        "text_channels": [
            "🥙・شات-مشكل-فلافل",
        ],
        "voice_channels": [],
    },
    {
        "category": "🔊・الصوتي",
        "text_channels": [],
        "voice_channels": [
            "🏎️・عرب-سبن",
            "⛏️・ماين-كرافت-رمضان",
            "💤・AFK",
        ],
    },
    {
        "category": "📌・هام",
        "text_channels": [
            "📢・الأخبار",
            "📿・الأذكار",
            "🌙・قوانين-رمضان",
            "🕌・الأذان",
        ],
        "voice_channels": [],
    },
]

READ_ONLY_CHANNELS = {
    "📢・الأخبار",
    "📿・الأذكار",
    "🌙・قوانين-رمضان",
    "🕌・الأذان",
}

CHANNEL_WELCOME_MESSAGES = {
    "🥙・شات-مشكل-فلافل": (
        "🥙 **حياكم الله في شات مشكل فلافل**\n"
        "سولفوا وخذوا راحتكم هنا، والله يديم اللمة والمحبة بين الشلة 🤍"
    ),
    "📢・الأخبار": (
        "📢 **روم الأخبار والتنبيهات**\n"
        "هنا تنزل أخبار السيرفر، مواعيد التجمعات، وتحديثات الألعاب أول بأول."
    ),
    "📿・الأذكار": (
        "📿 **واحة الأذكار للشلة**\n"
        "هنا ينزل طرمبة أذكاراً خفيفة ومباركة للجميع، والله يكتب لنا ولكم الأجر والبركة 🤍"
    ),
    "🌙・قوانين-رمضان": (
        "🌙 **أهلاً بكم في أجواء رمضان المباركة** ✨\n"
        "هذا الروم مخصص لقوانين الجلسة واللعب خلال الشهر الكريم، والكتابة فيه مقفلة على الجميع للحفاظ على وضوح القواعد:\n\n"
        "1️⃣ **ممنوع السب والشتم نهائياً:** يُمنع منعاً باتاً السب، القذف، الاستهزاء الجارح، أو استخدام الألفاظ المسيئة — مزحنا واضح وحدودنا محفوظة، واحترام بعض فوق كل شيء.\n"
        "2️⃣ **ممنوع التخريب وإفساد الجو:** يُمنع تخريب الرومات، إغراق الشات بالرسائل المزعجة (السبام)، تخريب اللعب أو الميمات عمداً، أو إفساد أجواء الجلسة على الشباب.\n"
        "3️⃣ **احترام أوقات الشهر الكريم:** نراعي أوقات الصلاة، الإفطار، والتراويح والسحور، ونخلي مواعيد التجمعات والألعاب مريحة للجميع.\n"
        "4️⃣ **الالتزام بموضوع كل روم:** نضع السوالف في `🥙・شات-مشكل-فلافل`، والأخبار في `📢・الأخبار`، والأذكار في `📿・الأذكار`، والقوانين في `🌙・قوانين-رمضان`، والأذان في `🕌・الأذان`.\n"
        "5️⃣ **الروح الرياضية في القيمنق والصوت:** نلعب بروح عالية بعيداً عن العصبية الحقيقية أو الصراخ المزعج في المايك، ونحترم رأي الكل أثناء اللعب.\n"
        "6️⃣ **الالتزام والقرارات الإدارية:** أي مخالفة أو تخريب أو سب يتابعها قائد السيرفر والإدارة ويتخذ فيها الإجراء المناسب، والله يديم المحبة واللمة الطيبة بيننا 🤍"
    ),
    "🕌・الأذان": (
        "🕌 **تنبيهات الأذان — توقيت حائل**\n"
        "هنا ينزل التنبيه التلقائي عند دخول وقت **كل الصلوات الخمس (الفجر، الظهر، العصر، المغرب، العشاء)** بتوقيت مدينة حائل."
    ),
}

DHIKR_LIST = [
    "📿 **أذكار الشلة:** سُبحان الله وبحمده، سُبحان الله العظيم 🤍",
    "📿 **تذكير خفيف:** استغفر الله العظيم الذي لا إله إلا هو الحي القيوم وأتوب إليه ✨",
    "📿 **لا تنسوا:** اللهم صلِّ وسلم على نبينا محمد وعلى آله وصحبه أجمعين 🌿",
    "📿 **ذكر وطمأنينة:** لا حول ولا قوة إلا بالله، العلي العظيم 🤲",
    "📿 **أذكار اليوم:** الحمد لله حمداً كثيراً طيباً مباركاً فيه، والله يديم النعم علينا وعليكم 🤍",
]

# ==========================================
# 4. إعداد البوت والصلاحيات (Intents)
# ==========================================
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.guilds = True


class TurmbahBot(commands.Bot):
    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)
        self._bg_tasks_started = False

    async def setup_hook(self):
        await self.tree.sync()
        print("✅ تم مزامنة أوامر السلاش العربية (/) بنجاح!")
        if not self._bg_tasks_started:
            self._bg_tasks_started = True
            self.loop.create_task(prayer_watcher_loop(self))
            self.loop.create_task(dhikr_watcher_loop(self))


bot = TurmbahBot()

# ==========================================
# 5. دوال مواقيت الصلاة والأذكار (توقيت حائل — كل الصلوات)
# ==========================================
def fetch_hail_all_prayers(date_str: str) -> Dict[str, str]:
    url = (
        f"https://api.aladhan.com/v1/timingsByCity/{date_str}"
        "?city=Hail&country=Saudi%20Arabia&method=4"
    )
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        timings = data.get("data", {}).get("timings", {})
        result: Dict[str, str] = {}
        for key in PRAYER_MESSAGES:
            hm = (timings.get(key) or "")[:5]
            if hm:
                result[key] = hm
        return result
    except Exception as exc:
        print(f"Prayer API Error: {exc}")
        return {}


async def broadcast_to_channel_name(bot_instance: commands.Bot, channel_name: str, content: str):
    for guild in bot_instance.guilds:
        ch = discord.utils.get(guild.text_channels, name=channel_name)
        if ch:
            try:
                await ch.send(content)
            except discord.Forbidden:
                pass


async def prayer_watcher_loop(bot_instance: commands.Bot):
    await bot_instance.wait_until_ready()
    sent_today: set[tuple[str, str]] = set()

    while not bot_instance.is_closed():
        now = datetime.now(HAIL_TZ)
        date_key = now.strftime("%d-%m-%Y")
        current_hm = now.strftime("%H:%M")

        sent_today = {(d, p) for (d, p) in sent_today if d == date_key}
        timings_map = await asyncio.to_thread(fetch_hail_all_prayers, date_key)

        for prayer_key, prayer_hm in timings_map.items():
            if current_hm == prayer_hm and (date_key, prayer_key) not in sent_today:
                sent_today.add((date_key, prayer_key))
                _, msg_template = PRAYER_MESSAGES[prayer_key]
                await broadcast_to_channel_name(
                    bot_instance,
                    PRAYER_ANNOUNCE_CHANNEL,
                    msg_template.format(time=prayer_hm),
                )

        await asyncio.sleep(30)


async def dhikr_watcher_loop(bot_instance: commands.Bot):
    await bot_instance.wait_until_ready()
    sent_slots: set[tuple[str, str]] = set()
    scheduled_slots = {"06:00", "12:30", "18:00"}

    while not bot_instance.is_closed():
        now = datetime.now(HAIL_TZ)
        date_key = now.strftime("%d-%m-%Y")
        current_hm = now.strftime("%H:%M")

        sent_slots = {(d, s) for (d, s) in sent_slots if d == date_key}

        if current_hm in scheduled_slots and (date_key, current_hm) not in sent_slots:
            sent_slots.add((date_key, current_hm))
            dhikr_text = random.choice(DHIKR_LIST)
            await broadcast_to_channel_name(bot_instance, DHIKR_ANNOUNCE_CHANNEL, dhikr_text)

        await asyncio.sleep(30)

# ==========================================
# 6. دوال مساعدة للرتب وإعداد السيرفر (حذف الرومات القديمة ثم البناء)
# ==========================================
async def assign_matching_member_roles(guild: discord.Guild, role: discord.Role, match_names: List[str]) -> List[str]:
    assigned: List[str] = []
    if not match_names:
        return assigned

    normalized_targets = {name.strip().lower() for name in match_names}
    for member in guild.members:
        candidate_names = {
            (member.display_name or "").strip().lower(),
            (member.name or "").strip().lower(),
            (member.global_name or "").strip().lower() if getattr(member, "global_name", None) else "",
        }
        if candidate_names & normalized_targets and role not in member.roles:
            try:
                await member.add_roles(role, reason="تعيين الرتبة تلقائياً بواسطة طرمبة")
                assigned.append(member.display_name)
            except discord.Forbidden:
                pass
    return assigned


async def setup_guild_environment(
    guild: discord.Guild,
    leader_member: discord.Member | None = None,
) -> str:
    report_lines = []

    deleted_count = 0
    for channel in list(guild.channels):
        try:
            await channel.delete(reason="إعادة بناء رومات السيرفر بواسطة طرمبة")
            deleted_count += 1
        except Exception:
            pass
    report_lines.append(f"🧹 تم حذف الرومات والقوائم القديمة ({deleted_count}).")

    existing_roles = {r.name: r for r in guild.roles}
    for r_data in reversed(ROLES_BLUEPRINT):
        role_name = r_data["name"]
        role = existing_roles.get(role_name)
        if not role:
            try:
                role = await guild.create_role(
                    name=role_name,
                    color=r_data["color"],
                    hoist=r_data["hoist"],
                    mentionable=True,
                    reason="إنشاء رتب الشلة بواسطة طرمبة",
                )
            except Exception as exc:
                report_lines.append(f"⚠️ رتبة {role_name}: {exc}")
                continue

        assigned = await assign_matching_member_roles(guild, role, r_data["match_names"])
        if assigned:
            report_lines.append(f"🎖️ تم إلباس رتبة **{role_name}** لـ: {', '.join(assigned)}")

    leader_role = discord.utils.get(guild.roles, name="👑・قـائـد الـسـيـرفـر")
    target_leader: discord.Member | None = None
    if LEADER_USER_ID:
        target_leader = guild.get_member(LEADER_USER_ID)
    if not target_leader and leader_member:
        target_leader = leader_member

    if leader_role and target_leader and leader_role not in target_leader.roles:
        try:
            await target_leader.add_roles(leader_role, reason="ربط رتبة قائد السيرفر تلقائياً بواسطة طرمبة")
            report_lines.append(f"👑 تم ربط رتبة **{leader_role.name}** تلقائياً بحسابك ({target_leader.display_name})!")
        except Exception as exc:
            report_lines.append(f"⚠️ ربط رتبة القائد: {exc}")

    for section in SERVER_BLUEPRINT:
        cat_name = section["category"]
        category = discord.utils.get(guild.categories, name=cat_name)
        if not category:
            try:
                category = await guild.create_category(name=cat_name, reason="إعداد السيرفر بواسطة طرمبة")
                report_lines.append(f"📁 تم إنشاء قائمة: **{cat_name}**")
            except Exception as exc:
                report_lines.append(f"❌ فشل إنشاء قائمة {cat_name}: {exc}")
                continue

        for ch_name in section["text_channels"]:
            overwrites: Dict[Any, discord.PermissionOverwrite] = {}
            if ch_name in READ_ONLY_CHANNELS:
                overwrites = {
                    guild.default_role: discord.PermissionOverwrite(
                        view_channel=True,
                        send_messages=False,
                    ),
                    guild.me: discord.PermissionOverwrite(
                        view_channel=True,
                        send_messages=True,
                    ),
                }
                if leader_role:
                    overwrites[leader_role] = discord.PermissionOverwrite(
                        view_channel=True,
                        send_messages=True,
                    )

            ch = discord.utils.get(category.text_channels, name=ch_name)
            if not ch:
                try:
                    ch = await guild.create_text_channel(
                        name=ch_name,
                        category=category,
                        overwrites=overwrites,
                        reason="إعداد السيرفر بواسطة طرمبة",
                    )
                    report_lines.append(f"💬 تم إنشاء روم كتابي: **#{ch_name}**")
                    if ch_name in CHANNEL_WELCOME_MESSAGES:
                        msg = await ch.send(CHANNEL_WELCOME_MESSAGES[ch_name])
                        try:
                            await msg.pin()
                        except Exception:
                            pass
                except Exception as exc:
                    report_lines.append(f"❌ فشل إنشاء روم #{ch_name}: {exc}")

        for vc_name in section["voice_channels"]:
            vc = discord.utils.get(category.voice_channels, name=vc_name)
            if not vc:
                try:
                    await guild.create_voice_channel(
                        name=vc_name,
                        category=category,
                        reason="إعداد السيرفر بواسطة طرمبة",
                    )
                    report_lines.append(f"🔊 تم إنشاء روم صوتي: **{vc_name}**")
                except Exception as exc:
                    report_lines.append(f"❌ فشل إنشاء روم صوتي {vc_name}: {exc}")

    report_lines.append("✅ اكتمل حذف القديم وبناء الهيكل الجديد بالكامل!")
    return "\n".join(report_lines)

# ==========================================
# 7. دالة توليد رد الذكاء الاصطناعي وتشخيص الأخطاء
# ==========================================
def generate_ai_reply_sync(prompt_payload: str) -> tuple[str | None, str | None]:
    if not ai_client:
        return None, "مفتاح GEMINI_API_KEY غير مضاف أو فارغ."

    gen_config = types.GenerateContentConfig(
        temperature=0.85,
        max_output_tokens=1000,
    )

    last_error = "تعذر الحصول على رد من الموديل."
    for model_name in PRIMARY_AI_MODELS:
        try:
            response = ai_client.models.generate_content(
                model=model_name,
                contents=prompt_payload,
                config=gen_config,
            )
            text = (getattr(response, "text", None) or "").strip()
            if text:
                return text, None
            last_error = f"رد فارغ من {model_name}"
        except Exception as exc:
            last_error = f"{model_name}: {exc}"
            print(f"[AI_MODEL_ERROR_FULL] {last_error}", flush=True)

    return None, last_error


def format_friendly_ai_error(raw_error: str) -> str:
    lowered = raw_error.lower()
    if "غير مضاف" in raw_error or "api_key" in lowered or "401" in lowered or "invalid" in lowered or "expired" in lowered:
        return "⚠️ مشكلة في مفتاح **GEMINI_API_KEY** (تأكد أنه مضاف وصحيح وغير منتهي)."
    if "429" in lowered or "quota" in lowered or "resource_exhausted" in lowered:
        detail = raw_error.replace("\n", " ")[:220]
        return (
            "⚠️ وصلنا للحد المسموح من طلبات Gemini حالياً (`429 / Quota`).\n"
            f"**السبب الدقيق:** `{detail}`"
        )
    return f"⚠️ تعذر الاتصال بالذكاء الاصطناعي حالياً: `{raw_error[:200]}`"


def fit_single_discord_message(text: str, limit: int = 1950) -> str:
    clean = text.strip()
    if len(clean) <= limit:
        return clean
    truncated = clean[:limit]
    last_break = max(truncated.rfind("\n"), truncated.rfind(" "))
    if last_break > limit // 2:
        truncated = truncated[:last_break]
    return truncated.rstrip() + "…"


def acquire_os_message_lock_sync(message_id: int) -> bool:
    lock_path = f"/tmp/turmbah_msg_{message_id}.lock"
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o666)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pos = os.lseek(fd, 0, os.SEEK_END)
        if pos > 0:
            os.lseek(fd, 0, os.SEEK_SET)
            content = os.read(fd, 32).decode("utf-8", errors="ignore").strip()
            if content.startswith("done:"):
                fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)
                return False
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        os.write(fd, f"done:{int(time.time())}".encode("utf-8"))
        os.fsync(fd)
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
        return True
    except BlockingIOError:
        return False
    except Exception:
        return True


async def already_replied_in_discord(message: discord.Message) -> bool:
    if not bot.user:
        return False
    try:
        async for recent_msg in message.channel.history(limit=6, after=message):
            if (
                recent_msg.author.id == bot.user.id
                and recent_msg.reference
                and recent_msg.reference.message_id == message.id
            ):
                return True
    except Exception:
        pass
    return False

# ==========================================
# 8. أحداث البوت (تشغيل + ردود الذكاء الاصطناعي)
# ==========================================
@bot.event
async def on_ready():
    await bot.change_presence(
        activity=discord.Activity(type=discord.ActivityType.watching, name="ديوانية الشلة 👀")
    )
    print(f"🚀 طرمبة جاهز وشغال بحساب: {bot.user} (PID={os.getpid()})", flush=True)


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return

    is_mentioned = bot.user in message.mentions if bot.user else False
    has_trigger_word = any(word in message.content for word in ["طرمبة", "طرمبه"])

    if is_mentioned or has_trigger_word:
        now_ts = time.monotonic()
        prompt_sig = (message.channel.id, message.author.id, message.content.strip().lower())

        async with _MESSAGE_GUARD_LOCK:
            if message.id in _PROCESSED_MESSAGE_IDS or message.id in _IN_FLIGHT_MESSAGE_IDS:
                return

            last_ts = _RECENT_USER_PROMPTS.get(prompt_sig)
            if last_ts is not None and (now_ts - last_ts) < 10.0:
                return

            _IN_FLIGHT_MESSAGE_IDS.add(message.id)
            _RECENT_USER_PROMPTS[prompt_sig] = now_ts

            if len(_RECENT_USER_PROMPTS) > 500:
                cutoff = now_ts - 30.0
                expired = [k for k, v in _RECENT_USER_PROMPTS.items() if v < cutoff]
                for k in expired:
                    _RECENT_USER_PROMPTS.pop(k, None)

        try:
            os_claimed = await asyncio.to_thread(acquire_os_message_lock_sync, message.id)
            if not os_claimed:
                return

            if await already_replied_in_discord(message):
                return

            clean_prompt = message.content
            if bot.user:
                clean_prompt = clean_prompt.replace(f"<@{bot.user.id}>", "").replace(f"<@!{bot.user.id}>", "")
            clean_prompt = clean_prompt.strip()
            if not clean_prompt:
                clean_prompt = "هلا طرمبة، عطنا سالفة أو رد وافي للشلة!"

            system_instruction = (
                "أنت 'طرمبة'، بوت شلة أصدقاء في ديسكورد. "
                "سولف بلهجة سعودية عفوية ومرح، وخذ راحتك بالكلام والتفصيل والشرح والسوالف الحلوة "
                "بدون اختصار مخل، واجمع ردك كامل في رسالة واحدة مرتبة."
            )
            payload = f"{system_instruction}\n\n{message.author.display_name}: {clean_prompt}"
            reply_text, err_reason = await asyncio.to_thread(generate_ai_reply_sync, payload)

            if await already_replied_in_discord(message):
                return

            if reply_text:
                await message.reply(fit_single_discord_message(reply_text))
            else:
                await message.reply(format_friendly_ai_error(err_reason or ""))
        finally:
            async with _MESSAGE_GUARD_LOCK:
                _IN_FLIGHT_MESSAGE_IDS.discard(message.id)
                _PROCESSED_MESSAGE_IDS.add(message.id)
                if len(_PROCESSED_MESSAGE_IDS) > 5000:
                    _PROCESSED_MESSAGE_IDS.clear()
                    _PROCESSED_MESSAGE_IDS.add(message.id)

    await bot.process_commands(message)

# ==========================================
# 9. أوامر السلاش العربية (/إعداد، /مافيا، /كراسي)
# ==========================================
@bot.tree.command(name="إعداد", description="حذف الرومات القديمة وإعادة بناء السيرفر ورتب الشلة بالكامل")
@app_commands.checks.has_permissions(administrator=True)
async def setup_command(interaction: discord.Interaction):
    member_invoker = interaction.user if isinstance(interaction.user, discord.Member) else None
    if not interaction.guild or not member_invoker or not member_invoker.guild_permissions.administrator:
        await interaction.response.send_message("❌ هذا الأمر مخصص لـ **قائد السيرفر** فقط!", ephemeral=True)
        return

    await interaction.response.defer()
    result = await setup_guild_environment(interaction.guild, leader_member=member_invoker)
    for i in range(0, len(result), 1900):
        await interaction.followup.send(result[i:i + 1900])


@setup_command.error
async def setup_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        await interaction.response.send_message("❌ هذا الأمر مخصص لـ **قائد السيرفر** فقط!", ephemeral=True)


MAFIA_OPENERS = [
    (
        "🕶️ **THE NIGHT FALLS OVER THE CITY...**\n"
        "*\"The family gathers in the shadows. Trust nobody, watch your back, and let the game begin.\"*\n"
        "*(الليل يخيّم على المدينة... العائلة تجتمع في الظل. لا تثق بأحد، احمِ ظهرك، ولتبدأ اللعبة!)*"
    ),
    (
        "💼 **DON TURMBA'S BRIEFING:**\n"
        "*\"A mole is inside the crew. Tonight, someone makes a move—and tomorrow, everyone points fingers.\"*\n"
        "*(في خائن وسط الشلة. الليلة أحدهم يتحرك—وبكرة الكل يبدأ يتهم الثاني!)*"
    ),
]

MAFIA_ROLES_POOL = [
    ("🕶️ زعيم المافيا", "تحرك بحذر ولا تنكشف، واختر هدفك في الليل."),
    ("💉 الطبيب", "احمِ شخصاً واحداً كل ليلة من غدر المافيا."),
    ("🕵️ المحقق", "فتّش عن هوية لاعب واحد كل ليلة لتكشف حقيقته."),
    ("🤝 فرد من العائلة", "راقب تصرفات الكل وشارك في كشف المافيا وقت النقاش."),
]


@bot.tree.command(name="مافيا", description="يبدأ لعبة مافيا للشلة ويرسل الأدوار سراً في الخاص")
async def mafia_command(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message("❌ هذا الأمر يشتغل جوا السيرفر بس!", ephemeral=True)
        return

    human_members = [m for m in interaction.guild.members if not m.bot]
    random.shuffle(human_members)

    if len(human_members) < 3:
        await interaction.response.send_message(
            "🎭 نحتاج على الأقل **3 لاعبين** بالسيرفر عشان تبدأ لعبة مافيا مضبوطة!",
            ephemeral=True,
        )
        return

    opener = random.choice(MAFIA_OPENERS)
    selected_players = human_members[: min(len(human_members), 6)]

    assigned_roles = [("🕶️ زعيم المافيا", "تحرك بحذر ولا تنكشف، واختر هدفك في الليل.")]
    other_roles = [r for r in MAFIA_ROLES_POOL if "مافيا" not in r[0]]
    for idx in range(1, len(selected_players)):
        role_title, role_desc = other_roles[(idx - 1) % len(other_roles)]
        assigned_roles.append((role_title, role_desc))

    random.shuffle(assigned_roles)

    dm_sent = 0
    blocked_players = []
    for member, (r_title, r_desc) in zip(selected_players, assigned_roles):
        try:
            await member.send(
                f"🎭 **دورك السري في لعبة المافيا ({interaction.guild.name}):**\n"
                f"**{r_title}**\n{r_desc}\n*(خل دورك مستور ولا تفضح نفسك!)*"
            )
            dm_sent += 1
        except discord.Forbidden:
            blocked_players.append(member.mention)

    players_mentions = " ، ".join(m.mention for m in selected_players)
    status_lines = [f"📩 تم إرسال الأدوار السرية في الخاص لـ **{dm_sent}** من اللاعبين."]
    if blocked_players:
        status_lines.append(f"⚠️ الرسائل الخاصة مقفلة عند: {' ، '.join(blocked_players)} (افتحوا الخاص للجولة الجاية).")

    await interaction.response.send_message(
        f"{opener}\n\n"
        f"🎲 **اللاعبون المشاركون ({len(selected_players)}):** {players_mentions}\n"
        + "\n".join(status_lines)
        + "\n🌙 **مرحلة الليل بدأت:** الكل يجهز خطته بهدوء قبل نقاش النهار!"
    )


@bot.tree.command(name="كراسي", description="يبدأ لعبة الكراسي الموسيقية بين أعضاء الشلة!")
async def chairs_command(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message("❌ هذا الأمر يشتغل جوا السيرفر بس!", ephemeral=True)
        return

    players = [m for m in interaction.guild.members if not m.bot]
    random.shuffle(players)

    if len(players) < 3:
        await interaction.response.send_message(
            "🪑 نحتاج على الأقل **3 لاعبين** بالسيرفر عشان نلعب كراسي ونضحك!",
            ephemeral=True,
        )
        return

    players = players[: min(len(players), 6)]
    players_mentions = " ، ".join(p.mention for p in players)

    await interaction.response.send_message(
        f"🪑🎶 **بدأت لعبة الكراسي الموسيقية بإشراف طرمبة!**\n"
        f"👥 **المشاركون ({len(players)}):** {players_mentions}\n"
        f"🔊 *الموسيقى شغالة... الكل يلف حول الكراسي ولا أحد يقعد قبل الصفارة!*"
    )

    elim_jokes = [
        "تأخر ثانية وحدة وانكسر الكرسي تحته 😂",
        "كان يسولف ونسى يقعد، طلع برا! 💀",
        "حاول يغش ويجلس عالطرف بس طرمبة كشفه 👀",
        "انزلق وهو يركض عالكرسي الأخير 🏃‍♂️💨",
    ]

    round_num = 1
    while len(players) > 1:
        await asyncio.sleep(3)
        chairs_count = len(players) - 1
        eliminated = random.choice(players)
        players.remove(eliminated)
        joke = random.choice(elim_jokes)

        if len(players) > 1:
            remaining_str = " ، ".join(p.display_name for p in players)
            await interaction.channel.send(
                f"🛑 **الجولة {round_num} — وقفت الموسيقى! (عدد الكراسي: {chairs_count})**\n"
                f"❌ طلع برا: {eliminated.mention} — *{joke}*\n"
                f"🔥 **الباقون ({len(players)}):** {remaining_str}"
            )
            round_num += 1
        else:
            winner = players[0]
            await interaction.channel.send(
                f"🏆🎉 **النهائي — وقفت الموسيقى عالكرسي الأخير!**\n"
                f"❌ طلع بالمركز الثاني: {eliminated.mention} — *{joke}*\n"
                f"👑 **بطل الكراسي الموسيقية:** {winner.mention} — مبروك يا بطل، القهوة اليوم عليك! ☕🔥"
            )

# ==========================================
# 10. تشغيل البوت (Keep-Alive + Discord)
# ==========================================
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, format, *args):
        pass


def start_keep_alive_server():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()


if __name__ == "__main__":
    discord_token = os.environ.get("DISCORD_TOKEN") or globals().get("DISCORD_TOKEN")
    gemini_api_key = os.environ.get("GEMINI_API_KEY") or globals().get("GEMINI_API_KEY")
    leader_user_id = os.environ.get("LEADER_USER_ID") or globals().get("LEADER_USER_ID")

    if not discord_token:
        raise ValueError("❌ لم يتم العثور على DISCORD_TOKEN في متغيرات البيئة!")

    if not gemini_api_key:
        print("⚠️ تحذير: لم يتم العثور على GEMINI_API_KEY في متغيرات البيئة.")

    if leader_user_id:
        print("ℹ️ تم العثور على LEADER_USER_ID وسيتم اعتماده.")

    start_keep_alive_server()
    bot.run(discord_token)
