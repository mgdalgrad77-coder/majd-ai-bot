import os, random, asyncio, datetime, threading
from http.server import HTTPServer, BaseHTTPRequestHandler
import discord
from discord.ext import commands, tasks
import aiohttp

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GEMINI_API_KEY = (os.getenv("GEMINI_API_KEY") or "").strip()
PRAYER_CHANNEL_ID = int(os.getenv("PRAYER_CHANNEL_ID", "0"))
AZKAR_CHANNEL_ID = int(os.getenv("AZKAR_CHANNEL_ID", "0"))
CITY = os.getenv("CITY", "Hail")
COUNTRY = os.getenv("COUNTRY", "Saudi Arabia")
PORT = int(os.getenv("PORT", "10000"))

EXCLUDED = ("tts", "audio", "image", "imagen", "veo", "embedding", "live", "aqa")
AZKAR = [
    "سبحان الله وبحمده، سبحان الله العظيم.",
    "لا إله إلا أنت سبحانك إني كنت من الظالمين.",
    "أستغفر الله العظيم وأتوب إليه.",
    "اللهم صلِّ وسلم على نبينا محمد.",
]

class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")
    def log_message(self, *args):
        pass

threading.Thread(target=lambda: HTTPServer(("0.0.0.0", PORT), Health).serve_forever(), daemon=True).start()

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

cached_model = None
last_prayer = ""
last_zekr = ""

def is_text_model(name: str) -> bool:
    low = name.lower()
    return not any(bad in low for bad in EXCLUDED)

async def ask_gemini(prompt: str) -> str:
    global cached_model
    if not GEMINI_API_KEY:
        return "مفتاح GEMINI_API_KEY غير مضبوط."

    payload = {
        "systemInstruction": {"parts": [{"text": "أنت بوت ديسكورد عربي مرح وخفيف دم اسمك طرمبه. أجب باختصار ووضوح."}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 600},
    }

    last_err = "لا توجد موديلات متاحة"
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            candidates = []
            if cached_model:
                candidates.append(cached_model)

            for ver in ("v1beta", "v1"):
                r = await session.get(f"https://generativelanguage.googleapis.com/{ver}/models?key={GEMINI_API_KEY}")
                if r.status != 200:
                    last_err = f"ListModels {ver} ({r.status}): {(await r.text())[:120]}"
                    continue
                data = await r.json()
                found = [
                    m["name"].replace("models/", "")
                    for m in data.get("models", [])
                    if "generateContent" in m.get("supportedGenerationMethods", [])
                    and is_text_model(m["name"])
                ]
                for pref in ("gemini-2.5-flash", "gemini-2.0-flash", "gemini-flash-latest"):
                    for name in found:
                        if (name == pref or name.startswith(pref)) and (ver, name) not in candidates:
                            candidates.append((ver, name))
                for name in found:
                    if (ver, name) not in candidates:
                        candidates.append((ver, name))
                if candidates:
                    break

            for ver, name in candidates[:5]:
                url = f"https://generativelanguage.googleapis.com/{ver}/models/{name}:generateContent?key={GEMINI_API_KEY}"
                async with session.post(url, json=payload) as r:
                    txt = await r.text()
                    if r.status == 200:
                        cached_model = (ver, name)
                        data = await r.json()
                        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                        ans = "".join(p.get("text", "") for p in parts).strip()
                        return ans or "سمّ، وش بغيت؟"
                    else:
                        last_err = f"{ver}/{name} ({r.status}): {txt.replace(chr(10), ' ')[:140]}"
                        if cached_model == (ver, name):
                            cached_model = None

            return f"تعذر الرد: {last_err}"
    except Exception as e:
        return f"خطأ اتصال ({type(e).__name__}): {str(e)[:120]}"

async def get_times():
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            r = await session.get(f"https://api.aladhan.com/v1/timingsByCity?city={CITY}&country={COUNTRY}&method=4")
            if r.status == 200:
                d = (await r.json())["data"]
                return d["timings"], d["date"]["hijri"]
    except Exception:
        pass
    return None, None

@tasks.loop(minutes=1)
async def scheduler():
    global last_prayer, last_zekr
    now = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3)
    hm, day = now.strftime("%H:%M"), now.strftime("%Y-%m-%d")

    if PRAYER_CHANNEL_ID:
        ch = bot.get_channel(PRAYER_CHANNEL_ID) or await bot.fetch_channel(PRAYER_CHANNEL_ID)
        timings, _ = await get_times()
        if ch and timings:
            for k, ar in [("Fajr", "الفجر"), ("Dhuhr", "الظهر"), ("Asr", "العصر"), ("Maghrib", "المغرب"), ("Isha", "العشاء")]:
                pt = timings.get(k, "")[:5]
                uid = f"{day}_{k}"
                if hm == pt and last_prayer != uid:
                    last_prayer = uid
                    await ch.send(f"🕌 حان الآن موعد أذان **{ar}** حسب توقيت **حائل** ({pt}).")

    if AZKAR_CHANNEL_ID and now.minute == 0 and now.hour % 2 == 0:
        zid = f"{day}_{now.hour}"
        if last_zekr != zid:
            last_zekr = zid
            ch = bot.get_channel(AZKAR_CHANNEL_ID) or await bot.fetch_channel(AZKAR_CHANNEL_ID)
            if ch:
                await ch.send(f"📿 {random.choice(AZKAR)}")

@bot.command(name="صلاة")
async def cmd_prayer(ctx):
    timings, hijri = await get_times()
    if not timings:
        return await ctx.reply("تعذر جلب المواقيت الآن.")
    await ctx.reply(
        f"🕌 **مواقيت حائل ({hijri.get('date', '')} هـ):**\n"
        f"الفجر: `{timings['Fajr']}` | الظهر: `{timings['Dhuhr']}` | العصر: `{timings['Asr']}` | المغرب: `{timings['Maghrib']}` | العشاء: `{timings['Isha']}`"
    )

@bot.command(name="اذكار")
async def cmd_azkar(ctx):
    await ctx.reply(f"📿 {random.choice(AZKAR)}")

@bot.command(name="حذف")
@commands.has_permissions(manage_messages=True)
async def cmd_clear(ctx, n: int = 5):
    deleted = await ctx.channel.purge(limit=max(1, min(n, 100)) + 1)
    m = await ctx.send(f"🗑️ تم حذف {max(0, len(deleted) - 1)} رسالة.")
    await asyncio.sleep(3)
    await m.delete()

@bot.event
async def on_ready():
    if not scheduler.is_running():
        scheduler.start()

@bot.event
async def on_message(msg: discord.Message):
    if msg.author.bot:
        return
    await bot.process_commands(msg)
    if msg.content.startswith("!"):
        return
    if bot.user in msg.mentions or "طرمبه" in msg.content or "طرمبة" in msg.content:
        q = msg.content.replace(f"<@{bot.user.id}>", "").replace(f"<@!{bot.user.id}>", "").strip() or "هلا طرمبه"
        async with msg.channel.typing():
            await msg.reply((await ask_gemini(q))[:1950], mention_author=False)

bot.run(DISCORD_TOKEN)
