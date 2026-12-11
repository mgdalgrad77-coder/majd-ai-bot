import asyncio
import json
import os
import random
import re
import time
from collections import defaultdict, deque
from typing import Dict, List, Optional, Tuple

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"

if not DISCORD_TOKEN:
    raise RuntimeError("Missing DISCORD_TOKEN environment variable. Please set it in .env or hosting environment.")
if not GEMINI_API_KEY:
    raise RuntimeError("Missing GEMINI_API_KEY environment variable. Please set it in .env or hosting environment.")

ai_client = genai.Client(api_key=GEMINI_API_KEY)

DARK_PRIMARY = 0x1E2028
DARK_ACCENT = 0x5865F2
DARK_SUCCESS = 0x2ECC71
DARK_WARN = 0xF39C12
DARK_DANGER = 0xE74C3C
DARK_RAMADAN = 0x16A085

CHAT_SYSTEM_PROMPT = """أنت "مجد AI"، مساعد ذكي عربي متكامل داخل سيرفر ديسكورد.
- أجب باللغة العربية بأسلوب واضح، ودود، وممتع، وافهم العربية الفصحى واللهجات العربية (مثل الخليجية والمصرية والشامية والمغربية) وتفاعل معها بسلاسة.
- حافظ على سياق المحادثة وقدّم إجابات دقيقة وعملية ومنظمة.
- استخدم أسلوباً احترافياً يشبه تجربة ChatGPT مع الحفاظ على الإيجاز والوضوح المناسب لديسكورد."""

RAMADAN_MESSAGES = [
    "🌙 **مبارك عليكم الشهر!** جعل الله أيامكم بركة وطمأنينة وسكينة، ووفقكم لصيامه وقيامه.",
    "✨ **رسالة رمضانية:** في رمضان تتجدد القلوب وتصفو النفوس؛ كلمة طيبة، وصدقة خفية، وركعة في جوف الليل قد تغيّر الكثير.",
    "🕌 **همسة رمضانية:** لا تجعل رمضان يمر كغيره؛ خذ ورداً ثابتاً من القرآن ولو صفحات قليلة كل يوم، وداوم عليه.",
    "🌟 **تذكير رمضاني:** صلة الرحم وجبر الخواطر من أجمل أبواب الخير في هذا الشهر الفضيل.",
]

RAMADAN_TRIVIA = [
    {
        "q": "ما هي الغزوة التي وقعت في السابع عشر من رمضان في السنة الثانية للهجرة وسمّاها القرآن يوم الفرقان؟",
        "options": ["أ) غزوة أحد", "ب) غزوة بدر الكبرى", "ج) غزوة الخندق", "د) فتح مكة"],
        "answer": "ب",
        "explain": "غزوة بدر الكبرى وقعت في 17 رمضان سنة 2 هـ.",
    },
    {
        "q": "ما اسم الباب الذي يدخل منه الصائمون يوم القيامة في الجنة؟",
        "options": ["أ) باب السلام", "ب) باب الريان", "ج) باب التوبة", "د) باب الصدقة"],
        "answer": "ب",
        "explain": "باب الريان مخصص للصائمين كما ورد في السنة النبوية.",
    },
    {
        "q": "في أي ليلة من ليالي العشر الأواخر يُرجى أن تكون ليلة القدر؟",
        "options": ["أ) الليالي الزوجية فقط", "ب) الليالي الوترية (21، 23، 25، 27، 29)", "ج) أول ليلة من رمضان", "د) ليلة التاسع والعشرين فقط"],
        "answer": "ب",
        "explain": "تُتحرى ليلة القدر في الوتر من العشر الأواخر من رمضان.",
    },
    {
        "q": "ما هو الشهر الهجري الذي يسبق شهر رمضان المبارك؟",
        "options": ["أ) رجب", "ب) شعبان", "ج) شوال", "د) محرم"],
        "answer": "ب",
        "explain": "يأتي شهر شعبان مباشرة قبل شهر رمضان.",
    },
]


def make_embed(
    title: str,
    description: str = "",
    color: int = DARK_PRIMARY,
    footer: str = "مجد AI • MAJD AI",
) -> discord.Embed:
    embed = discord.Embed(title=title, description=description, color=color)
    embed.set_footer(text=footer)
    return embed


async def send_moderation_log(guild: discord.Guild, title: str, description: str, color: int = DARK_WARN) -> None:
    log_channel = discord.utils.get(guild.text_channels, name="سجل-الإدارة")
    if isinstance(log_channel, discord.TextChannel):
        try:
            await log_channel.send(embed=make_embed(title=title, description=description, color=color))
        except discord.Forbidden:
            pass


# ==================== إدارة ذاكرة المحادثات ====================
class ChatMemory:
    def __init__(self, max_turns: int = 12):
        self.max_turns = max_turns
        self._histories: Dict[Tuple[int, int], deque] = defaultdict(lambda: deque(maxlen=self.max_turns * 2))

    def key(self, guild_id: int, user_id: int) -> Tuple[int, int]:
        return (guild_id, user_id)

    def reset(self, guild_id: int, user_id: int) -> None:
        self._histories.pop(self.key(guild_id, user_id), None)

    def append(self, guild_id: int, user_id: int, role: str, text: str) -> None:
        self._histories[self.key(guild_id, user_id)].append({"role": role, "text": text})

    def build_contents(self, guild_id: int, user_id: int, new_prompt: str) -> List[types.Content]:
        hist = list(self._histories[self.key(guild_id, user_id)])
        contents: List[types.Content] = []
        for item in hist:
            contents.append(
                types.Content(
                    role=item["role"],
                    parts=[types.Part.from_text(text=item["text"])],
                )
            )
        contents.append(
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=new_prompt)],
            )
        )
        return contents


