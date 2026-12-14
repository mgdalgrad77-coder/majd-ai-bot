import os
import time
import random
import asyncio
import datetime
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
import discord
from discord.ext import commands, tasks
import aiohttp

# ================= الإعدادات والمتغيرات =================
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
PRAYER_CHANNEL_ID = int(os.getenv("PRAYER_CHANNEL_ID", "0"))
AZKAR_CHANNEL_ID = int(os.getenv("AZKAR_CHANNEL_ID", "0"))
CITY = os.getenv("CITY", "Hail")
COUNTRY = os.getenv("COUNTRY", "Saudi Arabia")
PORT = int(os.getenv("PORT", "10000"))

preferred_endpoint = None  # ("v1beta", "model-name") أو ("v1", "model-name")

EXCLUDED_MODEL_KEYWORDS = (
    "tts",
    "audio",
    "image",
    "imagen",
    "veo",
    "embedding",
    "live",
    "aqa",
)

# ================= سيرفر الصحة لـ Render و UptimeRobot =================
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write("Bot is alive and running!".encode("utf-8"))

    def log_message(self, format, *args):
        pass

def run_health_server():
    server = HTTPServer(("0.0.0.0", PORT), HealthHandler)
    server.serve_forever()

# ================= إعداد بوت ديسكورد =================
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)

user_cooldowns = {}
COOLDOWN_SECONDS = 3
channel_history = {}

SYSTEM_PROMPT = (
    "أنت بوت ديسكورد عربي ذكي وخفيف دم اسمك 'طرمبه' (ومعروف أيضاً بـ مجد AI). "
    "أسلوبك سعودي عفوي، مرح، ومحترم. "
    "أجب باختصار ووضوح في جملة إلى ثلاث جمل كاملة ومفيدة، ولا تقطع كلامك أبداً، "
    "ولا تضف نكتاً عشوائية إلا إذا طلب المستخدم نكتة."
)

AZKAR_LIST = [
    "سبحان الله وبحمده، سبحان الله العظيم.",
    "لا إله إلا أنت سبحانك إني كنت من الظالمين.",
    "أستغفر الله العظيم الذي لا إله إلا هو الحي القيوم وأتوب إليه.",
    "اللهم صلِّ وسلم على نبينا محمد وعلى آله وصحبه أجمعين.",
    "لا حول ولا قوة إلا بالله العلي العظيم.",
    "رضيت بالله رباً، وبالإسلام ديناً، وبمحمد ﷺ نبياً.",
    "حسبي الله لا إله إلا هو عليه توكلت وهو رب العرش العظيم.",
    "سبحان الله، والحمد لله، ولا إله إلا الله، والله أكبر.",
]

# ================= دالة مساعدة لجلب الروم حسب الـ ID =================
async def resolve_channel(channel_id: int, fallback_to_any: bool = False):
    if channel_id:
        ch = bot.get_channel(channel_id)
        if ch:
            return ch
        try:
            return await bot.fetch_channel(channel_id)
        except Exception as e:
            print(f"[CHANNEL FETCH ERROR] id={channel_id} err={e}")
            return None

    if not fallback_to_any:
        return None

    for guild in bot.guilds:
        me = guild.me
        if not me:
            continue
        for channel in guild.text_channels:
            perms = channel.permissions_for(me)
            if perms.send_messages and perms.view_channel:
                return channel
    return None

def is_text_chat_model(name: str) -> bool:
    low = name.lower()
    return not any(bad in low for bad in EXCLUDED_MODEL_KEYWORDS)

# ================= اكتشاف موديل نصي متاح تلقائياً =================
async def discover_model(session: aiohttp.ClientSession, api_key: str):
    global preferred_endpoint
    if preferred_endpoint:
        return preferred_endpoint

    for api_ver in ["v1beta", "v1"]:
        list_url = f"https://generativelanguage.googleapis.com/{api_ver}/models?key={api_key}"
        async with session.get(list_url) as resp:
            if resp.status != 200:
                body = await resp.text()
                print(f"[GEMINI LIST MODELS ERROR] ver={api_ver} status={resp.status} body={body[:250]}")
                continue

            data = await resp.json()
            models = data.get("models", [])
            supported = []
            for m in models:
                methods = m.get("supportedGenerationMethods", [])
                short_name = m.get("name", "").replace("models/", "")
                if "generateContent" in methods and short_name and is_text_chat_model(short_name):
                    supported.append(short_name)

            print(f"[GEMINI TEXT MODELS {api_ver}] {supported}")
            if not supported:
                continue

            exact_or_clean = [
                "gemini-2.5-flash",
                "gemini-2.0-flash",
                "gemini-2.0-flash-lite",
                "gemini-flash-latest",
            ]
            for target in exact_or_clean:
                if target in supported:
                    preferred_endpoint = (api_ver, target)
                    return preferred_endpoint

            for name in supported:
                if "flash" in name and "preview" not in name:
                    preferred_endpoint = (api_ver, name)
                    return preferred_endpoint

            for name in supported:
                if "flash" in name:
                    preferred_endpoint = (api_ver, name)
                    return preferred_endpoint

            preferred_endpoint = (api_ver, supported[0])
            return preferred_endpoint

    return None

