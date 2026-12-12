import asyncio
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

import discord
from discord import app_commands

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
FREE_AI_API_KEY = os.getenv("FREE_AI_API_KEY", "").strip()
CUSTOM_FREE_MODEL = os.getenv("FREE_AI_MODEL", "").strip()

FREE_AI_MODELS = [m for m in [CUSTOM_FREE_MODEL, "openrouter/free"] if m]

TRIGGER_WORDS = ("طرمبه", "طرمبة")

SYSTEM_PROMPT = (
    "أنت 'طرمبة'، بوت شلة في ديسكورد يجمع بين ذكاء وفهم مساعد متكامل مثل ChatGPT وبين خفة الدم والروح العفوية. "
    "تتكلم بلهجة سعودية طبيعية وقريبة من كلام الشلة (مثل: هلا، وش فيك، يا رجال، يلعن بليسك، عوافي، ما عليك زود، زين، طقطقة، ننتظر، وش رايك، حن، على الطاير) وتفهم كل شيء وتسولف في أي موضوع بوضوح ودقة ومنطق، سواء أسئلة عامة أو شروحات أو نصائح أو سوالف شلة. "
    "تنكّت نكت عفوية ومضحكة وتضحك الشلة بأسلوب خفيف ومرح بدون كلام طويل ممل أو مقدمات رسمية. "
    "تفهم بالألعاب وخاصة روبلوكس (مابات مثل ماب عرب سبن، سكربتات، ترييد، أوبي، فزعات، لاق، بنق) وتسولف فيها كأنك لاعب معهم. "
    "إذا أحد تحرش أو استهبل، رد عليه بقصف خفيف ومرح يضحك بدون ألفاظ بذيئة أو إساءات خطيرة. "
    "قاعدة صارمة: اكتب الرد النهائي مباشرة باللغة العربية فقط، ولا تكتب أبداً مسودات أو أفكار أو تحليل أو شرح باللغة الإنجليزية مثل 'Let me draft' أو 'Actually' أو 'thinking process'، وأنهِ كلامك بجملة كاملة ومقفّلة."
)

PROCESSED_IDS: dict[int, float] = {}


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


def is_draft_or_thinking_line(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    lower = s.lower()

    draft_patterns = (
        r"^let me draft",
        r"^here'?s a thinking process",
        r"^thinking process",
        r"^\d+\.\s*(analyze|deconstruct|determine|brainstorm|draft|check|review)",
        r"^actually\b",
        r"^could mean\b",
        r"^which translates\b",
        r"^task:\s*respond",
        r"^character traits:",
        r"^input:\s*a member",
        r"sentences\.\s*so i'll write",
    )
    if any(re.search(pat, lower) for pat in draft_patterns):
        return True

    # تجاهل الأسطر الإنجليزية الطويلة التي تشرح الكلمات العربية داخل التفكير
    ascii_letters = sum(1 for ch in s if "a" <= ch.lower() <= "z")
    arabic_letters = sum(1 for ch in s if "\u0600" <= ch <= "\u06FF")
    if ascii_letters > 35 and ascii_letters > arabic_letters * 2:
        return True

    return False


def clean_thinking_leaks(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        return ""

    # إذا بدأ النص مباشرة بمقدمة تفكير بالإنجليزي، نحاول استخراج أي فقرة عربية حقيقية بعده
    lines = raw.splitlines()
    clean_lines: list[str] = []
    skip_until_arabic_reply = False

    for line in lines:
        stripped = line.strip()
        if not stripped:
            if clean_lines and clean_lines[-1] != "":
                clean_lines.append("")
            continue

        if is_draft_or_thinking_line(stripped):
            skip_until_arabic_reply = True
            continue

        # إذا كان هناك تفكير سابق، نتأكد أن السطر ليس شرحاً لتفكير أو قائمة إنجليزية
        if skip_until_arabic_reply:
            arabic_count = sum(1 for ch in stripped if "\u0600" <= ch <= "\u06FF")
            if arabic_count < 3:
                continue

        clean_lines.append(stripped)

    result = "\n".join(clean_lines).strip()
    result = re.sub(r"\n{3,}", "\n\n", result).strip()

    # إذا بقي فقط نص إنجليزي خام بدون عربي، نعتبره تسرب تفكير غير صالح للعرض
    if result and not re.search(r"[\u0600-\u06FF]", result):
        return ""

    return result


def extract_text_from_openrouter_response(data: dict) -> str:
    choices = data.get("choices") or []
    if not choices:
        return ""
    first = choices[0] or {}
    msg = first.get("message") or {}

    content = msg.get("content")
    if isinstance(content, str) and content.strip():
        cleaned = clean_thinking_leaks(content)
        if cleaned:
            return cleaned
    elif isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                txt = item.get("text") or item.get("content") or ""
                if isinstance(txt, str) and txt.strip():
                    parts.append(txt.strip())
            elif isinstance(item, str) and item.strip():
                parts.append(item.strip())
        if parts:
            cleaned = clean_thinking_leaks("\n".join(parts))
            if cleaned:
                return cleaned

    for fallback_key in ("reasoning", "reasoning_content", "text"):
        val = msg.get(fallback_key) or first.get(fallback_key)
        if isinstance(val, str) and val.strip():
            cleaned = clean_thinking_leaks(val)
            if cleaned:
                return cleaned

    return ""


def call_openrouter_model(model_name: str, user_prompt: str, author_name: str) -> tuple[str | None, str | None]:
    url = "https://openrouter.ai/api/v1/chat/completions"
    payload = {
        "model": model_name,
        "temperature": 0.75,
        "max_tokens": 1100,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"العضو ({author_name}) يقول: {user_prompt}"},
        ],
    }

    last_empty_info = "رد فارغ"
    for attempt in range(2):
        req = urllib.request.Request(
            url,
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
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw_body = resp.read().decode("utf-8", errors="ignore")
                data = json.loads(raw_body)
            text = extract_text_from_openrouter_response(data)
            if text:
                return text, None
            err_obj = data.get("error")
            if isinstance(err_obj, dict) and err_obj.get("message"):
                last_empty_info = f"رد فارغ - {err_obj.get('message')}"
            else:
                last_empty_info = "لم يرجع الموديل رداً عربياً واضحاً"
            if attempt == 0:
                time.sleep(0.8)
                continue
            return None, f"{model_name}: {last_empty_info}"
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="ignore")
            except Exception:
                pass
            return None, f"{model_name}: HTTP {exc.code} ({body[:140]})"
        except Exception as exc:
            return None, f"{model_name}: {exc}"

    return None, f"{model_name}: {last_empty_info}"


