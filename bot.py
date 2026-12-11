import os
import discord
from discord.ext import commands
from google import genai

DISCORD_TOKEN = os.environ["DISCORD_TOKEN"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

client = genai.Client(api_key=GEMINI_API_KEY)

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    print(f"تم تشغيل بوت مجد AI بنجاح باسم: {bot.user}")

@bot.event
async def on_message(message):
    if message.author == bot.user:
        return

    if bot.user.mentioned_in(message) or message.content.startswith("!مجد "):
        prompt = message.content.replace(f"<@{bot.user.id}>", "").replace("!مجد", "").strip()
        if not prompt:
            await message.reply("هلا بك، أنا مجد AI! اكتب سؤالك أو طلبك بعدي.")
            return

        async with message.channel.typing():
            try:
                response = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=f"أنت مساعد ذكي مفيد ولطيف اسمك مجد AI. أجب بالعربية بوضوح: {prompt}",
                )
                reply_text = response.text or "لم أتمكن من توليد رد حالياً."
                for i in range(0, len(reply_text), 1900):
                    await message.reply(reply_text[i:i+1900])
            except Exception as e:
                await message.reply(f"حصل خطأ أثناء الاتصال بـ Gemini: {e}")

    await bot.process_commands(message)

bot.run(DISCORD_TOKEN)