# ================= دالة الذكاء الاصطناعي (Gemini) =================
async def generate_ai_reply(channel_id: int, user_name: str, user_message: str) -> str:
    global preferred_endpoint
    if not GEMINI_API_KEY:
        return "هلا والله! مفتاح GEMINI_API_KEY غير مضبوط حالياً في إعدادات الاستضافة."

    api_key = GEMINI_API_KEY.strip()
    history = channel_history.setdefault(channel_id, [])
    history.append({"role": "user", "parts": [{"text": f"{user_name}: {user_message}"}]})
    if len(history) > 6:
        history[:] = history[-6:]

    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": history,
        "generationConfig": {
            "temperature": 0.7,
            "maxOutputTokens": 700,
        },
    }

    try:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            endpoint_info = await discover_model(session, api_key)
            if not endpoint_info:
                return "حصل ضغط بسيط أو المفتاح يحتاج مراجعة، جرب بعد شوي."

            api_ver, model_name = endpoint_info
            url = f"https://generativelanguage.googleapis.com/{api_ver}/models/{model_name}:generateContent?key={api_key}"
            async with session.post(url, json=payload) as resp:
                if resp.status in (400, 404):
                    print(f"[GEMINI SWITCH MODEL] ver={api_ver} model={model_name} status={resp.status}")
                    preferred_endpoint = None
                    endpoint_info = await discover_model(session, api_key)
                    if endpoint_info:
                        api_ver, model_name = endpoint_info
                        retry_url = f"https://generativelanguage.googleapis.com/{api_ver}/models/{model_name}:generateContent?key={api_key}"
                        async with session.post(retry_url, json=payload) as retry_resp:
                            if retry_resp.status != 200:
                                body = await retry_resp.text()
                                print(f"[GEMINI RETRY ERROR] status={retry_resp.status} body={body[:300]}")
                                return "حصل ضغط بسيط أو المفتاح يحتاج مراجعة، جرب بعد شوي."
                            data = await retry_resp.json()
                    else:
                        return "حصل ضغط بسيط أو المفتاح يحتاج مراجعة، جرب بعد شوي."
                elif resp.status != 200:
                    body = await resp.text()
                    print(f"[GEMINI ERROR] model={model_name} status={resp.status} body={body[:300]}")
                    return "حصل ضغط بسيط أو المفتاح يحتاج مراجعة، جرب بعد شوي."
                else:
                    data = await resp.json()

                candidates = data.get("candidates", [])
                if not candidates:
                    return "ما قدرت أستوعب الرسالة زين، وضحها لي أكثر."

                parts = candidates[0].get("content", {}).get("parts", [])
                reply_text = "".join(p.get("text", "") for p in parts).strip()
                if not reply_text:
                    return "سمّ، وش بغيت؟"
                history.append({"role": "model", "parts": [{"text": reply_text}]})
                return reply_text
    except asyncio.TimeoutError:
        return "تأخر الاتصال شوي، أعد رسالتك وأبشر."
    except Exception as e:
        print(f"[GEMINI EXCEPTION] {e}")
        return "صار خطأ بسيط بالاتصال، جرب مرة ثانية."

# ================= مواقيت الصلاة وعدّاد رمضان =================
last_sent_prayer = ""
last_sent_zekr = ""

async def fetch_prayer_times():
    url = f"https://api.aladhan.com/v1/timingsByCity?city={CITY}&country={COUNTRY}&method=4"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=10) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return data["data"]["timings"], data["data"]["date"]["hijri"]
    except Exception:
        return None, None
    return None, None

@tasks.loop(minutes=1)
async def scheduled_tasks():
    global last_sent_prayer, last_sent_zekr

    now_ksa = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3)
    current_hm = now_ksa.strftime("%H:%M")
    today_key = now_ksa.strftime("%Y-%m-%d")

    # إرسال تنبيه الصلاة في روم الأذان فقط
    prayer_channel = await resolve_channel(PRAYER_CHANNEL_ID, fallback_to_any=False)
    if prayer_channel:
        timings, _ = await fetch_prayer_times()
        if timings:
            prayers = {
                "Fajr": "الفجر",
                "Dhuhr": "الظهر",
                "Asr": "العصر",
                "Maghrib": "المغرب",
                "Isha": "العشاء",
            }
            for eng_name, ar_name in prayers.items():
                prayer_time = timings.get(eng_name, "")[:5]
                unique_id = f"{today_key}_{eng_name}"
                if current_hm == prayer_time and last_sent_prayer != unique_id:
                    last_sent_prayer = unique_id
                    try:
                        await prayer_channel.send(
                            f"🕌 حان الآن موعد أذان **{ar_name}** حسب توقيت **حائل** ({prayer_time})."
                        )
                    except Exception as e:
                        print(f"[PRAYER SEND ERROR] {e}")

    # إرسال الأذكار في روم الأذكار فقط
    azkar_channel = await resolve_channel(AZKAR_CHANNEL_ID, fallback_to_any=False)
    if azkar_channel and now_ksa.minute == 0 and now_ksa.hour % 2 == 0:
        zekr_key = f"{today_key}_{now_ksa.hour}"
        if last_sent_zekr != zekr_key:
            last_sent_zekr = zekr_key
            zekr = random.choice(AZKAR_LIST)
            try:
                await azkar_channel.send(f"📿 **ذكر:** {zekr}")
            except Exception as e:
                print(f"[AZKAR SEND ERROR] {e}")

