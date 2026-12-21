import discord
from discord import app_commands
from discord.ext import commands, tasks
from datetime import datetime, timedelta
import re
import data_manager
import i18n


async def is_authorized_training(interaction: discord.Interaction) -> bool:
    if interaction.user.id in data_manager.DEVELOPER_IDS:
        return True
    if interaction.guild_id and isinstance(interaction.user, discord.Member):
        if interaction.user.guild_permissions.administrator:
            return True
        allowed = data_manager.get_allowed_roles(str(interaction.guild_id), "training")
        if allowed and (set(allowed) & {str(r.id) for r in interaction.user.roles}):
            return True
    return False


async def _check_dashboard_auth(interaction: discord.Interaction) -> bool:
    if not await is_authorized_training(interaction):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        await interaction.response.send_message(i18n.t(u_lang, "no_permission"), ephemeral=True)
        return False
    return True


def _has_role_perm(interaction: discord.Interaction, perm_key: str) -> bool:
    if interaction.user.id in data_manager.DEVELOPER_IDS:
        return True
    if interaction.guild_id and isinstance(interaction.user, discord.Member):
        if interaction.user.guild_permissions.administrator:
            return True
        allowed = data_manager.get_allowed_roles(str(interaction.guild_id), perm_key)
        if allowed and (set(allowed) & {str(r.id) for r in interaction.user.roles}):
            return True
    return False


def _extract_datetime_from_title(title: str) -> datetime | None:
    if not title:
        return None
    m = re.search(r"(\d{1,2}\.\d{1,2}\.\d{4}\s+\d{1,2}:\d{2})", title)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%d.%m.%Y %H:%M")
    except ValueError:
        return None


def _fmt_hours(val: float) -> str:
    return str(int(val)) if float(val).is_integer() else str(round(float(val), 2))


async def get_upcoming_tournaments(guild: discord.Guild, training_date: datetime) -> list[str]:
    g_lang = i18n.get_guild_lang(guild.id)
    try:
        conn = data_manager.get_main_db_connection()
        c = conn.cursor()
        c.execute(
            "SELECT custom_id, channel_id, message_id FROM tournament_events WHERE guild_id=%s ORDER BY custom_id DESC LIMIT 30",
            (str(guild.id),)
        )
        rows = c.fetchall()
        c.close()
        conn.close()

        upcoming = []
        two_weeks_later = training_date + timedelta(days=14)
        for _cid, ch_id, msg_id in rows:
            try:
                ch = guild.get_channel(int(ch_id)) or await guild.fetch_channel(int(ch_id))
                msg = await ch.fetch_message(int(msg_id))
                if not msg.embeds:
                    continue
                emb = msg.embeds[0]
                if (emb.title or "").startswith("❌"):
                    continue

                term_str = ""
                for f in emb.fields:
                    if "📅" in f.name or any(k in f.name.lower() for k in ("termin", "date", "termín", "data", "日時")):
                        term_str = f.value
                        break

                if term_str:
                    m = re.search(r"(\d{1,2})\.(\d{1,2})\.?(\d{2,4})?", term_str)
                    if m:
                        y = datetime.now().year
                        if m.group(3):
                            y_str = m.group(3)
                            y = int(y_str) if len(y_str) == 4 else 2000 + int(y_str)
                        t_date = datetime(y, int(m.group(2)), int(m.group(1)))
                        if training_date.date() <= t_date.date() <= two_weeks_later.date():
                            clean_title = (emb.title or "").replace("\u200b", "").strip()
                            if clean_title:
                                upcoming.append(
                                    i18n.t(g_lang, "train_preview_line", title=clean_title, date=t_date.strftime("%d.%m.%Y"))
                                )
            except Exception:
                continue
        return upcoming
    except Exception as e:
        print(f"Tournament preview error: {e}")
        return []