chat_memory = ChatMemory(max_turns=12)


async def generate_ai_reply(guild_id: int, user_id: int, prompt: str, system_prompt: str = CHAT_SYSTEM_PROMPT) -> str:
    contents = chat_memory.build_contents(guild_id, user_id, prompt)

    def _call() -> str:
        resp = ai_client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=0.75,
            ),
        )
        return (resp.text or "").strip()

    reply = await asyncio.to_thread(_call)
    if not reply:
        reply = "عذراً، لم أتمكن من صياغة رد واضح الآن. جرّب مرة أخرى."
    chat_memory.append(guild_id, user_id, "user", prompt)
    chat_memory.append(guild_id, user_id, "model", reply[:2000])
    return reply


# ==================== إعداد السيرفر التلقائي ====================
SERVER_BLUEPRINT = [
    {
        "category": "📌 الترحيب والقوانين",
        "text": ["الترحيب", "القوانين", "الإعلانات", "سجل-الإدارة"],
        "voice": [],
    },
    {
        "category": "💬 الدردشة والمجتمع",
        "text": ["شات-عام", "شات-أصدقاء", "الأخبار", "الاقتراحات"],
        "voice": ["ديوانية صوتية 1", "ديوانية صوتية 2"],
    },
    {
        "category": "🎮 رومات الألعاب",
        "text": ["ماينكرافت", "روبلوكس", "فعاليات-وألعاب"],
        "voice": ["روم ماينكرافت 🔊", "روم روبلوكس 🔊", "روم الألعاب الجماعية 🔊"],
    },
    {
        "category": "🌙 قسم رمضان المبارك",
        "text": ["تهاني-رمضان", "أخبار-رمضان", "فعاليات-رمضان", "مسابقات-رمضان"],
        "voice": ["مجلس رمضان الصوتي 🌙"],
    },
]

ROLES_BLUEPRINT = [
    {"name": "مجد AI", "color": discord.Color.blurple(), "hoist": True},
    {"name": "إدارة السيرفر", "color": discord.Color.red(), "hoist": True},
    {"name": "مشرف", "color": discord.Color.orange(), "hoist": True},
    {"name": "لاعب مميز", "color": discord.Color.green(), "hoist": False},
    {"name": "عضو", "color": discord.Color.teal(), "hoist": False},
]


async def setup_guild_environment(guild: discord.Guild) -> Tuple[List[str], List[str]]:
    created_roles: List[str] = []
    created_channels: List[str] = []

    for r_info in ROLES_BLUEPRINT:
        existing = discord.utils.get(guild.roles, name=r_info["name"])
        if existing is None:
            try:
                role = await guild.create_role(
                    name=r_info["name"],
                    color=r_info["color"],
                    hoist=r_info["hoist"],
                    reason="إعداد السيرفر تلقائياً بواسطة مجد AI",
                )
                created_roles.append(role.name)
            except discord.Forbidden:
                pass

    for group in SERVER_BLUEPRINT:
        cat_name = group["category"]
        category = discord.utils.get(guild.categories, name=cat_name)
        if category is None:
            category = await guild.create_category(
                name=cat_name,
                reason="إعداد السيرفر تلقائياً بواسطة مجد AI",
            )
            created_channels.append(f"تصنيف: {category.name}")

        for ch_name in group.get("text", []):
            existing_ch = discord.utils.get(guild.text_channels, name=ch_name)
            if existing_ch is None:
                ch = await guild.create_text_channel(
                    name=ch_name,
                    category=category,
                    reason="إعداد السيرفر تلقائياً بواسطة مجد AI",
                )
                created_channels.append(f"#{ch.name}")

        for vc_name in group.get("voice", []):
            existing_vc = discord.utils.get(guild.voice_channels, name=vc_name)
            if existing_vc is None:
                vc = await guild.create_voice_channel(
                    name=vc_name,
                    category=category,
                    reason="إعداد السيرفر تلقائياً بواسطة مجد AI",
                )
                created_channels.append(f"🔊 {vc.name}")

    return created_roles, created_channels