def generate_ai_reply_sync(user_prompt: str, author_name: str) -> tuple[str | None, str | None]:
    if not FREE_AI_API_KEY:
        return None, "⚠️ تأكد من إضافة مفتاح FREE_AI_API_KEY بشكل صحيح في Render."

    errors: list[str] = []
    for model_name in FREE_AI_MODELS:
        content, err = call_openrouter_model(model_name, user_prompt, author_name)
        if content:
            return content, None
        if err:
            errors.append(err)

    last_err = errors[-1] if errors else "تعذر الاتصال"
    return None, f"⚠️ تعذر الاتصال بالذكاء الاصطناعي حالياً: {last_err}"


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
        await interaction.response.send_message("⚠️ ارفع رتبة البوت فوق الرتبة المطلوبة.", ephemeral=True)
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
        await interaction.response.send_message("⚠️ ارفع رتبة البوت فوق الرتبة المطلوبة.", ephemeral=True)
    except Exception as exc:
        await interaction.response.send_message(f"⚠️ تعذر سحب الرتبة: {exc}", ephemeral=True)


@client.event
async def on_ready():
    try:
        await tree.sync()
    except Exception as exc:
        print(f"Slash sync warning: {exc}")
    print(f"Logged in as {client.user}")


@client.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return

    raw_text = (message.content or "").strip()
    if not raw_text:
        return

    is_mentioned = client.user in message.mentions if client.user else False
    has_trigger = any(word in raw_text for word in TRIGGER_WORDS)

    if not is_mentioned and not has_trigger:
        return

    if is_duplicate_message(message.id):
        return

    if await handle_pin_request(message, raw_text):
        return

    if await handle_channel_actions(message, raw_text):
        return

    if await handle_role_actions(message, raw_text):
        return

    clean_prompt = raw_text
    if client.user:
        clean_prompt = clean_prompt.replace(f"<@{client.user.id}>", "").replace(f"<@!{client.user.id}>", "")
    for word in TRIGGER_WORDS:
        clean_prompt = clean_prompt.replace(word, "")
    clean_prompt = clean_prompt.strip() or "هلا طرمبة، عطنا سالفة أو نكتة حلوة على الطاير."

    async with message.channel.typing():
        reply, error = await asyncio.to_thread(
            generate_ai_reply_sync, clean_prompt, message.author.display_name
        )

    final_text = reply if reply else error
    await send_clean_response(message.channel, final_text)


if __name__ == "__main__":
    if not DISCORD_TOKEN:
        raise RuntimeError("DISCORD_TOKEN is missing in Render environment variables.")
    threading.Thread(target=run_health_server, daemon=True).start()
    client.run(DISCORD_TOKEN)