# --- PERSISTENTE VIEW FÜR DAS ÖFFENTLICHE TRAININGS-EMBED ---
class TrainingView(discord.ui.View):
    def __init__(self, lang: str = "en"):
        super().__init__(timeout=None)
        self.commit_button.label = i18n.t(lang, "btn_commit")
        self.maybe_button.label = i18n.t(lang, "btn_maybe")
        self.reject_button.label = i18n.t(lang, "btn_cancel")
        self.note_button.label = i18n.t(lang, "btn_note")
        self.refresh_button.label = i18n.t(lang, "btn_refresh")

    def get_custom_id(self, embed: discord.Embed) -> str:
        if not embed.footer or not embed.footer.text:
            return "Unknown"
        m = re.search(r"ID:\s*([A-Za-z0-9_-]+)", embed.footer.text)
        return m.group(1).strip() if m else embed.footer.text.split("|")[0].replace("ID:", "").strip()

    async def check_deadline(self, interaction: discord.Interaction) -> bool:
        if not interaction.message or not interaction.message.embeds:
            return False
        embed = interaction.message.embeds[0]
        event_time = _extract_datetime_from_title(embed.title or "")
        if not event_time:
            return True

        settings = data_manager.get_server_settings(interaction.guild_id)
        dl_hours = float(settings.get("training_deadline_hours", 30.5))
        deadline = event_time - timedelta(hours=dl_hours)

        if datetime.now() > deadline:
            g_lang = i18n.get_guild_lang(interaction.guild_id)
            u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
            locked_view = TrainingView(g_lang)
            for c in locked_view.children:
                c.disabled = True
            await interaction.response.edit_message(view=locked_view)
            await interaction.followup.send(
                i18n.t(u_lang, "train_dl_passed", dl=deadline.strftime("%d.%m.%Y %H:%M")),
                ephemeral=True
            )
            return False
        return True

    async def check_participation_auth(self, interaction: discord.Interaction) -> bool:
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        if interaction.user.id in data_manager.DEVELOPER_IDS:
            return True
        guild_id = str(interaction.guild_id)
        allowed = data_manager.get_allowed_roles(guild_id, "training_participate")
        guest_role_id, _ = data_manager.get_guest_settings(interaction.guild_id)

        if not allowed:
            return True

        if isinstance(interaction.user, discord.Member):
            if interaction.user.guild_permissions.administrator:
                return True
            user_role_ids = {str(r.id) for r in interaction.user.roles}
            if set(allowed) & user_role_ids:
                return True
            if guest_role_id and str(guest_role_id) in user_role_ids:
                return True

        await interaction.response.send_message(i18n.t(u_lang, "no_permission"), ephemeral=True)
        return False

    async def update_embed(self, target):
        msg = target if isinstance(target, discord.Message) else target.message
        if not msg or not msg.embeds or not msg.guild:
            return

        embed = msg.embeds[0]
        guild = msg.guild
        guild_id = str(guild.id)
        g_lang = i18n.get_guild_lang(guild_id)
        custom_id = self.get_custom_id(embed)

        settings = data_manager.get_server_settings(guild_id)
        team_role_id = settings.get("team_role_id")
        guest_role_id = settings.get("guest_role_id")

        data = data_manager.get_training_participants(guild_id, custom_id)
        notes = data_manager.get_training_notes(guild_id, custom_id)
        freitext_lines = []

        def format_line(raw_name: str, info: dict) -> str:
            uid = str(info["user_id"])
            is_manual = bool(info.get("manual", False))
            is_guest = False
            disp = raw_name

            if uid.startswith("ext_"):
                is_guest = True
                for pfx in ("Gast: ", "Guest: "):
                    if disp.startswith(pfx):
                        disp = disp[len(pfx):]
            elif uid.isdigit():
                member = guild.get_member(int(uid))
                if member:
                    has_team = bool(team_role_id and any(str(r.id) == str(team_role_id) for r in member.roles))
                    has_guest = bool(guest_role_id and any(str(r.id) == str(guest_role_id) for r in member.roles))
                    if (team_role_id and not has_team) or has_guest:
                        is_guest = True

            marks = []
            if is_manual:
                marks.append("Ⓜ️")
            if is_guest:
                marks.append("🇬")
            mark_str = f" {''.join(marks)}" if marks else ""

            note = notes.get(uid)
            asterisk = "*" if note else ""
            if note:
                clean_note = note.replace("*", "").replace("`", "").replace("_", "").replace("\n", " ")
                freitext_lines.append(f"**{disp}:** {clean_note}")

            return f"• **{disp}**{asterisk}{mark_str}"

        zusagen = [format_line(n, i) for n, i in data.items() if i["status"] == "Zusagen"]
        vielleicht = [format_line(n, i) for n, i in data.items() if i["status"] == "Vielleicht"]
        absagen = [format_line(n, i) for n, i in data.items() if i["status"] == "Absagen"]
        interessiert = [format_line(n, i) for n, i in data.items() if i["status"] == "Interessiert"]

        none_txt = i18n.t(g_lang, "none_list")
        fmt_list = lambda lst: "\n".join(lst)[:1024] if lst else none_txt

        static_fields = [
            f for f in embed.fields
            if not any(icon in f.name for icon in ("✅", "❔", "❌", "❓", "💬", "🧹", "ℹ️"))
        ]
        embed.clear_fields()

        for f in static_fields:
            embed.add_field(name=f.name, value=f.value, inline=f.inline)

        embed.add_field(name=i18n.t(g_lang, "train_fld_commit", count=len(zusagen)), value=fmt_list(zusagen), inline=True)
        embed.add_field(name=i18n.t(g_lang, "train_fld_maybe", count=len(vielleicht)), value=fmt_list(vielleicht), inline=True)
        embed.add_field(name=i18n.t(g_lang, "train_fld_cancel", count=len(absagen)), value=fmt_list(absagen), inline=True)

        if interessiert:
            embed.add_field(name=i18n.t(g_lang, "train_fld_interested", count=len(interessiert)), value=fmt_list(interessiert), inline=False)

        try:
            from commands.bonus import build_training_tasks_embed_field
            tasks_txt = build_training_tasks_embed_field(guild_id, custom_id)
            if tasks_txt:
                embed.add_field(name=i18n.t(g_lang, "train_fld_tasks"), value=tasks_txt[:1024], inline=False)
        except Exception as e:
            print(f"Training Tasks Field Error: {e}")

        if freitext_lines:
            embed.add_field(name=i18n.t(g_lang, "train_fld_notes"), value="\n".join(freitext_lines)[:1024], inline=False)

        embed.add_field(name=i18n.t(g_lang, "train_fld_legend"), value=i18n.t(g_lang, "train_legend_val"), inline=False)

        new_view = TrainingView(g_lang)
        if (embed.title or "").startswith("❌"):
            for child in new_view.children:
                child.disabled = True

        if isinstance(target, discord.Message):
            await msg.edit(embed=embed, view=new_view)
        elif target.response.is_done():
            await target.edit_original_response(embed=embed, view=new_view)
        else:
            await target.response.edit_message(embed=embed, view=new_view)

    async def set_status(self, interaction: discord.Interaction, status: str):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        if isinstance(interaction.user, discord.Member) and data_manager.is_member_observer(interaction.user):
            await interaction.response.send_message(i18n.t(u_lang, "observer_blocked"), ephemeral=True)
            return

        if not await self.check_deadline(interaction):
            return
        if not await self.check_participation_auth(interaction):
            return

        embed = interaction.message.embeds[0]
        custom_id = self.get_custom_id(embed)
        training_title = embed.title or "Training"

        settings = data_manager.get_server_settings(interaction.guild_id)
        team_role_id = settings.get("team_role_id")
        guest_role_id = settings.get("guest_role_id")

        is_guest_user = False
        if isinstance(interaction.user, discord.Member):
            has_team = bool(team_role_id and any(str(r.id) == str(team_role_id) for r in interaction.user.roles))
            has_guest = bool(guest_role_id and any(str(r.id) == str(guest_role_id) for r in interaction.user.roles))
            if (team_role_id and not has_team) or (has_guest and not has_team):
                is_guest_user = True

        final_status = status
        if is_guest_user and status == "Zusagen":
            participants = data_manager.get_training_participants(interaction.guild_id, custom_id)
            already_approved = any(
                str(info["user_id"]) == str(interaction.user.id) and info["status"] == "Zusagen"
                for info in participants.values()
            )
            if not already_approved:
                final_status = "Interessiert"

        data_manager.set_training_status(
            interaction.guild_id,
            custom_id,
            interaction.user.id,
            interaction.user.name,
            interaction.user.display_name,
            training_title,
            final_status,
            manual=False
        )

        if final_status != "Zusagen":
            try:
                existing_tasks = data_manager.get_training_tasks(interaction.guild_id, custom_id)
                if any(t["user_id"] == str(interaction.user.id) and t["status"] == "pending" for t in existing_tasks):
                    from commands.bonus import draw_or_rebalance_tasks_for_training
                    await draw_or_rebalance_tasks_for_training(interaction.guild, custom_id)
            except Exception as e:
                print(f"Auto-Rebalance Tasks Error (Button): {e}")

        await self.update_embed(interaction)

        if is_guest_user and final_status == "Interessiert" and status == "Zusagen":
            await interaction.followup.send(i18n.t(u_lang, "train_guest_queued"), ephemeral=True)

    @discord.ui.button(label="Commit", style=discord.ButtonStyle.success, emoji="✅", custom_id="train_commit")
    async def commit_button(self, i: discord.Interaction, b: discord.ui.Button):
        await self.set_status(i, "Zusagen")

    @discord.ui.button(label="Maybe", style=discord.ButtonStyle.secondary, emoji="❔", custom_id="train_maybe")
    async def maybe_button(self, i: discord.Interaction, b: discord.ui.Button):
        await self.set_status(i, "Vielleicht")

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.danger, emoji="❌", custom_id="train_cancel")
    async def reject_button(self, i: discord.Interaction, b: discord.ui.Button):
        await self.set_status(i, "Absagen")

    @discord.ui.button(label="Note", style=discord.ButtonStyle.primary, emoji="💬", custom_id="train_note")
    async def note_button(self, i: discord.Interaction, b: discord.ui.Button):
        u_lang = i18n.get_interaction_lang(i, prefer_guild=False)
        if isinstance(i.user, discord.Member) and data_manager.is_member_observer(i.user):
            await i.response.send_message(i18n.t(u_lang, "observer_blocked"), ephemeral=True)
            return

        if not await self.check_deadline(i):
            return
        if not await self.check_participation_auth(i):
            return

        embed = i.message.embeds[0]
        custom_id = self.get_custom_id(embed)
        data = data_manager.get_training_participants(i.guild_id, custom_id)
        if str(i.user.id) not in {str(info["user_id"]) for info in data.values()}:
            await i.response.send_message(i18n.t(u_lang, "train_note_need_status"), ephemeral=True)
            return

        await i.response.send_modal(NoteModal(str(i.guild_id), custom_id, i.message, u_lang))

    @discord.ui.button(label="Refresh", style=discord.ButtonStyle.secondary, emoji="🔄", custom_id="btn_refresh_training")
    async def refresh_button(self, i: discord.Interaction, b: discord.ui.Button):
        await self.update_embed(i)