# ==================== لعبة الكراسي الموسيقية الجماعية ====================
class MusicalChairsView(discord.ui.View):
    def __init__(self, host_id: int, timeout: float = 300.0):
        super().__init__(timeout=timeout)
        self.host_id = host_id
        self.players: List[discord.Member] = []
        self.chairs: int = 0
        self.round_num: int = 0
        self.started: bool = False
        self.finished: bool = False
        self.round_open: bool = False
        self.claimed_players: set[int] = set()
        self.message: Optional[discord.Message] = None

    def _status_embed(self) -> discord.Embed:
        if self.finished:
            winner = self.players[0] if self.players else None
            desc = (
                f"🏆 **البطل الفائز بالكراسي الموسيقية:** {winner.mention}\n"
                "أحسنت! صمدت حتى آخر كرسي في الجولة النهائية."
                if winner
                else "انتهت اللعبة دون فائز."
            )
            return make_embed("🪑 انتهت لعبة الكراسي الموسيقية!", desc, DARK_SUCCESS)

        players_list = "\n".join(f"• {p.mention}" for p in self.players) if self.players else "لا يوجد لاعبون بعد."
        if not self.started:
            desc = (
                "انضم عبر الأزرار بالأسفل! عند بدء اللعبة، في كل جولة يكون هناك **عدد كراسي أقل من عدد اللاعبين**.\n"
                "عندما يضغط المضيف زر **بدء جولة / إيقاف الموسيقى**، على اللاعبين الضغط على **احجز كرسي 🪑** بأسرع وقت؛ "
                "من لم يجد كرسياً يخرج من الجولة حتى يبقى فائز واحد!\n\n"
                f"**المشاركون ({len(self.players)}):**\n{players_list}"
            )
            return make_embed("🪑 لعبة الكراسي الموسيقية الجماعية", desc, DARK_ACCENT)

        claimed_list = (
            "\n".join(f"✅ <@{uid}>" for uid in self.claimed_players)
            if self.claimed_players
            else "لم يحجز أحد بعد."
        )
        round_status = "🎵 **الموسيقى شغالة — استعد!**" if not self.round_open else "🛑 **توقفت الموسيقى! احجز كرسيك الآن!**"
        desc = (
            f"**الجولة:** {self.round_num} | **الكراسي المتاحة:** {self.chairs} | **اللاعبون المتبقون:** {len(self.players)}\n"
            f"الحالة: {round_status}\n\n"
            f"**اللاعبون المتبقون:**\n{players_list}\n\n"
            f"**الحاجزون للكراسي:**\n{claimed_list}"
        )
        return make_embed(f"🪑 الكراسي الموسيقية — الجولة {self.round_num}", desc, DARK_WARN)

    async def refresh_message(self) -> None:
        if self.message:
            try:
                await self.message.edit(embed=self._status_embed(), view=self)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="انضمام للعبة", style=discord.ButtonStyle.success, emoji="➕")
    async def join_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.started or self.finished:
            await interaction.response.send_message("اللعبة بدأت بالفعل أو انتهت.", ephemeral=True)
            return
        member = interaction.user if isinstance(interaction.user, discord.Member) else None
        if not member:
            await interaction.response.send_message("تعذر التحقق من العضو.", ephemeral=True)
            return
        if any(p.id == member.id for p in self.players):
            await interaction.response.send_message("أنت منضم بالفعل إلى اللعبة!", ephemeral=True)
            return
        self.players.append(member)
        await interaction.response.send_message("تم انضمامك إلى لعبة الكراسي الموسيقية! 🎉", ephemeral=True)
        await self.refresh_message()

    @discord.ui.button(label="خروج", style=discord.ButtonStyle.secondary, emoji="🚪")
    async def leave_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.started or self.finished:
            await interaction.response.send_message("لا يمكن الخروج بعد بدء اللعبة.", ephemeral=True)
            return
        self.players = [p for p in self.players if p.id != interaction.user.id]
        await interaction.response.send_message("تم خروجك من قائمة الانتظار.", ephemeral=True)
        await self.refresh_message()

    @discord.ui.button(label="بدء الجولة / إيقاف الموسيقى", style=discord.ButtonStyle.primary, emoji="🎵")
    async def start_round_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host_id:
            await interaction.response.send_message("فقط منشئ اللعبة يمكنه بدء الجولة.", ephemeral=True)
            return
        if self.finished:
            await interaction.response.send_message("اللعبة منتهية بالفعل.", ephemeral=True)
            return
        if not self.started:
            if len(self.players) < 2:
                await interaction.response.send_message("نحتاج لاعبين اثنين على الأقل لبدء اللعبة!", ephemeral=True)
                return
            self.started = True

        if len(self.players) == 1:
            self.finished = True
            self.round_open = False
            await interaction.response.defer()
            await self.refresh_message()
            return

        self.round_num += 1
        self.chairs = max(1, len(self.players) - 1)
        self.claimed_players = set()
        self.round_open = True
        await interaction.response.defer()
        await self.refresh_message()

    @discord.ui.button(label="احجز كرسي", style=discord.ButtonStyle.danger, emoji="🪑")
    async def claim_chair_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.started or self.finished or not self.round_open:
            await interaction.response.send_message("لا توجد جولة حجز مفتوحة الآن.", ephemeral=True)
            return
        uid = interaction.user.id
        if not any(p.id == uid for p in self.players):
            await interaction.response.send_message("أنت لست ضمن اللاعبين المشاركين في هذه الجولة.", ephemeral=True)
            return
        if uid in self.claimed_players:
            await interaction.response.send_message("لقد حجزت كرسياً بالفعل في هذه الجولة!", ephemeral=True)
            return
        if len(self.claimed_players) >= self.chairs:
            await interaction.response.send_message("انتهت الكراسي المتاحة في هذه الجولة! 😬", ephemeral=True)
            return

        self.claimed_players.add(uid)
        await interaction.response.send_message(
            f"حجزت كرسياً! ({len(self.claimed_players)}/{self.chairs})", ephemeral=True
        )

        # إذا امتلأت جميع الكراسي في الجولة، يتم إقصاء من لم يحجز
        if len(self.claimed_players) >= self.chairs:
            self.round_open = False
            eliminated = [p for p in self.players if p.id not in self.claimed_players]
            self.players = [p for p in self.players if p.id in self.claimed_players]
            elim_names = "، ".join(p.mention for p in eliminated) if eliminated else "لا أحد"
            if len(self.players) <= 1:
                self.finished = True
                await self.refresh_message()
                if interaction.channel:
                    winner = self.players[0] if self.players else None
                    msg = (
                        f"🛑 اكتملت الجولة {self.round_num}! تم إقصاء: {elim_names}\n"
                        + (f"🏆 **الفائز النهائي بلعبة الكراسي:** {winner.mention}!" if winner else "")
                    )
                    await interaction.channel.send(embed=make_embed("🏆 نتيجة الكراسي الموسيقية", msg, DARK_SUCCESS))
            else:
                await self.refresh_message()
                if interaction.channel:
                    await interaction.channel.send(
                        embed=make_embed(
                            f"🛑 انتهت الجولة {self.round_num}",
                            f"تم إقصاء: {elim_names}\nالمتبقون: {len(self.players)} لاعبين. اضغط **بدء الجولة** للجولة التالية!",
                            DARK_WARN,
                        )
                    )