# ================= أوامر البوت =================
@bot.command(name="صلاة", aliases=["الصلاة", "اوقات_الصلاة", "حائل"])
async def prayer_cmd(ctx):
    timings, hijri = await fetch_prayer_times()
    if not timings:
        await ctx.reply("تعذر جلب مواقيت الصلاة لحائل حالياً، جرب بعد شوي.")
        return
    msg = (
        f"🕌 **مواقيت الصلاة اليوم ({hijri.get('date', '')} هـ) - حائل:**\n"
        f"• الفجر: `{timings['Fajr']}`\n"
        f"• الظهر: `{timings['Dhuhr']}`\n"
        f"• العصر: `{timings['Asr']}`\n"
        f"• المغرب: `{timings['Maghrib']}`\n"
        f"• العشاء: `{timings['Isha']}`"
    )
    await ctx.reply(msg)

@bot.command(name="رمضان")
async def ramadan_cmd(ctx):
    _, hijri = await fetch_prayer_times()
    if not hijri:
        await ctx.reply("تعذر التحقق من التاريخ الهجري حالياً.")
        return
    month_num = int(hijri["month"]["number"])
    day_num = int(hijri["day"])
    if month_num == 9:
        await ctx.reply(f"🌙 مبارك عليكم الشهر! نحن اليوم في **{day_num} رمضان**.")
    else:
        months_left = (9 - month_num) if month_num < 9 else (12 - month_num + 9)
        approx_days = max(1, (months_left * 30) - day_num)
        await ctx.reply(
            f"🌙 باقي على شهر رمضان المبارك تقريباً **{approx_days} يوم** "
            f"(التاريخ الهجري اليوم: {day_num} {hijri['month']['ar']})."
        )

@bot.command(name="اذكار", aliases=["ذكر", "أذكار"])
async def azkar_cmd(ctx):
    zekr = random.choice(AZKAR_LIST)
    await ctx.reply(f"📿 {zekr}")

@bot.command(name="حذف", aliases=["مسح", "clear"])
@commands.has_permissions(manage_messages=True)
async def delete_cmd(ctx, amount: int = 5):
    if amount < 1 or amount > 100:
        await ctx.reply("اكتب رقماً بين 1 و 100، مثال: `!حذف 5`")
        return
    deleted = await ctx.channel.purge(limit=amount + 1)
    msg = await ctx.send(f"🗑️ تم حذف **{max(0, len(deleted) - 1)}** رسالة.")
    await asyncio.sleep(3)
    try:
        await msg.delete()
    except Exception:
        pass

@delete_cmd.error
async def delete_cmd_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.reply("ما عندك صلاحية حذف الرسائل في هذا الروم.")

# ================= أحداث التشغيل والرسائل =================
@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")
    if not scheduled_tasks.is_running():
        scheduled_tasks.start()

@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return

    await bot.process_commands(message)
    if message.content.startswith("!"):
        return

    content_clean = message.content.strip()
    is_mentioned = bot.user in message.mentions
    has_trigger = "طرمبه" in content_clean or "طرمبة" in content_clean

    if is_mentioned or has_trigger:
        now = time.time()
        last_time = user_cooldowns.get(message.author.id, 0)
        if now - last_time < COOLDOWN_SECONDS:
            return
        user_cooldowns[message.author.id] = now

        prompt_text = content_clean.replace(f"<@{bot.user.id}>", "").replace(f"<@!{bot.user.id}>", "").strip()
        if not prompt_text:
            prompt_text = "هلا طرمبه"

        async with message.channel.typing():
            reply = await generate_ai_reply(message.channel.id, message.author.display_name, prompt_text)
            await message.reply(reply[:1950], mention_author=False)

# ================= نقطة الانطلاق =================
if __name__ == "__main__":
    if not DISCORD_TOKEN:
        raise RuntimeError("DISCORD_TOKEN is missing in environment variables!")
    threading.Thread(target=run_health_server, daemon=True).start()
    bot.run(DISCORD_TOKEN)