# --- MODALS & VERWALTUNGS-MENÜS ---
class NoteModal(discord.ui.Modal):
    def __init__(self, guild_id: str, custom_id: str, message: discord.Message, lang: str):
        super().__init__(title=i18n.t(lang, "train_note_modal_title")[:45])
        self.guild_id = guild_id
        self.custom_id = custom_id
        self.message = message
        self.lang = lang
        self.note = discord.ui.TextInput(
            label=i18n.t(lang, "train_note_lbl")[:45],
            style=discord.TextStyle.short,
            placeholder=i18n.t(lang, "train_note_ph")[:100],
            required=False,
            max_length=50
        )
        self.add_item(self.note)

    async def on_submit(self, interaction: discord.Interaction):
        if not self.note.value.strip():
            data_manager.delete_training_note(self.guild_id, self.custom_id, str(interaction.user.id))
            msg = i18n.t(self.lang, "train_note_deleted")
        else:
            data_manager.set_training_note(self.guild_id, self.custom_id, str(interaction.user.id), self.note.value.strip())
            msg = i18n.t(self.lang, "train_note_saved")

        await TrainingView(i18n.get_guild_lang(self.guild_id)).update_embed(self.message)
        await interaction.response.send_message(msg, ephemeral=True)


class CreateTrainingModal(discord.ui.Modal):
    def __init__(self, lang: str, image_url: str = None):
        super().__init__(title=i18n.t(lang, "train_create_modal_title")[:45])
        self.lang = lang
        self.image_url = image_url

        self.datum = discord.ui.TextInput(label=i18n.t(lang, "train_lbl_date")[:45], placeholder="DD.MM.YYYY", required=True, max_length=20)
        self.uhrzeit = discord.ui.TextInput(label=i18n.t(lang, "train_lbl_time")[:45], placeholder="HH:MM", required=True, max_length=10)
        self.beschreibung = discord.ui.TextInput(label=i18n.t(lang, "train_lbl_desc")[:45], style=discord.TextStyle.paragraph, required=False, max_length=1000)
        self.add_item(self.datum)
        self.add_item(self.uhrzeit)
        self.add_item(self.beschreibung)

    async def on_submit(self, interaction: discord.Interaction):
        if not await _check_dashboard_auth(interaction):
            return
        try:
            pt = datetime.strptime(f"{self.datum.value.strip()} {self.uhrzeit.value.strip()}", "%d.%m.%Y %H:%M")
        except ValueError:
            await interaction.response.send_message(i18n.t(self.lang, "rem_err_fmt"), ephemeral=True)
            return

        if pt < datetime.now():
            await interaction.response.send_message(i18n.t(self.lang, "rem_err_past"), ephemeral=True)
            return

        settings = data_manager.get_server_settings(interaction.guild_id)
        train_ch_id = settings.get("training_channel_id")
        if not train_ch_id:
            await interaction.response.send_message(i18n.t(self.lang, "train_ch_missing"), ephemeral=True)
            return

        await interaction.response.defer(thinking=True, ephemeral=True)
        ch = interaction.guild.get_channel(int(train_ch_id))
        if not ch:
            try:
                ch = await interaction.guild.fetch_channel(int(train_ch_id))
            except Exception:
                ch = None
        if not ch:
            await interaction.followup.send(i18n.t(self.lang, "train_ch_missing"), ephemeral=True)
            return

        g_lang = i18n.get_guild_lang(interaction.guild_id)
        dl_hours = float(settings.get("training_deadline_hours", 30.5))
        dl = pt - timedelta(hours=dl_hours)
        cid = data_manager.get_next_event_id(interaction.guild_id, pt.year, "trainings")

        title_str = f"Training: {pt.strftime('%d.%m.%Y %H:%M')}"
        embed = discord.Embed(title=title_str, description=self.beschreibung.value or "", color=discord.Color.green())
        if self.image_url:
            embed.set_image(url=self.image_url)

        embed.set_footer(text=i18n.t(g_lang, "train_footer", cid=cid, dl=dl.strftime("%d.%m.%Y %H:%M"), hours=_fmt_hours(dl_hours)))

        upcoming_tournaments = await get_upcoming_tournaments(interaction.guild, pt)
        if upcoming_tournaments:
            embed.add_field(name=i18n.t(g_lang, "train_preview_field"), value="\n".join(upcoming_tournaments)[:1024], inline=False)

        none_txt = i18n.t(g_lang, "none_list")
        embed.add_field(name=i18n.t(g_lang, "train_fld_commit", count=0), value=none_txt, inline=True)
        embed.add_field(name=i18n.t(g_lang, "train_fld_maybe", count=0), value=none_txt, inline=True)
        embed.add_field(name=i18n.t(g_lang, "train_fld_cancel", count=0), value=none_txt, inline=True)
        embed.add_field(name=i18n.t(g_lang, "train_fld_legend"), value=i18n.t(g_lang, "train_legend_val"), inline=False)

        msg = await ch.send(embed=embed, view=TrainingView(g_lang))
        data_manager.save_training_event(title_str, cid, interaction.guild_id, ch.id, msg.id)

        absences = data_manager.get_absences_for_date(pt)
        if absences:
            applied = False
            for uid, reason in absences:
                if not str(uid).isdigit():
                    continue
                member = interaction.guild.get_member(int(uid))
                if not member or data_manager.is_member_observer(member):
                    continue
                data_manager.set_training_status(interaction.guild_id, cid, uid, member.name, member.display_name, title_str, "Absagen", manual=False)
                if reason:
                    data_manager.set_training_note(interaction.guild_id, cid, uid, reason)
                applied = True
            if applied:
                await TrainingView(g_lang).update_embed(msg)

        await interaction.followup.send(i18n.t(self.lang, "train_created_ok", cid=cid, channel=ch.mention), ephemeral=True)