# ==================== لعبة المافيا ====================
class MafiaVoteSelect(discord.ui.Select):
    def __init__(self, game_view: "MafiaGameView", voter_id: int):
        self.game_view = game_view
        self.voter_id = voter_id
        options = [
            discord.SelectOption(label=p.display_name[:100], value=str(p.id), description="صوّت لاستبعاد هذا اللاعب")
            for p in game_view.alive_players
            if p.id != voter_id
        ]
        super().__init__(placeholder="اختر لاعباً للتصويت ضده...", min_values=1, max_values=1, options=options[:25])

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.voter_id:
            await interaction.response.send_message("هذه قائمة التصويت الخاصة بك فقط.", ephemeral=True)
            return
        target_id = int(self.values[0])
        self.game_view.votes[self.voter_id] = target_id
        target = self.game_view.get_player(target_id)
        t_name = target.display_name if target else "لاعب"
        await interaction.response.send_message(f"تم تسجيل صوتك ضد **{t_name}** 🗳️", ephemeral=True)
        await self.game_view.check_votes_complete(interaction)


class MafiaVotePanelView(discord.ui.View):
    def __init__(self, game_view: "MafiaGameView", voter_id: int):
        super().__init__(timeout=120.0)
        self.add_item(MafiaVoteSelect(game_view, voter_id))


