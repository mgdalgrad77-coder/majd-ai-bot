import os, re, random, asyncio, datetime, threading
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

def clean_reply(raw: str) -> str:
    txt = (raw or "").strip()
    if not txt:
        return "سمّ، وش بغيت؟"

    m = re.search(r"Selected Output\s*:\s*(.+)", txt, flags=re.IGNORECASE | re.DOTALL)
    if m:
        txt = m.group(1).strip()

    kept_lines = []
    for line in txt.splitlines():
        s = line.strip()
        if not s:
            continue
        low = s.lower()
        if any(k in low for k in (
            "option 1", "option 2", "option 3", "option 4", "option 5",
            "self-correction", "selected output", "friendly, funny",
            "the user is just saying", "too boring", "too stiff"
        )):
            continue
        if not re.search(r"[\u0600-\u06FF]", s) and re.search(r"[A-Za-z]{4,}", s):
            continue
        s = re.sub(r'^["“”\'\s]+|["“”\'\s]+$', "", s).strip()
        if s:
            kept_lines.append(s)

    final_txt = "\n".join(kept_lines).strip() if kept_lines else txt.strip()
    quoted = re.findall(r'["“]([^"”\n]{3,200})["”]', final_txt)
    if quoted and len(final_txt) > 220:
        final_txt = quoted[-1].strip()

    return final_txt or "سمّ، وش بغيت؟"

async def ask_gemini(prompt: str) -> str:
    global cached_model
    if not GEMINI_API_KEY:
        return "مفتاح GEMINI_API_KEY غير مضبوط."

    payload = {
        "systemInstruction": {
            "parts": [{
                "text": (
                    "أنت بوت ديسكورد عربي مرح وخفيف دم اسمك طرمبه. "
                    "اكتب الرد النهائي العربي المباشر فقط في جملة إلى ثلاث جمل، "
                    "ولا تكتب أي شرح أو خيارات أو تفكير أو نص إنجليزي."
                )
            }]
        },
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 400},
    }

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=22)) as session:
            candidates = []
            if cached_model:
                candidates.append(cached_model)

            for ver in ("v1beta", "v1"):
                async with session.get(f"https://generativelanguage.googleapis.com/{ver}/models?key={GEMINI_API_KEY}") as r:
                    if r.status != 200:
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
                        if not name.startswith("gemma") and (ver, name) not in candidates:
                            candidates.append((ver, name))
                    for name in found:
                        if (ver, name) not in candidates:
                            candidates.append((ver, name))
                    if candidates:
                        break

            for ver, name in candidates[:4]:
                url = f"https://generativelanguage.googleapis.com/{ver}/models/{name}:generateContent?key={GEMINI_API_KEY}"
                try:
                    async with session.post(url, json=payload) as r:
                        if r.status == 200:
                            cached_model = (ver, name)
                            data = await r.json()
                            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                            ans = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
                            return clean_reply(ans)
                        if cached_model == (ver, name):
                            cached_model = None
                except asyncio.TimeoutError:
                    if cached_model == (ver, name):
                        cached_model = None
                    continue

            return "حصل ضغط بسيط حالياً، جرب بعد شوي."
    except Exception:
        return "حصل ضغط بسيط حالياً، جرب بعد شوي."

def build_ramadan_text(updated_note: bool = False) -> str:
    now_ksa = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3)
    ramadan_start = datetime.datetime(2027, 2, 8, 0, 0, 0, tzinfo=now_ksa.tzinfo)
    diff = ramadan_start - now_ksa

    if diff.total_seconds() > 0:
        total_seconds = int(diff.total_seconds())
        days = total_seconds // 86400
        hours = (total_seconds % 86400) // 3600
        minutes = (total_seconds % 3600) // 60
        suffix = "\n*(يتحدث تلقائياً كل ساعة)*" if updated_note else "\n*(سيتحدث تلقائياً كل ساعة لمدة 24 ساعة)*"
        return (
            f"🌙 **عدّاد رمضان الحي (1448 هـ - متوقع 8 فبراير 2027):**\n"
            f"باقي **{days} يوم** و **{hours} ساعة** و **{minutes} دقيقة**.{suffix}"
        )
    return "🌙 مبارك عليكم الشهر! حلّ رمضان المبارك."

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

async def live_ramadan_updater(msg: discord.Message):
    for _ in range(24):
        await asyncio.sleep(3600)
        try:
            await msg.edit(content=build_ramadan_text(updated_note=True))
        except Exception:
            break

@bot.command(name="رمضان")
async def cmd_ramadan(ctx):
    msg = await ctx.reply(build_ramadan_text(updated_note=False))
    asyncio.create_task(live_ramadan_updater(msg))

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
