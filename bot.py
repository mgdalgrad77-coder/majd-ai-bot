import os
import json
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

# ==========================================
# 1. إعدادات المفاتيح والبيئة (Environment Variables)
# ==========================================
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# معرّف حسابك (User ID) لربط رتبة قائد السيرفر تلقائياً، أو يُستخدم منفّذ أمر /إعداد كبديل
LEADER_USER_ID_RAW = os.getenv("LEADER_USER_ID", "").strip()
LEADER_USER_ID: int | None = int(LEADER_USER_ID_RAW) if LEADER_USER_ID_RAW.isdigit() else None

# تهيئة الذكاء الاصطناعي (طرمبة)
ai_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

# إعدادات التوقيت والرومات المخصصة للأذان والأذكار
HAIL_TZ = ZoneInfo("Asia/Riyadh")
PRAYER_ANNOUNCE_CHANNEL = "🕌・الأذان"
DHIKR_ANNOUNCE_CHANNEL = "📿・أذكار"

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
# 3. هيكل الرومات + الرومات المقفلة
# ==========================================
SERVER_BLUEPRINT = [
    {
        "category": "🏠 ديوانية الشلة",
        "text_channels": [
            "🌙・قوانين-رمضان",
            "📢・أخبار",
            "🕌・الأذان",
            "📿・أذكار",
            "🌙・الشات",
            "💬・سوالف-الشلة",
            "📸・لقطات-وميمز",
        ],
        "voice_channels": [
            "☕・مجلس-السوالف",
            "🌙・عرب-سبن",
            "🌙・رمضان",
            "🌙・AFK",
        ],
    },
    {
        "category": "🎮 القيمنق والصوت",
        "text_channels": [
            "🕹️・تنسيق-اللعب",
            "🤖・سولف-مع-طرمبة",
        ],
        "voice_channels": [
            "🎧・روم-القيمنق",
            "🌙・ماين-كرافت",
        ],
    },
]

# الرومات المقفلة (الكل يشوفها ويقرأها، والكتابة للبوت ورتبة قائد السيرفر فقط)
READ_ONLY_CHANNELS = {
    "📢・أخبار",
    "🌙・قوانين-رمضان",
    "🕌・الأذان",
    "📿・أذكار",
}