class MafiaGameView(discord.ui.View):
    def __init__(self, host_id: int, timeout: float = 600.0):
        super().__init__(timeout=timeout)
        self.host_id = host_id
        self.players: List[discord.Member] = []
        self.alive_players: List[discord.Member] = []
        self.roles: Dict[int, str] = {}
        self.started: bool = False
        self.finished: bool = False
        self.phase: str = "lobby"  # lobby | day_vote | ended
        self.day_num: int = 0
        self.votes: Dict[int, int] = {}
        self.message: Optional[discord.Message] = None

    def get_player(self, user_id: int) -> Optional[discord.Member]:
        for p in self.players:
            if p.id == user_id:
                return p
        return None

    def _assign_roles(self) -> None:
        shuffled = self.players.copy()
        random.shuffle(shuffled)
        n = len(shuffled)
        mafia_count = max(1, n // 3)
        for idx, member in enumerate(shuffled):
            if idx < mafia_count:
                self.roles[member.id] = "مافيا 🕵️‍♂️"
            elif idx == mafia_count and n >= 4:
                self.roles[member.id] = "محقق 🔍"
            elif idx == mafia_count + 1 and n >= 5:
                self.roles[member.id] = "طبيب 🩺"
            else:
                self.roles[member.id] = "مواطن 👤"

    def _check_winner(self) -> Optional[str]:
        alive_mafia = [p for p in self.alive_players if self.roles.get(p.id, "").startswith("مافيا")]
        alive_town = [p for p in self.alive_players if not self.roles.get(p.id, "").startswith("مافيا")]
        if not alive_mafia:
            return "🎉 **فاز المواطنون والأبطال!** تم كشف والقضاء على جميع أفراد المافيا."
        if len(alive_mafia) >= len(alive_town):
            return "🕵️‍♂️ **فازت المافيا!** سيطرت المافيا على المدينة."
        return None

    def _embed(self) -> discord.Embed:
        if not self.started:
            roster = "\n".join(f"• {p.mention}" for p in self.players) if self.players else "لا يوجد لاعبون بعد."
            desc = (
                "انضم عبر الأزرار بالأسفل (الحد الأدنى 4 لاعبين).\n"
                "**الأدوار السرية:** مافيا 🕵️‍♂️، محقق 🔍، طبيب 🩺، مواطنون 👤.\n"
                "عند بدء اللعبة يتم إرسال دورك سراً عبر رسالة خاصة (DM)، ثم تبدأ جولات التصويت والقرارات!\n\n"
                f"**اللاعبون المسجلون ({len(self.players)}):**\n{roster}"
            )
            return make_embed("🕵️‍♂️ لعبة المافيا التفاعلية", desc, DARK_ACCENT)

        alive_text = "\n".join(f"• {p.mention}" for p in self.alive_players)
        if self.finished:
            roles_summary = "\n".join(
                f"• {p.mention}: **{self.roles.get(p.id, 'مواطن 👤')}**" for p in self.players
            )
            return make_embed(
                "🏁 انتهت لعبة المافيا!",
                f"{self._check_winner() or 'انتهت الجولة.'}\n\n**كشف الأدوار:**\n{roles_summary}",
                DARK_SUCCESS,
            )

        return make_embed(
            f"🕵️‍♂️ المافيا — اليوم {self.day_num}",
            f"الأصوات المسجلة: **{len(self.votes)} / {len(self.alive_players)}**\n\n"
            f"**اللاعبون الأحياء ({len(self.alive_players)}):**\n{alive_text}",
            DARK_WARN,
        )

    async def refresh(self) -> None:
        if self.message:
            try:
                await self.message.edit(embed=self._embed(), view=self)
            except discord.HTTPException:
                pass

    async def check_votes_complete(self, interaction: discord.Interaction) -> None:
        if len(self.votes) < len(self.alive_players):
            await self.refresh()
            return

        tally: Dict[int, int] = defaultdict(int)
        for target_id in self.votes.values():
            tally[target_id] += 1

        max_votes = max(tally.values()) if tally else 0
        top_targets = [uid for uid, cnt in tally.items() if cnt == max_votes]

        result_lines = [f"📊 **نتائج التصويت في اليوم {self.day_num}:**"]
        if len(top_targets) == 1:
            eliminated_id = top_targets[0]
            eliminated_member = self.get_player(eliminated_id)
            eliminated_role = self.roles.get(eliminated_id, "مواطن 👤")
            self.alive_players = [p for p in self.alive_players if p.id != eliminated_id]
            e_mention = eliminated_member.mention if eliminated_member else f"<@{eliminated_id}>"
            result_lines.append(f"⚖️ تم استبعاد {e_mention} (الدور كان: **{eliminated_role}**).")
        else:
            result_lines.append("⚖️ تعادل في الأصوات! لم يتم استبعاد أحد اليوم.")

        # محاكاة ليل سريع: المافيا تستبعد لاعباً إذا لم تنتهِ اللعبة
        win_msg = self._check_winner()
        if not win_msg and self.alive_players:
            mafia_alive = [p for p in self.alive_players if self.roles.get(p.id, "").startswith("مافيا")]
            non_mafia = [p for p in self.alive_players if not self.roles.get(p.id, "").startswith("مافيا")]
            doctor_alive = any(self.roles.get(p.id, "").startswith("طبيب") for p in self.alive_players)
            if mafia_alive and non_mafia:
                night_victim = random.choice(non_mafia)
                saved = doctor_alive and (random.random() < 0.35)
                if saved:
                    result_lines.append(f"🌙 في الليل حاولت المافيا استهداف {night_victim.mention} لكن **الطبيب 🩺** أنقذه!")
                else:
                    self.alive_players = [p for p in self.alive_players if p.id != night_victim.id]
                    result_lines.append(f"🌙 في الليل سقط {night_victim.mention} ضحية لهجوم المافيا.")
            win_msg = self._check_winner()

        self.votes.clear()
        if win_msg:
            self.finished = True
            await self.refresh()
            if interaction.channel:
                await interaction.channel.send(embed=make_embed("🏆 نهاية لعبة المافيا", win_msg, DARK_SUCCESS))
        else:
            self.day_num += 1
            await self.refresh()
            if interaction.channel:
                await interaction.channel.send(
                    embed=make_embed(
                        f"☀️ ملخص الجولة وبداية اليوم {self.day_num}",
                        "\n".join(result_lines) + "\n\nاضغط **تصويت 🗳️** للمشاركة في تصويت اليوم الجديد.",
                        DARK_ACCENT,
                    )
                )

    @discord.ui.button(label="انضمام للمافيا", style=discord.ButtonStyle.success, emoji="➕")
    async def join_mafia(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.started or self.finished:
            await interaction.response.send_message("اللعبة بدأت بالفعل.", ephemeral=True)
            return
        member = interaction.user if isinstance(interaction.user, discord.Member) else None
        if not member:
            await interaction.response.send_message("تعذر التحقق من العضو.", ephemeral=True)
            return
        if any(p.id == member.id for p in self.players):
            await interaction.response.send_message("أنت مسجل بالفعل في لعبة المافيا.", ephemeral=True)
            return
        self.players.append(member)
        await interaction.response.send_message("تم تسجيلك في لعبة المافيا! 🕵️‍♂️", ephemeral=True)
        await self.refresh()

    @discord.ui.button(label="بدء اللعبة وتوزيع الأدوار", style=discord.ButtonStyle.primary, emoji="🎭")
    async def start_mafia(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.host_id:
            await interaction.response.send_message("فقط منشئ اللعبة يمكنه بدءها.", ephemeral=True)
            return
        if self.started:
            await interaction.response.send_message("اللعبة بدأت بالفعل.", ephemeral=True)
            return
        if len(self.players) < 4:
            await interaction.response.send_message("تحتاج إلى 4 لاعبين على الأقل لبدء لعبة المافيا.", ephemeral=True)
            return

        self.started = True
        self.alive_players = self.players.copy()
        self.day_num = 1
        self.phase = "day_vote"
        self._assign_roles()

        dm_failures = []
        for p in self.players:
            role = self.roles.get(p.id, "مواطن 👤")
            try:
                await p.send(
                    embed=make_embed(
                        "🎭 دورك السري في لعبة المافيا",
                        f"دورك هو: **{role}**\nحافظ على سرك ولا تكشفه بسهولة أثناء النقاش والتصويت!",
                        DARK_DANGER if role.startswith("مافيا") else DARK_SUCCESS,
                    )
                )
            except discord.Forbidden:
                dm_failures.append(p.mention)

        await interaction.response.defer()
        await self.refresh()
        if interaction.channel and dm_failures:
            await interaction.channel.send(
                f"⚠️ لم أتمكن من إرسال الرسالة الخاصة لـ: {', '.join(dm_failures)} (تأكد من فتح الرسائل الخاصة من أعضاء السيرفر)."
            )

    @discord.ui.button(label="تصويت", style=discord.ButtonStyle.danger, emoji="🗳️")
    async def vote_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.started or self.finished:
            await interaction.response.send_message("التصويت متاح فقط أثناء جولات اللعبة النشطة.", ephemeral=True)
            return
        if not any(p.id == interaction.user.id for p in self.alive_players):
            await interaction.response.send_message("فقط اللاعبون الأحياء يمكنهم التصويت.", ephemeral=True)
            return
        panel = MafiaVotePanelView(self, interaction.user.id)
        await interaction.response.send_message("اختر اللاعب الذي تصوّت لاستبعاده:", view=panel, ephemeral=True)


# ==================== مسابقات وفعاليات رمضانية ====================
class RamadanQuizView(discord.ui.View):
    def __init__(self, q_data: dict, timeout: float = 120.0):
        super().__init__(timeout=timeout)
        self.q_data = q_data
        self.answered_users: set[int] = set()

    async def _check_choice(self, interaction: discord.Interaction, choice: str):
        uid = interaction.user.id
        if uid in self.answered_users:
            await interaction.response.send_message("لقد أجبت على هذا السؤال بالفعل!", ephemeral=True)
            return
        self.answered_users.add(uid)
        correct = self.q_data["answer"]
        if choice == correct:
            await interaction.response.send_message(
                f"🎉 **إجابة صحيحة!** {self.q_data['explain']}", ephemeral=False
            )
        else:
            await interaction.response.send_message(
                f"❌ إجابة غير صحيحة. الإجابة الصحيحة هي **({correct})** — {self.q_data['explain']}",
                ephemeral=True,
            )

    @discord.ui.button(label="أ", style=discord.ButtonStyle.secondary)
    async def opt_a(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._check_choice(interaction, "أ")

    @discord.ui.button(label="ب", style=discord.ButtonStyle.secondary)
    async def opt_b(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._check_choice(interaction, "ب")

    @discord.ui.button(label="ج", style=discord.ButtonStyle.secondary)
    async def opt_c(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._check_choice(interaction, "ج")

    @discord.ui.button(label="د", style=discord.ButtonStyle.secondary)
    async def opt_d(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._check_choice(interaction, "د")


# ==================== إعداد البوت والأحداث ====================
class MajdAIBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.guilds = True
        super().__init__(command_prefix="!", intents=intents)
        self.spam_tracker: Dict[int, deque] = defaultdict(lambda: deque(maxlen=6))
        self.warnings: Dict[Tuple[int, int], int] = defaultdict(int)

    async def setup_hook(self):
        await self.tree.sync()


bot = MajdAIBot()


@bot.event
async def on_ready():
    print(f"مجد AI متصل الآن باسم {bot.user} (ID: {bot.user.id}) باستخدام النموذج {GEMINI_MODEL}")


@bot.event
async def on_member_join(member: discord.Member):
    guild = member.guild
    welcome_ch = discord.utils.get(guild.text_channels, name="الترحيب")
    member_role = discord.utils.get(guild.roles, name="عضو")
    if member_role:
        try:
            await member.add_roles(member_role, reason="ترحيب تلقائي من مجد AI")
        except discord.Forbidden:
            pass

    if isinstance(welcome_ch, discord.TextChannel):
        embed = make_embed(
            "🎉 أهلاً بك في السيرفر!",
            f"مرحباً {member.mention} في **{guild.name}**!\n"
            "نتمنى لك أوقاتاً ممتعة في رومات الألعاب، الدردشة، والفعاليات الرمضانية.",
            DARK_SUCCESS,
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        try:
            await welcome_ch.send(embed=embed)
        except discord.Forbidden:
            pass

    await send_moderation_log(
        guild,
        "📥 عضو جديد انضم",
        f"العضو: {member.mention} (`{member.id}`)",
        DARK_ACCENT,
    )


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return

    # حماية بسيطة من السبام (5 رسائل خلال 6 ثوانٍ)
    member = message.author if isinstance(message.author, discord.Member) else None
    if member and not member.guild_permissions.manage_messages:
        now = time.monotonic()
        dq = bot.spam_tracker[member.id]
        dq.append(now)
        if len(dq) >= 5 and (now - dq[0]) <= 6.0:
            dq.clear()
            try:
                await message.delete()
                await member.timeout(discord.utils.utcnow() + discord.timedelta(minutes=2), reason="حماية من السبام — مجد AI")
                await message.channel.send(
                    f"⚠️ {member.mention} تم إعطاؤك تهدئة مؤقتة لدقيقتين بسبب إرسال رسائل متتالية بسرعة.",
                    delete_after=10,
                )
                await send_moderation_log(
                    message.guild,
                    "🛡️ رصد سبام وتطبيق تهدئة",
                    f"العضو: {member.mention} في <#{message.channel.id}>",
                    DARK_WARN,
                )
            except discord.Forbidden:
                pass
            return

    # رد ذكي عند منشن البوت مباشرة
    if bot.user and bot.user in message.mentions:
        clean_prompt = re.sub(rf"<@!?{bot.user.id}>", "", message.content).strip()
        if not clean_prompt:
            await message.reply(
                embed=make_embed(
                    "👋 أهلاً بك مع مجد AI",
                    "اكتب سؤالك بعد المنشن أو استخدم `/chat` للمحادثة، و`/setup` لإعداد السيرفر، و`/chairs` أو `/mafia` للألعاب!",
                    DARK_ACCENT,
                )
            )
            return
        async with message.channel.typing():
            try:
                reply = await generate_ai_reply(message.guild.id, message.author.id, clean_prompt)
                for chunk in [reply[i : i + 1900] for i in range(0, len(reply), 1900)]:
                    await message.reply(chunk)
            except Exception as exc:
                await message.reply(f"❌ حدث خطأ أثناء التواصل مع الذكاء الاصطناعي: `{exc}`")

    await bot.process_commands(message)


# ==================== أوامر إعداد السيرفر ====================
@bot.tree.command(name="setup", description="إعداد رومات وتصنيفات ورتب السيرفر تلقائياً بواسطة مجد AI")
@app_commands.checks.has_permissions(administrator=True)
async def slash_setup(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message("هذا الأمر يعمل داخل السيرفر فقط.", ephemeral=True)
        return

    await interaction.response.defer(thinking=True)
    try:
        roles, channels = await setup_guild_environment(interaction.guild)
        summary = (
            f"✅ **تم إعداد السيرفر بنجاح!**\n\n"
            f"**الرتب المضافة ({len(roles)}):** {', '.join(roles) if roles else 'موجودة مسبقاً'}\n\n"
            f"**القنوات والتصنيفات المضافة ({len(channels)}):**\n"
            + ("\n".join(f"• {c}" for c in channels[:30]) if channels else "جميع القنوات موجودة مسبقاً")
        )
        await interaction.followup.send(embed=make_embed("⚙️ إعداد السيرفر — مجد AI", summary, DARK_SUCCESS))
        await send_moderation_log(
            interaction.guild,
            "⚙️ تشغيل أمر /setup",
            f"بواسطة: {interaction.user.mention}\nتم إنشاء {len(channels)} عنصر قنوات/تصنيفات و {len(roles)} رتبة.",
            DARK_ACCENT,
        )
    except discord.Forbidden:
        await interaction.followup.send(
            "❌ أحتاج إلى صلاحية **Administrator** أو **Manage Channels + Manage Roles** لإعداد السيرفر تلقائياً.",
            ephemeral=True,
        )
    except Exception as exc:
        await interaction.followup.send(f"❌ حدث خطأ أثناء إعداد السيرفر: `{exc}`", ephemeral=True)


# ==================== أوامر الذكاء الاصطناعي ====================
@bot.tree.command(name="chat", description="تحدث مع مجد AI بالعربية أو اللهجات مع حفظ سياق المحادثة")
@app_commands.describe(رسالة="اكتب سؤالك أو رسالتك لمجد AI")
async def slash_chat(interaction: discord.Interaction, رسالة: str):
    guild_id = interaction.guild.id if interaction.guild else 0
    await interaction.response.defer(thinking=True)
    try:
        reply = await generate_ai_reply(guild_id, interaction.user.id, رسالة)
        first_part = reply[:1950]
        await interaction.followup.send(
            embed=make_embed("🤖 مجد AI", first_part, DARK_ACCENT)
        )
        for idx in range(1950, len(reply), 1950):
            await interaction.followup.send(reply[idx : idx + 1950])
    except Exception as exc:
        await interaction.followup.send(f"❌ تعذر الحصول على رد الآن: `{exc}`", ephemeral=True)


@bot.tree.command(name="reset", description="بدء محادثة جديدة ومسح سياق المحادثة السابقة مع مجد AI")
async def slash_reset(interaction: discord.Interaction):
    guild_id = interaction.guild.id if interaction.guild else 0
    chat_memory.reset(guild_id, interaction.user.id)
    await interaction.response.send_message(
        embed=make_embed("🔄 محادثة جديدة", "تم مسح سياق المحادثة السابقة. يمكنك البدء بموضوع جديد الآن!", DARK_SUCCESS),
        ephemeral=True,
    )


# ==================== أوامر الإدارة ====================
@bot.tree.command(name="warn", description="إرسال تحذير رسمي لعضو وتسجيله في سجل الإدارة")
@app_commands.checks.has_permissions(moderate_members=True)
@app_commands.describe(عضو="العضو المراد تحذيره", السبب="سبب التحذير")
async def slash_warn(interaction: discord.Interaction, عضو: discord.Member, السبب: str = "مخالفة قوانين السيرفر"):
    if not interaction.guild:
        return
    count = bot.warnings[(interaction.guild.id, عضو.id)] + 1
    bot.warnings[(interaction.guild.id, عضو.id)] = count
    await interaction.response.send_message(
        embed=make_embed(
            "⚠️ تحذير إداري",
            f"تم تحذير {عضو.mention}\n**السبب:** {السبب}\n**إجمالي التحذيرات:** {count}",
            DARK_WARN,
        )
    )
    await send_moderation_log(
        interaction.guild,
        "⚠️ تسجيل تحذير",
        f"العضو: {عضو.mention}\nالمشرف: {interaction.user.mention}\nالسبب: {السبب}\nالعدد: {count}",
        DARK_WARN,
    )


@bot.tree.command(name="kick", description="طرد عضو من السيرفر")
@app_commands.checks.has_permissions(kick_members=True)
@app_commands.describe(عضو="العضو المراد طرده", السبب="سبب الطرد")
async def slash_kick(interaction: discord.Interaction, عضو: discord.Member, السبب: str = "مخالفة القوانين"):
    if not interaction.guild:
        return
    try:
        await عضو.kick(reason=السبب)
        await interaction.response.send_message(
            embed=make_embed("👢 تم طرد العضو", f"العضو: **{عضو}**\nالسبب: {السبب}", DARK_WARN)
        )
        await send_moderation_log(
            interaction.guild,
            "👢 طرد عضو",
            f"العضو: {عضو} (`{عضو.id}`)\nبواسطة: {interaction.user.mention}\nالسبب: {السبب}",
            DARK_WARN,
        )
    except discord.Forbidden:
        await interaction.response.send_message("❌ لا أملك صلاحية لطرد هذا العضو أو رتبته أعلى من رتبتي.", ephemeral=True)


@bot.tree.command(name="ban", description="حظر عضو من السيرفر")
@app_commands.checks.has_permissions(ban_members=True)
@app_commands.describe(عضو="العضو المراد حظره", السبب="سبب الحظر")
async def slash_ban(interaction: discord.Interaction, عضو: discord.Member, السبب: str = "مخالفة جسيمة"):
    if not interaction.guild:
        return
    try:
        await عضو.ban(reason=السبب)
        await interaction.response.send_message(
            embed=make_embed("🔨 تم حظر العضو", f"العضو: **{عضو}**\nالسبب: {السبب}", DARK_DANGER)
        )
        await send_moderation_log(
            interaction.guild,
            "🔨 حظر عضو",
            f"العضو: {عضو} (`{عضو.id}`)\nبواسطة: {interaction.user.mention}\nالسبب: {السبب}",
            DARK_DANGER,
        )
    except discord.Forbidden:
        await interaction.response.send_message("❌ لا أملك صلاحية لحظر هذا العضو أو رتبته أعلى من رتبتي.", ephemeral=True)


# ==================== أوامر الألعاب ====================
@bot.tree.command(name="chairs", description="بدء لعبة الكراسي الموسيقية الجماعية عبر الأزرار")
async def slash_chairs(interaction: discord.Interaction):
    view = MusicalChairsView(host_id=interaction.user.id)
    await interaction.response.send_message(embed=view._status_embed(), view=view)
    view.message = await interaction.original_response()


@bot.tree.command(name="mafia", description="بدء لعبة المافيا التفاعلية بأدوار سرية وتصويت")
async def slash_mafia(interaction: discord.Interaction):
    view = MafiaGameView(host_id=interaction.user.id)
    await interaction.response.send_message(embed=view._embed(), view=view)
    view.message = await interaction.original_response()


# ==================== أوامر رمضان ====================
@bot.tree.command(name="ramadan", description="إرسال رسالة أو فزورة أو فعالية رمضانية تفاعلية")
@app_commands.describe(النوع="اختر نوع المحتوى الرمضاني")
@app_commands.choices(
    النوع=[
        app_commands.Choice(name="رسالة وتهنئة رمضانية", value="message"),
        app_commands.Choice(name="مسابقة وفزورة رمضانية", value="quiz"),
        app_commands.Choice(name="فكرة فعالية رمضانية للسيرفر", value="event"),
    ]
)
async def slash_ramadan(interaction: discord.Interaction, النوع: str = "quiz"):
    if النوع == "message":
        msg = random.choice(RAMADAN_MESSAGES)
        await interaction.response.send_message(embed=make_embed("🌙 رسائل رمضان المبارك", msg, DARK_RAMADAN))
        return

    if النوع == "quiz":
        q = random.choice(RAMADAN_TRIVIA)
        desc = f"**{q['q']}**\n\n" + "\n".join(q["options"])
        view = RamadanQuizView(q)
        await interaction.response.send_message(embed=make_embed("🕌 مسابقة رمضان التفاعلية", desc, DARK_RAMADAN), view=view)
        return

    await interaction.response.defer(thinking=True)
    guild_id = interaction.guild.id if interaction.guild else 0
    idea = await generate_ai_reply(
        guild_id,
        interaction.user.id,
        "اقترح فعالية رمضانية ممتعة ومبتكرة ومناسبة لسيرفر ديسكورد عربي يتضمن رومات ألعاب ودردشة، مع خطوات بسيطة لتنفيذها.",
    )
    await interaction.followup.send(embed=make_embed("✨ فعالية رمضانية مقترحة", idea[:1950], DARK_RAMADAN))


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        msg = "❌ ليس لديك الصلاحيات الإدارية المطلوبة لاستخدام هذا الأمر."
    else:
        msg = f"❌ حدث خطأ أثناء تنفيذ الأمر: `{error}`"
    if interaction.response.is_done():
        await interaction.followup.send(msg, ephemeral=True)
    else:
        await interaction.response.send_message(msg, ephemeral=True)


if __name__ == "__main__":
    bot.run(DISCORD_TOKEN)