class EditTrainingModal(discord.ui.Modal):
    def __init__(self, event_data, guild: discord.Guild, lang: str, image_url: str = None):
        super().__init__(title=i18n.t(lang, "train_edit_modal_title")[:45])
        self.event_data = event_data
        self.guild = guild
        self.lang = lang
        self.image_url = image_url

        self.datum = discord.ui.TextInput(label=i18n.t(lang, "train_edit_date_lbl")[:45], placeholder="DD.MM.YYYY", required=False, max_length=20)
        self.uhrzeit = discord.ui.TextInput(label=i18n.t(lang, "train_edit_time_lbl")[:45], placeholder="HH:MM", required=False, max_length=10)
        self.beschreibung = discord.ui.TextInput(label=i18n.t(lang, "train_lbl_desc")[:45], style=discord.TextStyle.paragraph, required=False, max_length=1000)
        self.bild_loeschen = discord.ui.TextInput(label=i18n.t(lang, "train_edit_del_img_lbl")[:45], placeholder="no", required=False, max_length=10)
        for item in (self.datum, self.uhrzeit, self.beschreibung, self.bild_loeschen):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        if not await _check_dashboard_auth(interaction):
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        try:
            ch = self.guild.get_channel(int(self.event_data[0])) or await self.guild.fetch_channel(int(self.event_data[0]))
            msg = await ch.fetch_message(int(self.event_data[1]))
        except Exception:
            await interaction.followup.send(i18n.t(self.lang, "train_err_msg_not_found"), ephemeral=True)
            return

        g_lang = i18n.get_guild_lang(self.guild.id)
        embed = msg.embeds[0]
        old_title = embed.title or ""
        cid = self.event_data[2]

        if self.beschreibung.value:
            embed.description = self.beschreibung.value

        if self.bild_loeschen.value and self.bild_loeschen.value.strip().lower() in ("ja", "yes", "j", "y", "ano", "si", "sì", "はい"):
            embed.set_image(url=None)
        elif self.image_url:
            embed.set_image(url=self.image_url)

        if self.datum.value.strip() or self.uhrzeit.value.strip():
            cur_dt = _extract_datetime_from_title(old_title) or datetime.now()
            new_d = self.datum.value.strip() if self.datum.value.strip() else cur_dt.strftime("%d.%m.%Y")
            new_t = self.uhrzeit.value.strip() if self.uhrzeit.value.strip() else cur_dt.strftime("%H:%M")

            try:
                new_st = datetime.strptime(f"{new_d} {new_t}", "%d.%m.%Y %H:%M")
            except ValueError:
                await interaction.followup.send(i18n.t(self.lang, "rem_err_fmt"), ephemeral=True)
                return

            new_title = f"Training: {new_st.strftime('%d.%m.%Y %H:%M')}"
            if old_title != new_title:
                try:
                    conn = data_manager.get_main_db_connection()
                    c = conn.cursor()
                    c.execute("UPDATE training_events SET training_id=%s WHERE guild_id=%s AND custom_id=%s", (new_title, str(self.guild.id), str(cid)))
                    c.execute("UPDATE trainings SET training_id=%s WHERE guild_id=%s AND custom_id=%s", (new_title, str(self.guild.id), str(cid)))
                    conn.commit(); c.close(); conn.close()

                    settings = data_manager.get_server_settings(self.guild.id)
                    dl_hours = float(settings.get("training_deadline_hours", 30.5))
                    new_dl = new_st - timedelta(hours=dl_hours)

                    embed.title = new_title
                    embed.set_footer(text=i18n.t(g_lang, "train_footer", cid=cid, dl=new_dl.strftime("%d.%m.%Y %H:%M"), hours=_fmt_hours(dl_hours)))

                    upcoming_tournaments = await get_upcoming_tournaments(self.guild, new_st)
                    static_fields = [
                        f for f in embed.fields
                        if not any(x in f.name for x in ("✅", "❔", "❌", "❓", "🏆", "💬", "🧹", "ℹ️"))
                    ]
                    embed.clear_fields()
                    for f in static_fields:
                        embed.add_field(name=f.name, value=f.value, inline=f.inline)
                    if upcoming_tournaments:
                        embed.add_field(name=i18n.t(g_lang, "train_preview_field"), value="\n".join(upcoming_tournaments)[:1024], inline=False)

                    await msg.edit(embed=embed)
                    await TrainingView(g_lang).update_embed(msg)
                except Exception as e:
                    await interaction.followup.send(f"{i18n.t(self.lang, 'db_error')} ({e})", ephemeral=True)
                    return
        else:
            await msg.edit(embed=embed)

        await interaction.followup.send(i18n.t(self.lang, "train_updated_ok"), ephemeral=True)