# الرسائل التلقائية عند إنشاء الرومات
CHANNEL_WELCOME_MESSAGES = {
    "🌙・قوانين-رمضان": (
        "🌙 **أهلاً بكم في أجواء رمضان المباركة** ✨\n"
        "هذا الروم مخصص لقوانين الجلسة واللعب خلال الشهر الكريم، والكتابة فيه مقفلة على الجميع للحفاظ على وضوح القواعد:\n\n"
        "1️⃣ **ممنوع السب والشتم نهائياً:** يُمنع منعاً باتاً السب، القذف، الاستهزاء الجارح، أو استخدام الألفاظ المسيئة — مزحنا واضح وحدودنا محفوظة، واحترام بعض فوق كل شيء.\n"
        "2️⃣ **ممنوع التخريب وإفساد الجو:** يُمنع تخريب الرومات، إغراق الشات بالرسائل المزعجة (السبام)، تخريب اللعب أو الميمات عمداً، أو إفساد أجواء الجلسة على الشباب.\n"
        "3️⃣ **احترام أوقات الشهر الكريم:** نراعي أوقات الصلاة، الإفطار، والتراويح والسحور، ونخلي مواعيد التجمعات والألعاب مريحة للجميع.\n"
        "4️⃣ **الالتزام بموضوع كل روم:** نضع الشات في `🌙・الشات` والسوالف في `💬・سوالف-الشلة`، الصور والميمز في `📸・لقطات-وميمز`، التنسيق في `🕹️・تنسيق-اللعب`، الأذان في `🕌・الأذان`، الأذكار في `📿・أذكار`، والكلام مع البوت في `🤖・سولف-مع-طرمبة`.\n"
        "5️⃣ **الروح الرياضية في القيمنق والصوت:** نلعب بروح عالية بعيداً عن العصبية الحقيقية أو الصراخ المزعج في المايك، ونحترم رأي الكل أثناء اللعب.\n"
        "6️⃣ **الالتزام والقرارات الإدارية:** أي مخالفة أو تخريب أو سب يتابعها قائد السيرفر والإدارة ويتخذ فيها الإجراء المناسب، والله يديم المحبة واللمة الطيبة بيننا 🤍"
    ),
    "📢・أخبار": (
        "📢 **روم الأخبار والتنبيهات**\n"
        "هنا تنزل أخبار السيرفر، مواعيد التجمعات، وتحديثات الألعاب أول بأول."
    ),
    "🕌・الأذان": (
        "🕌 **تنبيهات الأذان — توقيت حائل**\n"
        "هنا ينزل التنبيه التلقائي عند دخول وقت **أذان الفجر** و**أذان المغرب** بتوقيت مدينة حائل."
    ),
    "📿・أذكار": (
        "📿 **واحة الأذكار للشلة**\n"
        "هنا ينزل طرمبة أذكاراً خفيفة ومباركة للجميع، والله يكتب لنا ولكم الأجر والبركة 🤍"
    ),
    "🌙・الشات": (
        "🌙 **حياكم الله في شات رمض🌙ان**\n"
        "سولفوا وخذوا راحتكم هنا، والله يديم اللمة والمحبة بين الشلة 🤍"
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
# 5. دوال مواقيت الصلاة والأذكار (توقيت حائل)
# ==========================================
def fetch_hail_fajr_maghrib(date_str: str) -> tuple[str | None, str | None]:
    """يجلب وقت الفجر والمغرب لحائل بصيغة HH:MM حسب تقويم أم القرى."""
    url = (
        f"https://api.aladhan.com/v1/timingsByCity/{date_str}"
        "?city=Hail&country=Saudi%20Arabia&method=4"
    )
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        timings = data.get("data", {}).get("timings", {})
        fajr = (timings.get("Fajr") or "")[:5]
        maghrib = (timings.get("Maghrib") or "")[:5]
        return fajr or None, maghrib or None
    except Exception as exc:
        print(f"Prayer API Error: {exc}")
        return None, None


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
        fajr_hm, maghrib_hm = await asyncio.to_thread(fetch_hail_fajr_maghrib, date_key)

        if fajr_hm and current_hm == fajr_hm and (date_key, "Fajr") not in sent_today:
            sent_today.add((date_key, "Fajr"))
            await broadcast_to_channel_name(
                bot_instance,
                PRAYER_ANNOUNCE_CHANNEL,
                f"🌅 **أذّن الفجر في حائل ({fajr_hm})**\n"
                "لك هدّوا السوالف وشدّوا حيلكم للصلاة، تقبّل الله منا ومنكم يا شباب! 🤍",
            )

        if maghrib_hm and current_hm == maghrib_hm and (date_key, "Maghrib") not in sent_today:
            sent_today.add((date_key, "Maghrib"))
            await broadcast_to_channel_name(
                bot_instance,
                PRAYER_ANNOUNCE_CHANNEL,
                f"🌇 **أذّن المغرب في حائل ({maghrib_hm})**\n"
                "حيّوا على الصلاة يا شلة، الله يتقبل منا ومنكم ويعطيكم العافية! ✨",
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
# 6. دوال مساعدة للرتب وإعداد السيرفر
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
    wipe_existing: bool = False,
    leader_member: discord.Member | None = None,
) -> str:
    report_lines = []

    if wipe_existing:
        for channel in list(guild.channels):
            try:
                await channel.delete(reason="مسح الرومات القديمة بعد التأكيد بواسطة طرمبة")
            except Exception:
                pass
        report_lines.append("🧹 تم مسح الرومات القديمة بالكامل بعد التأكيد.")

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
            except discord.Forbidden:
                report_lines.append(f"⚠️ ما قدرت أنشئ رتبة {role_name} (تأكد من صلاحيات البوت).")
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
        except discord.Forbidden:
            report_lines.append(f"⚠️ ما قدرت ألبسك رتبة {leader_role.name}؛ ارفع رتبة البوت فوق رتبة القائد في إعدادات السيرفر.")

    for section in SERVER_BLUEPRINT:
        cat_name = section["category"]
        category = discord.utils.get(guild.categories, name=cat_name)
        if not category:
            category = await guild.create_category(name=cat_name, reason="إعداد السيرفر بواسطة طرمبة")

        for ch_name in section["text_channels"]:
            overwrites = None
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
                ch = await guild.create_text_channel(
                    name=ch_name,
                    category=category,
                    overwrites=overwrites,
                    reason="إعداد السيرفر بواسطة طرمبة",
                )
                if ch_name in CHANNEL_WELCOME_MESSAGES:
