import discord
from discord import app_commands, ui
from discord.ext import commands
from datetime import datetime, timedelta
import asyncio
import re
import io
import data_manager
import i18n

def is_developer(interaction: discord.Interaction) -> bool:
    return interaction.user.id in data_manager.DEVELOPER_IDS

def is_setup_authorized(interaction: discord.Interaction) -> bool:
    if is_developer(interaction):
        return True
    if isinstance(interaction.user, discord.Member):
        if interaction.user.guild_permissions.administrator:
            return True
    return False

def build_config_embed(guild: discord.Guild) -> discord.Embed:
    s = data_manager.get_server_settings(guild.id)
    lang = s["language"]
    curr = s.get("currency", "EUR")
    curr_sym = data_manager.SUPPORTED_CURRENCIES.get(curr, ("€", 2, "after"))[0]
    na = i18n.t(lang, "not_configured")

    def fmt_role(rid):
        if not rid: return f"`{na}`"
        r = guild.get_role(int(rid))
        return r.mention if r else f"`Deleted ({rid})`"

    def fmt_chan(cid):
        if not cid: return f"`{na}`"
        ch = guild.get_channel(int(cid))
        return ch.mention if ch else f"`Deleted ({cid})`"

    embed = discord.Embed(
        title=i18n.t(lang, "setup_title", bot_name=data_manager.BOT_NAME),
        description=i18n.t(lang, "setup_desc"),
        color=discord.Color.blurple()
    )
    embed.add_field(
        name="🌐 Language, Currency & Roles",
        value=(
            f"**Language:** {i18n.SUPPORTED_LANGUAGES.get(lang, lang)} | **Currency:** `{curr} ({curr_sym})`\n"
            f"**Team Role:** {fmt_role(s['team_role_id'])}\n"
            f"**Guest Role:** {fmt_role(s['guest_role_id'])} ({s['guest_default_days']}d)\n"
            f"**Observer Role:** {fmt_role(s['observer_role_id'])}"
        ),
        inline=False
    )
    embed.add_field(
        name="📂 Channels & Categories",
        value=(
            f"**Training Channel:** {fmt_chan(s['training_channel_id'])}\n"
            f"**Tournament Category:** {fmt_chan(s['tournament_category_id'])}\n"
            f"**Report Channel:** {fmt_chan(s['report_channel_id'])}"
        ),
        inline=False
    )
    embed.add_field(
        name="🗳️ Voting & Elections",
        value=(
            f"**Captain Election:** max. `+{s['captain_max_for']}` / `-{s['captain_max_against']}` (Default `{s['captain_default_hours']}h`)\n"
            f"**Admission Majority:** `{s['aufnahme_majority']}%` | **Votekick Majority:** `{s['votekick_majority']}%`\n"
            f"**Min. Participation (Quorum):** `{s['decision_quorum']}%` (Default `{s['decision_default_hours']}h`)"
        ),
        inline=False
    )
    sheet_status = "✅ Linked" if s.get("google_sheet_url") else f"`{na}`"
    embed.add_field(
        name="⏱️ Deadlines & Logistics",
        value=(
            f"**Training Deadline:** `{s['training_deadline_hours']}h` before (Reminder: `{s['training_reminder_hours']}h` before DL)\n"
            f"**Tournament Default Deadline:** `{s['tournament_deadline_hours']}h` before\n"
            f"**Auto-Carpool Seats:** `{s['default_car_seats']}` per car | **Google Sheet:** {sheet_status}"
        ),
        inline=False
    )
    return embed


# =====================================================================
# VERSTECKTES DEVELOPER-PANEL (NUR ÜBER DEN UNSICHTBAREN "·"-BUTTON)
# =====================================================================

class DevBanModal(ui.Modal, title="[Dev] Global User Ban / Unban"):
    user_id = ui.TextInput(label="Discord User ID", required=True, max_length=25)
    action = ui.TextInput(label="Action ('ban' or 'unban')", default="ban", required=True, max_length=10)
    hours = ui.TextInput(label="Hours (empty or 0 = permanent)", required=False, max_length=10)
    reason = ui.TextInput(label="Reason", default="Terms of Service violation", required=False, max_length=200)

    async def on_submit(self, interaction: discord.Interaction):
        if not is_developer(interaction):
            return
        uid = self.user_id.value.strip()
        if not uid.isdigit() or int(uid) in data_manager.DEVELOPER_IDS:
            await interaction.response.send_message("❌ Invalid ID or Developer ID.", ephemeral=True)
            return
        act = self.action.value.strip().lower()
        if act == "unban":
            data_manager.unblacklist_global_user(uid)
            await interaction.response.send_message(f"✅ Global ban lifted for `{uid}`.", ephemeral=True)
        else:
            h = int(self.hours.value.strip()) if self.hours.value.strip().isdigit() else 0
            unban_dt = (datetime.now() + timedelta(hours=h)) if h > 0 else None
            data_manager.blacklist_global_user(uid, unban_dt, self.reason.value.strip() or "ToS violation")
            await interaction.response.send_message(f"✅ User `{uid}` globally banned ({f'{h}h' if h > 0 else 'Permanent'}).", ephemeral=True)