class GuestAddModal(discord.ui.Modal):
    def __init__(self, guild_id, custom_id, event_title, message, lang: str):
        super().__init__(title=i18n.t(lang, "train_guest_add_title")[:45])
        self.guild_id = guild_id
        self.custom_id = custom_id
        self.event_title = event_title
        self.message = message
        self.lang = lang
        self.guest_name = discord.ui.TextInput(label=i18n.t(lang, "train_guest_name_lbl")[:45], required=True, max_length=50)
        self.add_item(self.guest_name)

    async def on_submit(self, interaction: discord.Interaction):
        if not await _check_dashboard_auth(interaction):
            return
        name_clean = self.guest_name.value.strip()
        guest_id = f"ext_{name_clean}"
        data_manager.set_training_status(self.guild_id, self.custom_id, guest_id, name_clean, f"Guest: {name_clean}", self.event_title, "Zusagen", manual=True)
        if self.message:
            await TrainingView(i18n.get_guild_lang(self.guild_id)).update_embed(self.message)
        await interaction.response.send_message(i18n.t(self.lang, "train_guest_added", name=name_clean), ephemeral=True)


class GuestRemoveSelect(discord.ui.Select):
    def __init__(self, guests, guild_id, custom_id, message, lang: str):
        options, seen = [], set()
        for uid, name in guests:
            if uid in seen:
                continue
            seen.add(uid)
            options.append(discord.SelectOption(label=name[:90], value=str(uid)[:100], emoji="🗑️"))
            if len(options) >= 25:
                break
        super().__init__(placeholder=i18n.t(lang, "train_guest_rem_ph"), options=options)
        self.guild_id = guild_id
        self.custom_id = custom_id
        self.message = message
        self.lang = lang

    async def callback(self, interaction: discord.Interaction):
        if not await _check_dashboard_auth(interaction):
            return
        data_manager.delete_training_entry(self.guild_id, self.custom_id, self.values[0])
        if self.message:
            await TrainingView(i18n.get_guild_lang(self.guild_id)).update_embed(self.message)
        await interaction.response.send_message(i18n.t(self.lang, "train_guest_removed"), ephemeral=True)