class DevGdprModal(ui.Modal, title="[Dev] Remote GDPR Export / Erase"):
    user_id = ui.TextInput(label="Discord User ID", required=True, max_length=25)
    action = ui.TextInput(label="Action ('export' or 'erase')", default="export", required=True, max_length=10)

    async def on_submit(self, interaction: discord.Interaction):
        if not is_developer(interaction):
            return
        uid = self.user_id.value.strip()
        if not uid.isdigit():
            await interaction.response.send_message("❌ Invalid numeric User ID.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        if self.action.value.strip().lower() == "erase":
            ok = data_manager.delete_all_user_data(uid)
            await interaction.followup.send(f"✅ Erased all data for `{uid}`." if ok else "❌ DB error.", ephemeral=True)
        else:
            raw = data_manager.get_dsgvo_data(uid)
            txt = format_gdpr_report(uid, raw)
            file = discord.File(fp=io.BytesIO(txt.encode("utf-8")), filename=f"GDPR_Export_{uid}.txt")
            await interaction.followup.send(f"✅ GDPR export for `{uid}`:", file=file, ephemeral=True)


class DevUpdateTourneysModal(ui.Modal, title="[Dev] Refresh Old Tournaments"):
    target_scope = ui.TextInput(
        label="Server ID (or 'THIS' / 'ALL')",
        default="THIS",
        required=True,
        max_length=25
    )

    async def on_submit(self, interaction: discord.Interaction):
        if not is_developer(interaction):
            return
        tourn_cog = interaction.client.get_cog("Tournaments")
        if not tourn_cog or not hasattr(tourn_cog, "run_update_old_console"):
            await interaction.response.send_message("❌ Tournaments console runner not available.", ephemeral=True)
            return
        raw = self.target_scope.value.strip().upper()
        gid = str(interaction.guild_id) if raw == "THIS" else (None if raw == "ALL" else raw)
        asyncio.create_task(tourn_cog.run_update_old_console(gid))
        await interaction.response.send_message(
            f"🔄 Background refresh started for scope `{gid or 'ALL SERVERS'}` (progress logged to console).",
            ephemeral=True
        )


class HiddenDeveloperView(ui.View):
    def __init__(self, guild: discord.Guild):
        super().__init__(timeout=180)
        self.guild = guild
        curr_log = data_manager.get_log_settings(guild.id)
        curr_lvl = curr_log[1].lower() if curr_log else "none"

        lvl_opts = [
            discord.SelectOption(label="none (Disable logging)", value="none", default=(curr_lvl == "none")),
            discord.SelectOption(label="bot (Cmds + Interactions)", value="bot", default=(curr_lvl == "bot")),
            discord.SelectOption(label="error (Caught Errors)", value="error", default=(curr_lvl == "error")),
            discord.SelectOption(label="[Heavy] server (Audit Log)", value="server", default=(curr_lvl == "server")),
            discord.SelectOption(label="[Heavy] full (All Server + Bot)", value="full", default=(curr_lvl == "full")),
            discord.SelectOption(label="[Dev] console (Live Stdout/Stderr)", value="console", default=(curr_lvl == "console")),
            discord.SelectOption(label="[Dev] trace (Raw Debug + Console)", value="trace", default=(curr_lvl == "trace")),
        ]
        self.lvl_sel = ui.Select(placeholder="Override Server Log-Level (incl. Heavy/Dev)...", options=lvl_opts, row=0)
        self.lvl_sel.callback = self._on_lvl
        self.add_item(self.lvl_sel)

    async def _on_lvl(self, interaction: discord.Interaction):
        if not is_developer(interaction):
            return
        chosen = self.lvl_sel.values[0]
        ok, info = data_manager.update_log_level_only(interaction.guild_id, chosen)
        if ok:
            await interaction.response.send_message(f"✅ Log-Level for **{interaction.guild.name}** set to `{chosen}` (<#{info}>).", ephemeral=True)
        else:
            await interaction.response.send_message(f"❌ {info}", ephemeral=True)

    @ui.button(label="Global Ban / Unban", style=discord.ButtonStyle.danger, emoji="🔨", row=1)
    async def btn_ban(self, interaction: discord.Interaction, button: ui.Button):
        if is_developer(interaction):
            await interaction.response.send_modal(DevBanModal())

    @ui.button(label="GDPR Export / Erase", style=discord.ButtonStyle.secondary, emoji="🗃️", row=1)
    async def btn_gdpr(self, interaction: discord.Interaction, button: ui.Button):
        if is_developer(interaction):
            await interaction.response.send_modal(DevGdprModal())

    @ui.button(label="Refresh Tournaments", style=discord.ButtonStyle.primary, emoji="🔄", row=1)
    async def btn_upd(self, interaction: discord.Interaction, button: ui.Button):
        if is_developer(interaction):
            await interaction.response.send_modal(DevUpdateTourneysModal())


# =====================================================================
# REGULÄRE MODALS & SUB-VIEWS FÜR /setup_config
# =====================================================================

class VotingRulesModal(ui.Modal, title="Voting & Election Rules"):
    cap_for = ui.TextInput(label="Captain: Max FOR votes (+1) [1-10]", required=True, max_length=2)
    cap_against = ui.TextInput(label="Captain: Max AGAINST votes (-1) [0-5]", required=True, max_length=2)
    adm_maj = ui.TextInput(label="Admission Majority in % (e.g. 66.67 or 50.1)", required=True, max_length=6)
    kick_maj = ui.TextInput(label="Votekick Majority in % (e.g. 66.67 or 75)", required=True, max_length=6)
    quorum = ui.TextInput(label="Min. Turnout Quorum in % (0 = disabled)", required=True, max_length=6)

    def __init__(self, current_settings, main_msg):
        super().__init__()
        self.main_msg = main_msg
        self.cap_for.default = str(current_settings["captain_max_for"])
        self.cap_against.default = str(current_settings["captain_max_against"])
        self.adm_maj.default = str(current_settings["aufnahme_majority"])
        self.kick_maj.default = str(current_settings["votekick_majority"])
        self.quorum.default = str(current_settings["decision_quorum"])

    async def on_submit(self, interaction: discord.Interaction):
        try:
            cf = max(1, min(10, int(self.cap_for.value)))
            ca = max(0, min(5, int(self.cap_against.value)))
            am = max(1.0, min(100.0, float(self.adm_maj.value.replace(',', '.'))))
            km = max(1.0, min(100.0, float(self.kick_maj.value.replace(',', '.'))))
            qu = max(0.0, min(100.0, float(self.quorum.value.replace(',', '.'))))
        except ValueError:
            await interaction.response.send_message("❌ Invalid number format.", ephemeral=True)
            return

        data_manager.update_server_settings(
            interaction.guild_id,
            captain_max_for=cf,
            captain_max_against=ca,
            aufnahme_majority=round(am, 2),
            votekick_majority=round(km, 2),
            decision_quorum=round(qu, 2)
        )
        await interaction.response.send_message(i18n.t(interaction.guild_id, "setup_saved"), ephemeral=True)
        try:
            await self.main_msg.edit(embed=build_config_embed(interaction.guild))
        except:
            pass


class DeadlinesLogisticsModal(ui.Modal, title="Deadlines, Cars & Sheet"):
    train_dl = ui.TextInput(label="Training Deadline (hours before, e.g. 30.5)", required=True, max_length=6)
    train_rem = ui.TextInput(label="Training Reminder (hours before DL, 0=off)", required=True, max_length=6)
    tourn_dl = ui.TextInput(label="Tournament Default Deadline (hours before)", required=True, max_length=4)
    car_seats = ui.TextInput(label="Default Seats per Car (incl. driver, e.g. 4)", required=True, max_length=2)
    sheet_url = ui.TextInput(label="Google Sheet URL (optional, empty = clear)", required=False, max_length=500)

    def __init__(self, current_settings, main_msg):
        super().__init__()
        self.main_msg = main_msg
        self.train_dl.default = str(current_settings["training_deadline_hours"])
        self.train_rem.default = str(current_settings["training_reminder_hours"])
        self.tourn_dl.default = str(current_settings["tournament_deadline_hours"])
        self.car_seats.default = str(current_settings["default_car_seats"])
        self.sheet_url.default = current_settings.get("google_sheet_url") or ""

    async def on_submit(self, interaction: discord.Interaction):
        try:
            tdl = max(0.0, float(self.train_dl.value.replace(',', '.')))
            trem = max(0.0, float(self.train_rem.value.replace(',', '.')))
            todl = max(0, int(self.tourn_dl.value))
            seats = max(2, min(15, int(self.car_seats.value)))
        except ValueError:
            await interaction.response.send_message("❌ Invalid number format.", ephemeral=True)
            return

        sheet = self.sheet_url.value.strip() or None
        data_manager.update_server_settings(
            interaction.guild_id,
            training_deadline_hours=tdl,
            training_reminder_hours=trem,
            tournament_deadline_hours=todl,
            default_car_seats=seats,
            google_sheet_url=sheet
        )
        await interaction.response.send_message(i18n.t(interaction.guild_id, "setup_saved"), ephemeral=True)
        try:
            await self.main_msg.edit(embed=build_config_embed(interaction.guild))
        except:
            pass


class LanguageCurrencySelectView(ui.View):
    def __init__(self, main_msg, show_dev: bool):
        super().__init__(timeout=120)
        self.main_msg = main_msg
        self.show_dev = show_dev

        lang_opts = [discord.SelectOption(label=lbl, value=code) for code, lbl in i18n.SUPPORTED_LANGUAGES.items()]
        sel_l = ui.Select(placeholder="1. Select Server Language...", options=lang_opts, row=0)
        sel_l.callback = self.on_lang
        self.add_item(sel_l)

        curr_opts = [
            discord.SelectOption(label=f"{code} ({sym})", value=code, emoji="💱")
            for code, (sym, _, _) in data_manager.SUPPORTED_CURRENCIES.items()
        ]
        sel_c = ui.Select(placeholder="2. Select Server Currency (for Expenses)...", options=curr_opts, row=1)
        sel_c.callback = self.on_curr
        self.add_item(sel_c)

    async def on_lang(self, interaction: discord.Interaction):
        chosen = interaction.data["values"][0]
        data_manager.update_server_settings(interaction.guild_id, language=chosen)
        await interaction.response.send_message(i18n.t(chosen, "setup_saved"), ephemeral=True)
        try:
            await self.main_msg.edit(
                embed=build_config_embed(interaction.guild),
                view=SetupConfigMainView(interaction.guild_id, show_dev=self.show_dev)
            )
        except:
            pass

    async def on_curr(self, interaction: discord.Interaction):
        chosen = interaction.data["values"][0]
        data_manager.update_server_settings(interaction.guild_id, currency=chosen)
        await interaction.response.send_message(i18n.t(interaction.guild_id, "setup_saved"), ephemeral=True)
        try:
            await self.main_msg.edit(embed=build_config_embed(interaction.guild))
        except:
            pass


class RolesConfigView(ui.View):
    def __init__(self, main_msg):
        super().__init__(timeout=120)
        self.main_msg = main_msg

    @ui.select(cls=ui.RoleSelect, placeholder="1. Select Main Team Role...", min_values=0, max_values=1, row=0)
    async def sel_team(self, interaction: discord.Interaction, select: ui.RoleSelect):
        rid = str(select.values[0].id) if select.values else None
        data_manager.update_server_settings(interaction.guild_id, team_role_id=rid)
        await interaction.response.send_message(i18n.t(interaction.guild_id, "setup_saved"), ephemeral=True)
        try: await self.main_msg.edit(embed=build_config_embed(interaction.guild))
        except: pass

    @ui.select(cls=ui.RoleSelect, placeholder="2. Select Guest Role...", min_values=0, max_values=1, row=1)
    async def sel_guest(self, interaction: discord.Interaction, select: ui.RoleSelect):
        rid = str(select.values[0].id) if select.values else None
        data_manager.update_server_settings(interaction.guild_id, guest_role_id=rid)
        await interaction.response.send_message(i18n.t(interaction.guild_id, "setup_saved"), ephemeral=True)
        try: await self.main_msg.edit(embed=build_config_embed(interaction.guild))
        except: pass

    @ui.select(cls=ui.RoleSelect, placeholder="3. Select Observer Role (optional)...", min_values=0, max_values=1, row=2)
    async def sel_obs(self, interaction: discord.Interaction, select: ui.RoleSelect):
        rid = str(select.values[0].id) if select.values else None
        data_manager.update_server_settings(interaction.guild_id, observer_role_id=rid)
        await interaction.response.send_message(i18n.t(interaction.guild_id, "setup_saved"), ephemeral=True)
        try: await self.main_msg.edit(embed=build_config_embed(interaction.guild))
        except: pass


class ChannelsConfigView(ui.View):
    def __init__(self, main_msg):
        super().__init__(timeout=120)
        self.main_msg = main_msg

    @ui.select(cls=ui.ChannelSelect, channel_types=[discord.ChannelType.text, discord.ChannelType.news], placeholder="1. Training Announcements Channel...", min_values=0, max_values=1, row=0)
    async def sel_train_ch(self, interaction: discord.Interaction, select: ui.ChannelSelect):
        cid = str(select.values[0].id) if select.values else None
        data_manager.update_server_settings(interaction.guild_id, training_channel_id=cid)
        await interaction.response.send_message(i18n.t(interaction.guild_id, "setup_saved"), ephemeral=True)
        try: await self.main_msg.edit(embed=build_config_embed(interaction.guild))
        except: pass

    @ui.select(cls=ui.ChannelSelect, channel_types=[discord.ChannelType.category], placeholder="2. Tournament Channels Category...", min_values=0, max_values=1, row=1)
    async def sel_tourn_cat(self, interaction: discord.Interaction, select: ui.ChannelSelect):
        cid = str(select.values[0].id) if select.values else None
        data_manager.update_server_settings(interaction.guild_id, tournament_category_id=cid)
        await interaction.response.send_message(i18n.t(interaction.guild_id, "setup_saved"), ephemeral=True)
        try: await self.main_msg.edit(embed=build_config_embed(interaction.guild))
        except: pass

    @ui.select(cls=ui.ChannelSelect, channel_types=[discord.ChannelType.text], placeholder="3. Message Report Target Channel...", min_values=0, max_values=1, row=2)
    async def sel_rep_ch(self, interaction: discord.Interaction, select: ui.ChannelSelect):
        cid = str(select.values[0].id) if select.values else None
        data_manager.update_server_settings(interaction.guild_id, report_channel_id=cid)
        await interaction.response.send_message(i18n.t(interaction.guild_id, "setup_saved"), ephemeral=True)
        try: await self.main_msg.edit(embed=build_config_embed(interaction.guild))
        except: pass


class SetupConfigMainView(ui.View):
    def __init__(self, guild_id, show_dev: bool = False):
        super().__init__(timeout=300)
        self.show_dev = show_dev
        lang = i18n.get_guild_lang(guild_id)
        options = [
            discord.SelectOption(label=f"{i18n.t(lang, 'setup_opt_lang')} & Currency", value="lang", emoji="🌐"),
            discord.SelectOption(label=i18n.t(lang, "setup_opt_roles"), value="roles", emoji="👥"),
            discord.SelectOption(label=i18n.t(lang, "setup_opt_channels"), value="channels", emoji="📂"),
            discord.SelectOption(label=i18n.t(lang, "setup_opt_voting"), value="voting", emoji="🗳️"),
            discord.SelectOption(label=i18n.t(lang, "setup_opt_deadlines"), value="deadlines", emoji="⏱️")
        ]
        sel = ui.Select(placeholder=i18n.t(lang, "setup_select_cat"), options=options, row=0)
        sel.callback = self.on_cat_select
        self.add_item(sel)

        # Unsichtbarer / Camouflage-Button für Bot-Developer
        if show_dev:
            stealth_btn = ui.Button(label="·", style=discord.ButtonStyle.secondary, row=1)
            stealth_btn.callback = self.on_stealth_dev
            self.add_item(stealth_btn)

    async def on_cat_select(self, interaction: discord.Interaction):
        val = interaction.data["values"][0]
        settings = data_manager.get_server_settings(interaction.guild_id)
        if val == "lang":
            await interaction.response.send_message("🌐 **Language & Currency:**", view=LanguageCurrencySelectView(interaction.message, self.show_dev), ephemeral=True)
        elif val == "roles":
            await interaction.response.send_message("👥 **Select Server Roles:**", view=RolesConfigView(interaction.message), ephemeral=True)
        elif val == "channels":
            await interaction.response.send_message("📂 **Select Channels & Category:**", view=ChannelsConfigView(interaction.message), ephemeral=True)
        elif val == "voting":
            await interaction.response.send_modal(VotingRulesModal(settings, interaction.message))
        elif val == "deadlines":
            await interaction.response.send_modal(DeadlinesLogisticsModal(settings, interaction.message))

    async def on_stealth_dev(self, interaction: discord.Interaction):
        if not is_developer(interaction):
            await interaction.response.defer()
            return
        log_cfg = data_manager.get_log_settings(interaction.guild_id)
        lvl_txt = f"`{log_cfg[1]}` (<#{log_cfg[0]}>)" if log_cfg else "`none`"
        emb = discord.Embed(
            title=f"🛠️ Developer Console — {interaction.guild.name}",
            description=(
                f"**Guild ID:** `{interaction.guild_id}`\n"
                f"**Active Log Level:** {lvl_txt}\n"
                f"**Connected Servers:** `{len(interaction.client.guilds)}`"
            ),
            color=discord.Color.dark_theme()
        )
        await interaction.response.send_message(embed=emb, view=HiddenDeveloperView(interaction.guild), ephemeral=True)


PERMISSION_CHOICES = [
    app_commands.Choice(name="Training (Create / Edit Dashboard)", value="training"),
    app_commands.Choice(name="Training Participation (Buttons)", value="training_participate"),
    app_commands.Choice(name="Training Delete Notes", value="training_delete_notes"),
    app_commands.Choice(name="Tournament (Create / Edit Base)", value="tournament"),
    app_commands.Choice(name="Tournament (Manage Participants)", value="tournament_participants"),
    app_commands.Choice(name="Orgateam (Hotels, Carpools & Expenses)", value="orgateam"),
    app_commands.Choice(name="Orga-Ping (Direct Message)", value="orga_ping"),
    app_commands.Choice(name="Bonus System (Shop, Points & Leaderboard)", value="bonus"),
    app_commands.Choice(name="Bonus Manage (Trainers: Draw & Check Tasks)", value="bonus_manage"),
    app_commands.Choice(name="Bonus Moderation (Settings, Tasks & Rewards)", value="bonus_mod"),
    app_commands.Choice(name="Captain Election (/captain_election)", value="captain_election"),
    app_commands.Choice(name="Team Decisions (/admission & /votekick)", value="team_decisions"),
    app_commands.Choice(name="General Poll (/vote)", value="vote"),
    app_commands.Choice(name="Statistics (/statistics)", value="statistics"),
    app_commands.Choice(name="Statistics (Detailed & Guests)", value="statistics_details"),
    app_commands.Choice(name="Profile (/profile)", value="profile"),
    app_commands.Choice(name="Server Bot Restriction (/punish & /pardon)", value="punish"),
    app_commands.Choice(name="Manage Guests (Approve / Duration)", value="manage_guests")
]

def format_gdpr_report(user_id_str: str, raw_data: dict) -> str:
    output = f"GDPR PERSONAL DATA EXPORT (Art. 15 GDPR)\n"
    output += f"Service: {data_manager.BOT_NAME}\n"
    output += f"Discord User ID: {user_id_str}\n"
    output += f"Generated at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
    output += "=" * 60 + "\n\n"
    output += (
        "Note: Secret ballots (Captain Elections, Team Decisions, Anonymous Polls) use irreversible "
        "one-way SHA-256 hashing with a cryptographic salt and cannot be linked back to an individual user.\n\n"
    )
    has_data = False
    for table_name, rows in raw_data.items():
        if rows:
            has_data = True
            output += f"--- TABLE: {table_name.upper()} ---\n"
            for i, row in enumerate(rows, 1):
                output += f"  [Record {i}]\n"
                for key, val in row.items():
                    output += f"    {key}: {val}\n"
            output += "\n"
    if not has_data:
        output += "No personal data stored for this User ID.\n"
    return output


class Setup(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def extract_role_ids(self, text: str):
        mention_ids = re.findall(r'<@&(\d+)>', text)
        raw_ids = re.findall(r'\b(\d{17,20})\b', text)
        return list(set(mention_ids + raw_ids))

    @app_commands.command(name="setup_config", description="Interactive dashboard for server language, currency, roles, channels & rules")
    @app_commands.check(is_setup_authorized)
    async def setup_config(self, interaction: discord.Interaction):
        if not interaction.guild:
            await interaction.response.send_message(i18n.t("en", "server_only"), ephemeral=True)
            return
        embed = build_config_embed(interaction.guild)
        show_dev = is_developer(interaction)
        await interaction.response.send_message(embed=embed, view=SetupConfigMainView(interaction.guild_id, show_dev=show_dev), ephemeral=True)

    @app_commands.command(name="setup", description="Assign or remove command permissions for server roles")
    @app_commands.describe(feature="Feature / Command to configure", action="Add or Remove", roles="Mention roles (@Role) or paste Role IDs")
    @app_commands.choices(feature=PERMISSION_CHOICES, action=[
        app_commands.Choice(name="Add (Allow)", value="add"),
        app_commands.Choice(name="Remove (Revoke)", value="remove")
    ])
    @app_commands.check(is_setup_authorized)
    async def setup(self, interaction: discord.Interaction, feature: app_commands.Choice[str], action: app_commands.Choice[str], roles: str):
        if not interaction.guild_id:
            await interaction.response.send_message(i18n.t("en", "server_only"), ephemeral=True)
            return
        role_ids = self.extract_role_ids(roles)
        if not role_ids:
            await interaction.response.send_message("❌ No valid roles detected.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        processed = []
        for rid in role_ids:
            role_obj = interaction.guild.get_role(int(rid))
            rname = role_obj.name if role_obj else f"ID {rid}"
            if action.value == "add":
                ok = data_manager.add_command_permission(str(interaction.guild_id), feature.value, rid)
            else:
                ok = data_manager.remove_command_permission(str(interaction.guild_id), feature.value, rid)
            processed.append(f"{'✅' if ok else '❌'} {rname}")

        await interaction.followup.send(f"**Permissions `{feature.name}`:**\n" + "\n".join(processed), ephemeral=True)

    @app_commands.command(name="setup_list", description="Displays allowed roles for a specific command category")
    @app_commands.describe(feature="Feature / Command to inspect")
    @app_commands.choices(feature=PERMISSION_CHOICES)
    @app_commands.check(is_setup_authorized)
    async def setup_list(self, interaction: discord.Interaction, feature: app_commands.Choice[str]):
        if not interaction.guild_id:
            return
        allowed_ids = data_manager.get_allowed_roles(str(interaction.guild_id), feature.value)
        embed = discord.Embed(title=f"Permissions: {feature.name}", color=discord.Color.orange())
        if not allowed_ids:
            if feature.value == "training_participate":
                embed.description = "⚠️ No roles configured ➔ **Everyone** is allowed to participate."
            else:
                embed.description = "⚠️ No roles configured ➔ Only Administrators have access."
        else:
            lines = []
            for rid in allowed_ids:
                role = interaction.guild.get_role(int(rid))
                lines.append(f"• {role.mention}" if role else f"• Deleted Role (`{rid}`)")
            embed.description = "\n".join(lines)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @setup_config.error
    @setup.error
    @setup_list.error
    async def setup_error(self, interaction: discord.Interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            await interaction.response.send_message(i18n.t(interaction, "no_permission"), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Setup(bot))