class ManualStatusSelect(discord.ui.Select):
    def __init__(self, member: discord.Member, guild_id, custom_id, event_title, message: discord.Message, lang: str):
        options = [
            discord.SelectOption(label=i18n.t(lang, "btn_commit"), value="Zusagen", emoji="✅"),
            discord.SelectOption(label=i18n.t(lang, "train_opt_interested"), value="Interessiert", emoji="❓"),
            discord.SelectOption(label=i18n.t(lang, "btn_maybe"), value="Vielleicht", emoji="❔"),
            discord.SelectOption(label=i18n.t(lang, "btn_cancel"), value="Absagen", emoji="❌"),
            discord.SelectOption(label=i18n.t(lang, "train_opt_del_note"), value="DeleteNote", emoji="💬"),
            discord.SelectOption(label=i18n.t(lang, "train_opt_del_entry"), value="Delete", emoji="🗑️")
        ]
        super().__init__(placeholder=i18n.t(lang, "train_man_action_ph", name=member.display_name[:40]), options=options)
        self.member = member
        self.guild_id = str(guild_id)
        self.custom_id = custom_id
        self.event_title = event_title
        self.message = message
        self.lang = lang

    async def callback(self, interaction: discord.Interaction):
        if not await _check_dashboard_auth(interaction):
            return

        chosen_action = self.values[0]
        if chosen_action == "DeleteNote" and not _has_role_perm(interaction, "training_delete_notes"):
            await interaction.response.send_message(i18n.t(self.lang, "no_permission"), ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        g_lang = i18n.get_guild_lang(self.guild_id)
        live_title = self.message.embeds[0].title if (self.message and self.message.embeds) else self.event_title
        clean_training_name = re.sub(r"^❌\s*[^:]+:\s*", "", live_title or "").strip() or (live_title or "Training")

        participants = data_manager.get_training_participants(self.guild_id, self.custom_id)
        prev_status = None
        for info in participants.values():
            if str(info.get("user_id")) == str(self.member.id):
                prev_status = info.get("status")
                break

        dm_note = ""

        if chosen_action == "Delete":
            data_manager.delete_training_entry(self.guild_id, self.custom_id, str(self.member.id))
            data_manager.delete_training_note(self.guild_id, self.custom_id, str(self.member.id))
            msg_text = i18n.t(self.lang, "train_man_deleted", name=self.member.display_name)
        elif chosen_action == "DeleteNote":
            data_manager.delete_training_note(self.guild_id, self.custom_id, str(self.member.id))
            msg_text = i18n.t(self.lang, "train_man_note_deleted", name=self.member.display_name)
        else:
            data_manager.set_training_status(
                self.guild_id,
                self.custom_id,
                self.member.id,
                self.member.name,
                self.member.display_name,
                live_title,
                chosen_action,
                manual=True
            )
            msg_text = i18n.t(self.lang, "train_man_status_set", name=self.member.display_name, status=chosen_action)

            # Automatische Gast-Feedback-DM in der Serversprache (bei Wechsel von Interessiert -> Zusagen / Absagen)
            if prev_status == "Interessiert" and chosen_action in ("Zusagen", "Absagen"):
                guild_name = interaction.guild.name if interaction.guild else data_manager.BOT_NAME
                jump_line = i18n.t(g_lang, "train_jump_link", url=self.message.jump_url) if self.message else ""

                if chosen_action == "Zusagen":
                    dm_embed = discord.Embed(
                        title=i18n.t(g_lang, "train_guest_dm_conf_title"),
                        description=i18n.t(g_lang, "train_guest_dm_conf_desc", training=clean_training_name, guild=guild_name, jump=jump_line),
                        color=discord.Color.green(),
                        timestamp=datetime.now()
                    )
                else:
                    dm_embed = discord.Embed(
                        title=i18n.t(g_lang, "train_guest_dm_decl_title"),
                        description=i18n.t(g_lang, "train_guest_dm_decl_desc", training=clean_training_name, guild=guild_name, jump=jump_line),
                        color=discord.Color.red(),
                        timestamp=datetime.now()
                    )
                dm_embed.set_footer(text=f"ID: {self.custom_id} • {guild_name}")

                try:
                    await self.member.send(embed=dm_embed)
                    dm_note = f" {i18n.t(self.lang, 'train_guest_dm_sent_note')}"
                except Exception:
                    dm_note = f" {i18n.t(self.lang, 'train_guest_dm_fail_note')}"

        if chosen_action in ("Absagen", "Vielleicht", "Interessiert", "Delete"):
            try:
                existing_tasks = data_manager.get_training_tasks(self.guild_id, self.custom_id)
                if any(t["user_id"] == str(self.member.id) and t["status"] == "pending" for t in existing_tasks):
                    from commands.bonus import draw_or_rebalance_tasks_for_training
                    _re_ok, re_info = await draw_or_rebalance_tasks_for_training(interaction.guild, self.custom_id, lang=self.lang)
                    dm_note += f"\n*(🎲 {re_info})*"
            except Exception as e:
                print(f"Auto-Rebalance Tasks Error (Manual): {e}")

        if self.message:
            await TrainingView(g_lang).update_embed(self.message)
        await interaction.followup.send(msg_text + dm_note, ephemeral=True)


class ParticipantManageView(discord.ui.View):
    def __init__(self, event_data, guild: discord.Guild, lang: str):
        super().__init__(timeout=120)
        self.event_data = event_data
        self.guild = guild
        self.custom_id = event_data[2]
        self.event_title = event_data[4]
        self.lang = lang

        self.select_user.placeholder = i18n.t(lang, "train_man_pick_user_ph")
        self.btn_add_guest.label = i18n.t(lang, "train_btn_guest_add")
        self.btn_remove_guest.label = i18n.t(lang, "train_btn_guest_rem")

    async def get_message(self):
        try:
            ch = self.guild.get_channel(int(self.event_data[0])) or await self.guild.fetch_channel(int(self.event_data[0]))
            return await ch.fetch_message(int(self.event_data[1]))
        except Exception:
            return None

    @discord.ui.select(cls=discord.ui.UserSelect, placeholder="1. Select member...", row=0)
    async def select_user(self, interaction: discord.Interaction, select: discord.ui.UserSelect):
        if not await _check_dashboard_auth(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        msg = await self.get_message()
        if not msg:
            await interaction.followup.send(i18n.t(self.lang, "train_err_msg_not_found"), ephemeral=True)
            return

        member = select.values[0]
        v = discord.ui.View(timeout=90)
        v.add_item(ManualStatusSelect(member, interaction.guild_id, self.custom_id, self.event_title, msg, self.lang))
        await interaction.followup.send(i18n.t(self.lang, "train_man_step2", mention=member.mention), view=v, ephemeral=True)

    @discord.ui.button(label="Add External Guest", style=discord.ButtonStyle.success, emoji="➕", row=1)
    async def btn_add_guest(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await _check_dashboard_auth(interaction):
            return
        msg = await self.get_message()
        await interaction.response.send_modal(GuestAddModal(interaction.guild_id, self.custom_id, self.event_title, msg, self.lang))

    @discord.ui.button(label="Remove External Guest", style=discord.ButtonStyle.danger, emoji="➖", row=1)
    async def btn_remove_guest(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await _check_dashboard_auth(interaction):
            return
        msg = await self.get_message()
        parts = data_manager.get_training_participants(interaction.guild_id, self.custom_id)
        guests = [(info["user_id"], name) for name, info in parts.items() if str(info["user_id"]).startswith("ext_")]

        if not guests:
            await interaction.response.send_message(i18n.t(self.lang, "train_err_no_ext_guests"), ephemeral=True)
            return

        v = discord.ui.View(timeout=90)
        v.add_item(GuestRemoveSelect(guests, interaction.guild_id, self.custom_id, msg, self.lang))
        await interaction.response.send_message(i18n.t(self.lang, "train_guest_rem_ph"), view=v, ephemeral=True)


class GuestDurationModal(discord.ui.Modal):
    def __init__(self, lang: str):
        super().__init__(title=i18n.t(lang, "train_g_dur_modal_title")[:45])
        self.lang = lang
        self.days = discord.ui.TextInput(label=i18n.t(lang, "train_g_dur_lbl")[:45], placeholder="14", required=True, max_length=3)
        self.add_item(self.days)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            d = max(0, int(self.days.value.strip()))
        except ValueError:
            await interaction.response.send_message(i18n.t(self.lang, "bonus_err_number"), ephemeral=True)
            return

        data_manager.set_guest_settings(interaction.guild.id, default_days=d)
        await interaction.response.send_message(i18n.t(self.lang, "train_g_dur_saved", days=d), ephemeral=True)


class GuestRoleAssignSelect(discord.ui.UserSelect):
    def __init__(self, lang: str):
        self.lang = lang
        super().__init__(placeholder=i18n.t(lang, "train_g_assign_ph"), max_values=1)

    async def callback(self, interaction: discord.Interaction):
        if not _has_role_perm(interaction, "manage_guests"):
            await interaction.response.send_message(i18n.t(self.lang, "no_permission"), ephemeral=True)
            return

        member = self.values[0]
        role_id, default_days = data_manager.get_guest_settings(interaction.guild.id)
        if not role_id:
            await interaction.response.send_message(i18n.t(self.lang, "guest_not_cfg"), ephemeral=True)
            return

        role = interaction.guild.get_role(int(role_id))
        if not role:
            await interaction.response.send_message(i18n.t(self.lang, "guest_not_cfg"), ephemeral=True)
            return

        g_lang = i18n.get_guild_lang(interaction.guild.id)
        try:
            await member.add_roles(role)
            if default_days > 0:
                expires_at = datetime.now() + timedelta(days=default_days)
                data_manager.add_active_guest(interaction.guild.id, member.id, expires_at)
                expiry_text = expires_at.strftime("%d.%m.%Y %H:%M")
            else:
                expiry_text = "Permanent"

            try:
                dm = discord.Embed(
                    title=i18n.t(g_lang, "guest_dm_approved_t"),
                    description=i18n.t(g_lang, "guest_dm_approved_d", guild=interaction.guild.name),
                    color=discord.Color.green()
                )
                if default_days > 0:
                    dm.add_field(name=i18n.t(g_lang, "guest_dm_exp"), value=expiry_text, inline=False)
                await member.send(embed=dm)
            except Exception:
                pass

            await interaction.response.send_message(
                i18n.t(self.lang, "train_g_assigned_ok", mention=member.mention, exp=expiry_text),
                ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message(i18n.t(self.lang, "train_err_bot_perm"), ephemeral=True)


class ActiveTrainingsSelect(discord.ui.Select):
    def __init__(self, action_type: str, options: list, lang: str, image_url: str = None):
        ph_map = {
            "edit": i18n.t(lang, "train_sel_edit_ph"),
            "manage": i18n.t(lang, "train_sel_manage_ph"),
            "cancel": i18n.t(lang, "train_sel_cancel_ph")
        }
        super().__init__(placeholder=ph_map[action_type], options=options)
        self.action_type = action_type
        self.lang = lang
        self.image_url = image_url

    async def callback(self, interaction: discord.Interaction):
        if not await _check_dashboard_auth(interaction):
            return
        event = data_manager.get_training_event_by_custom_id(interaction.guild_id, self.values[0])
        if not event:
            await interaction.response.send_message(i18n.t(self.lang, "train_err_msg_not_found"), ephemeral=True)
            return

        if self.action_type == "edit":
            await interaction.response.send_modal(EditTrainingModal(event, interaction.guild, self.lang, self.image_url))

        elif self.action_type == "manage":
            await interaction.response.send_message(
                f"👥 **{event[4]}**",
                view=ParticipantManageView(event, interaction.guild, self.lang),
                ephemeral=True
            )

        elif self.action_type == "cancel":
            await interaction.response.defer(ephemeral=True)
            cid = event[2]
            g_lang = i18n.get_guild_lang(interaction.guild_id)

            # Sofort Reminder & Aufgaben-Auslosung in der DB sperren (auch falls die Nachricht schon gelöscht wäre)
            data_manager.mark_training_reminder_sent(interaction.guild_id, cid)
            data_manager.mark_training_tasks_drawn(interaction.guild_id, cid)

            try:
                ch = interaction.guild.get_channel(int(event[0])) or await interaction.guild.fetch_channel(int(event[0]))
                msg = await ch.fetch_message(int(event[1]))
                embed = msg.embeds[0]

                already_canceled = (embed.title or "").startswith("❌")
                clean_training_name = re.sub(r"^❌\s*[^:]+:\s*", "", embed.title or "").strip() or (embed.title or "Training")

                embed.color = discord.Color.red()
                if not already_canceled:
                    embed.title = f"{i18n.t(g_lang, 'train_canceled_prefix')}{embed.title}"

                try:
                    conn = data_manager.get_main_db_connection(); c = conn.cursor()
                    c.execute("UPDATE training_events SET training_id=%s WHERE guild_id=%s AND custom_id=%s",
                              (embed.title, str(interaction.guild_id), str(cid)))
                    conn.commit(); c.close(); conn.close()
                except Exception:
                    pass

                view = TrainingView(g_lang)
                for c in view.children:
                    c.disabled = True
                await msg.edit(embed=embed, view=view)

                dm_summary = ""
                if not already_canceled:
                    participants = data_manager.get_training_participants(interaction.guild_id, cid)
                    guild = interaction.guild
                    guild_name = guild.name if guild else data_manager.BOT_NAME
                    settings = data_manager.get_server_settings(guild.id)
                    team_role_id = settings.get("team_role_id")
                    guest_role_id = settings.get("guest_role_id")
                    jump_line = i18n.t(g_lang, "train_jump_link", url=msg.jump_url)

                    dm_embed = discord.Embed(
                        title=i18n.t(g_lang, "train_guest_dm_canc_title"),
                        description=i18n.t(g_lang, "train_guest_dm_canc_desc", training=clean_training_name, guild=guild_name, jump=jump_line),
                        color=discord.Color.red(),
                        timestamp=datetime.now()
                    )
                    dm_embed.set_footer(text=f"ID: {cid} • {guild_name}")

                    sent_count, failed_count = 0, 0
                    seen_uids = set()

                    for info in participants.values():
                        uid = str(info.get("user_id", ""))
                        st = info.get("status", "")
                        if not uid.isdigit() or uid in seen_uids:
                            continue
                        if st not in ("Zusagen", "Interessiert", "Vielleicht"):
                            continue
                        seen_uids.add(uid)

                        member = guild.get_member(int(uid))
                        if not member:
                            try:
                                member = await guild.fetch_member(int(uid))
                            except Exception:
                                member = None

                        is_guest = False
                        if member:
                            has_team = bool(team_role_id and any(str(r.id) == str(team_role_id) for r in member.roles))
                            has_guest_role = bool(guest_role_id and any(str(r.id) == str(guest_role_id) for r in member.roles))
                            if (team_role_id and not has_team) or (has_guest_role and not has_team):
                                is_guest = True
                        elif st == "Interessiert":
                            is_guest = True

                        if not is_guest:
                            continue

                        target_user = member
                        if not target_user:
                            try:
                                target_user = interaction.client.get_user(int(uid)) or await interaction.client.fetch_user(int(uid))
                            except Exception:
                                target_user = None

                        if target_user:
                            try:
                                await target_user.send(embed=dm_embed)
                                sent_count += 1
                            except Exception:
                                failed_count += 1

                    if sent_count > 0 or failed_count > 0:
                        dm_summary = "\n" + i18n.t(self.lang, "train_cancel_dm_summary", sent=sent_count, failed=failed_count)

                await interaction.followup.send(i18n.t(self.lang, "train_canceled_ok") + dm_summary, ephemeral=True)
            except Exception as e:
                print(f"Cancel training error: {e}")
                await interaction.followup.send(i18n.t(self.lang, "train_err_msg_not_found"), ephemeral=True)


class TrainingMainMenu(discord.ui.View):
    def __init__(self, active_trainings, attached_image_url, lang: str, is_manage_guests_auth=False, is_bonus_manage_auth=False):
        super().__init__(timeout=300)
        self.attached_image_url = attached_image_url
        self.lang = lang

        self.btn_new.label = i18n.t(lang, "train_btn_new")
        self.btn_guest_duration.label = i18n.t(lang, "train_btn_guest_dur")

        def extract_id(item):
            return [int(p) if p.isdigit() else 0 for p in str(item[1]).split("-")]

        sorted_trainings = sorted(active_trainings, key=extract_id, reverse=True)
        opts, seen_cids = [], set()
        for tid, cid in sorted_trainings:
            safe_cid = str(cid) if cid else "0000"
            if safe_cid in seen_cids:
                continue
            seen_cids.add(safe_cid)
            opts.append(discord.SelectOption(label=str(tid or "Training")[:90], description=f"ID: {safe_cid}", value=safe_cid))
            if len(opts) >= 25:
                break

        if opts:
            self.add_item(ActiveTrainingsSelect("edit", opts, lang, self.attached_image_url))
            self.add_item(ActiveTrainingsSelect("manage", opts, lang))
            self.add_item(ActiveTrainingsSelect("cancel", opts, lang))

        if is_manage_guests_auth:
            self.add_item(GuestRoleAssignSelect(lang))

        if is_bonus_manage_auth:
            btn_tasks = discord.ui.Button(label=i18n.t(lang, "train_btn_bonus_tasks"), style=discord.ButtonStyle.primary, emoji="🧹", row=0)
            btn_tasks.callback = self._on_bonus_tasks
            self.add_item(btn_tasks)

    @discord.ui.button(label="New Training", style=discord.ButtonStyle.success, emoji="➕", row=0)
    async def btn_new(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await _check_dashboard_auth(interaction):
            return
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        await interaction.response.send_modal(CreateTrainingModal(u_lang, self.attached_image_url))

    @discord.ui.button(label="Guest Duration", style=discord.ButtonStyle.secondary, emoji="⏱️", row=0)
    async def btn_guest_duration(self, interaction: discord.Interaction, button: discord.ui.Button):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        if not _has_role_perm(interaction, "manage_guests"):
            await interaction.response.send_message(i18n.t(u_lang, "no_permission"), ephemeral=True)
            return
        await interaction.response.send_modal(GuestDurationModal(u_lang))

    async def _on_bonus_tasks(self, interaction: discord.Interaction):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        from commands.bonus import has_perm, get_recent_and_active_trainings, TrainerTrainingPickSelect
        if not has_perm(interaction, "bonus_manage"):
            await interaction.response.send_message(i18n.t(u_lang, "no_permission"), ephemeral=True)
            return
        trainings = get_recent_and_active_trainings(interaction.guild_id)
        if not trainings:
            await interaction.response.send_message(i18n.t(u_lang, "bonus_err_no_trainings"), ephemeral=True)
            return
        v = discord.ui.View(timeout=180)
        v.add_item(TrainerTrainingPickSelect(trainings, u_lang))
        await interaction.response.send_message(i18n.t(u_lang, "bonus_pick_train_prompt"), view=v, ephemeral=True)


# --- COG & HINTERGRUND-REMINDER ---
class Training(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(TrainingView())
        if not self.training_reminder_loop.is_running():
            self.training_reminder_loop.start()

    async def cog_unload(self):
        self.training_reminder_loop.cancel()

    @tasks.loop(minutes=5)
    async def training_reminder_loop(self):
        pending = data_manager.get_all_training_events()
        now = datetime.now()

        for guild_id, custom_id, title, channel_id, message_id, reminder_sent in pending:
            if reminder_sent:
                continue
            if not title or str(title).startswith("❌"):
                data_manager.mark_training_reminder_sent(guild_id, custom_id)
                continue

            event_time = _extract_datetime_from_title(str(title))
            if not event_time:
                continue

            settings = data_manager.get_server_settings(guild_id)
            rem_hours = float(settings.get("training_reminder_hours", 2.0))
            if rem_hours <= 0:
                continue

            dl_hours = float(settings.get("training_deadline_hours", 30.5))
            deadline = event_time - timedelta(hours=dl_hours)

            if now >= deadline:
                data_manager.mark_training_reminder_sent(guild_id, custom_id)
                continue

            if (deadline - timedelta(hours=rem_hours)) <= now < deadline:
                try:
                    ch = self.bot.get_channel(int(channel_id)) or await self.bot.fetch_channel(int(channel_id))
                    if not ch:
                        continue
                    msg = await ch.fetch_message(int(message_id))
                    if not msg.embeds:
                        continue

                    live_title = msg.embeds[0].title or ""
                    if live_title.startswith("❌"):
                        data_manager.mark_training_reminder_sent(guild_id, custom_id)
                        continue

                    guild = ch.guild
                    g_lang = i18n.get_guild_lang(guild.id)
                    allowed_role_ids = data_manager.get_allowed_roles(str(guild.id), "training_participate")
                    guest_role_id = settings.get("guest_role_id")

                    participants_data = data_manager.get_training_participants(guild.id, custom_id)
                    responded_ids = {
                        str(info["user_id"])
                        for info in participants_data.values()
                        if info["status"] in ("Zusagen", "Absagen", "Interessiert")
                    }

                    missing = []
                    for m in guild.members:
                        if m.bot or data_manager.is_member_observer(m):
                            continue
                        user_role_ids = {str(r.id) for r in m.roles}
                        if guest_role_id and str(guest_role_id) in user_role_ids:
                            continue

                        has_auth = (not allowed_role_ids) or bool(set(allowed_role_ids) & user_role_ids)
                        if has_auth and str(m.id) not in responded_ids:
                            missing.append(m.mention)

                    if missing:
                        await ch.send(
                            i18n.t(
                                g_lang, "train_reminder_msg",
                                title=live_title,
                                hours=_fmt_hours(rem_hours),
                                mentions=", ".join(missing)
                            ),
                            reference=msg
                        )

                    data_manager.mark_training_reminder_sent(guild_id, custom_id)
                except Exception as e:
                    print(f"Training reminder loop error ({guild_id}/{custom_id}): {e}")

    @training_reminder_loop.before_loop
    async def before_reminder_loop(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="training", description="Opens the Training Management Dashboard")
    @app_commands.describe(image="Optional image to attach when creating or editing a training")
    @app_commands.check(is_authorized_training)
    async def training(self, interaction: discord.Interaction, image: discord.Attachment = None):
        if not interaction.guild_id:
            await interaction.response.send_message(i18n.t("en", "server_only"), ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        image_url = image.url if image else None
        active_trainings = data_manager.get_active_trainings(interaction.guild_id)

        embed = discord.Embed(
            title=i18n.t(u_lang, "train_hub_title"),
            description=i18n.t(u_lang, "train_hub_desc"),
            color=discord.Color.blue()
        )
        embed.set_footer(text=i18n.t(u_lang, "train_hub_img_attached" if image_url else "train_hub_img_hint"))

        is_guest_auth = _has_role_perm(interaction, "manage_guests")
        b_cfg = data_manager.get_bonus_settings(interaction.guild_id)
        is_bonus_auth = bool(b_cfg.get("enabled", True)) and _has_role_perm(interaction, "bonus_manage")

        await interaction.followup.send(
            embed=embed,
            view=TrainingMainMenu(active_trainings, image_url, u_lang, is_guest_auth, is_bonus_auth),
            ephemeral=True
        )

    @training.error
    async def training_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.CheckFailure):
            await interaction.response.send_message(i18n.t(interaction, "no_permission"), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Training(bot))
