import discord
from discord import app_commands, ui
from discord.ext import commands, tasks
from datetime import datetime, timedelta
import random
import re
import data_manager
import i18n


# --- BERECHTIGUNGS-HELPER ---
def has_perm(interaction: discord.Interaction, perm_key: str) -> bool:
    if interaction.user.id in data_manager.DEVELOPER_IDS:
        return True
    if not interaction.guild_id or not isinstance(interaction.user, discord.Member):
        return False
    if perm_key == "bonus_mod" and interaction.user.guild_permissions.administrator:
        return True
    allowed = data_manager.get_allowed_roles(str(interaction.guild_id), perm_key)
    if allowed and (set(allowed) & {str(r.id) for r in interaction.user.roles}):
        return True
    return False


async def check_bonus_base_auth(interaction: discord.Interaction) -> bool:
    return any(has_perm(interaction, k) for k in ("bonus", "bonus_manage", "bonus_mod"))


def _parse_yes(val: str) -> bool:
    return val.strip().lower() in ("yes", "y", "ja", "j", "true", "1", "on", "an", "ano", "si", "sì", "はい")


def get_recent_and_active_trainings(guild_id: int, limit: int = 20) -> list[tuple[str, str]]:
    try:
        conn = data_manager.get_main_db_connection()
        c = conn.cursor()
        c.execute(
            "SELECT training_id, custom_id FROM training_events WHERE guild_id=%s ORDER BY custom_id DESC LIMIT %s",
            (str(guild_id), int(limit))
        )
        rows = c.fetchall()
        c.close()
        conn.close()
        if rows:
            return [(r[0], r[1]) for r in rows if r[0] and r[1]]
    except Exception:
        pass
    return data_manager.get_active_trainings(guild_id)


# --- TEAMMITGLIEDER & AUSLOSUNGS-ENGINE ---
def get_confirmed_team_members(guild: discord.Guild, training_custom_id: str) -> list[tuple[str, str]]:
    """Liefert [(user_id, display_name), ...] aller zugesagten Teammitglieder (gemäß konfigurierter team_role_id)."""
    parts = data_manager.get_training_participants(guild.id, training_custom_id)
    members_out = []
    seen = set()
    for _disp_name, info in parts.items():
        if info.get("status") != "Zusagen":
            continue
        uid = str(info.get("user_id", ""))
        if not uid.isdigit() or uid in seen:
            continue
        member = guild.get_member(int(uid))
        if member and not member.bot and not data_manager.is_member_observer(member) and data_manager.is_member_team(member):
            seen.add(uid)
            members_out.append((uid, member.display_name))
    return members_out


def get_applicable_tasks_for_guild(guild_id, member_count: int) -> list[str]:
    catalog = data_manager.get_bonus_task_catalog(guild_id)
    applicable = []
    seen = set()
    for item in catalog:
        t_name = item["task_name"].strip()
        if t_name and member_count >= int(item["min_members"]) and t_name not in seen:
            seen.add(t_name)
            applicable.append(t_name)
    return applicable


def build_training_tasks_embed_field(guild_id: str, training_custom_id: str) -> str | None:
    b_settings = data_manager.get_bonus_settings(guild_id)
    if not b_settings.get("enabled", True):
        return None
    tasks_list = data_manager.get_training_tasks(guild_id, training_custom_id)
    if not tasks_list:
        return None

    lang = i18n.get_guild_lang(guild_id)
    lines = []
    for t in tasks_list:
        if t["status"] == "done":
            icon = "✅"
            pts_txt = f" *(+{t['points_awarded']} {i18n.t(lang, 'bonus_pts_short')})*"
        elif t["status"] == "failed":
            icon = "❌"
            pts_txt = f" *({i18n.t(lang, 'bonus_task_failed_short')})*"
        else:
            icon = "🎲"
            pts_txt = ""
        mention = f"<@{t['user_id']}>" if str(t["user_id"]).isdigit() else f"**{t['user_name']}**"
        lines.append(f"{icon} **{t['task_name']}:** {mention}{pts_txt}")
    return "\n".join(lines)


async def refresh_training_message_embed(guild: discord.Guild, custom_id: str):
    ev = data_manager.get_training_event_by_custom_id(guild.id, custom_id)
    if not ev:
        return None
    try:
        ch = guild.get_channel(int(ev[0])) or await guild.fetch_channel(int(ev[0]))
        msg = await ch.fetch_message(int(ev[1]))
        from commands.training import TrainingView
        await TrainingView(i18n.get_guild_lang(guild.id)).update_embed(msg)
        return msg
    except Exception as e:
        print(f"Bonus Refresh Training Embed Error: {e}")
        return None


async def draw_or_rebalance_tasks_for_training(guild: discord.Guild, custom_id: str, lang: str = None,
                                               force_full_redraw: bool = False) -> tuple[bool, str]:
    use_lang = lang or i18n.get_guild_lang(guild.id)
    b_settings = data_manager.get_bonus_settings(guild.id)
    if not b_settings.get("enabled", True):
        return False, i18n.t(use_lang, "bonus_err_disabled")

    s_settings = data_manager.get_server_settings(guild.id)
    if not s_settings.get("team_role_id"):
        return False, i18n.t(use_lang, "team_role_missing_cfg")

    catalog = data_manager.get_bonus_task_catalog(guild.id)
    if not catalog:
        return False, i18n.t(use_lang, "bonus_draw_no_catalog")

    team_members = get_confirmed_team_members(guild, custom_id)
    min_req = max(1, int(b_settings.get("min_members_for_draw", 3)))

    if len(team_members) < min_req:
        data_manager.replace_pending_training_tasks(guild.id, custom_id, [], mark_drawn=force_full_redraw)
        await refresh_training_message_embed(guild, custom_id)
        return False, i18n.t(use_lang, "bonus_draw_not_enough_members", count=len(team_members), req=min_req)

    target_tasks = get_applicable_tasks_for_guild(guild.id, len(team_members))
    if not target_tasks:
        data_manager.replace_pending_training_tasks(guild.id, custom_id, [], mark_drawn=force_full_redraw)
        await refresh_training_message_embed(guild, custom_id)
        return False, i18n.t(use_lang, "bonus_draw_no_applicable_tasks", count=len(team_members))

    existing = data_manager.get_training_tasks(guild.id, custom_id)
    done_or_failed = [t for t in existing if t["status"] in ("done", "failed")]
    pending = [t for t in existing if t["status"] == "pending"]
    member_dict = {uid: uname for uid, uname in team_members}

    if not force_full_redraw and pending:
        current_names = [t["task_name"] for t in existing]
        still_valid_layout = (set(current_names) == set(target_tasks))
        dropped_tasks = [t for t in pending if t["user_id"] not in member_dict]

        if still_valid_layout and not dropped_tasks:
            return True, i18n.t(use_lang, "bonus_draw_still_valid")

        if still_valid_layout and dropped_tasks:
            kept_pending = [t for t in pending if t["user_id"] in member_dict]
            busy_uids = {t["user_id"] for t in kept_pending} | {t["user_id"] for t in done_or_failed}
            free_pool = [(uid, uname) for uid, uname in team_members if uid not in busy_uids]
            random.shuffle(free_pool)

            new_assignments = [(t["task_name"], t["user_id"], member_dict[t["user_id"]]) for t in kept_pending]
            fallback_pool = list(team_members)
            random.shuffle(fallback_pool)

            for dt in dropped_tasks:
                chosen = free_pool.pop(0) if free_pool else random.choice(fallback_pool)
                new_assignments.append((dt["task_name"], chosen[0], chosen[1]))

            data_manager.replace_pending_training_tasks(guild.id, custom_id, new_assignments, mark_drawn=True)
            await refresh_training_message_embed(guild, custom_id)
            return True, i18n.t(use_lang, "bonus_draw_rebalanced", count=len(dropped_tasks))

    locked_task_names = {t["task_name"] for t in done_or_failed}
    locked_uids = {t["user_id"] for t in done_or_failed}
    tasks_to_assign = [t for t in target_tasks if t not in locked_task_names]

    pool = [(uid, uname) for uid, uname in team_members if uid not in locked_uids]
    random.shuffle(pool)

    assignments = []
    for idx, t_name in enumerate(tasks_to_assign):
        if pool:
            chosen = pool[idx % len(pool)]
        else:
            chosen = random.choice(team_members)
        assignments.append((t_name, chosen[0], chosen[1]))

    data_manager.replace_pending_training_tasks(guild.id, custom_id, assignments, mark_drawn=True)
    await refresh_training_message_embed(guild, custom_id)
    return True, i18n.t(use_lang, "bonus_draw_success", count=len(assignments))


async def handle_streak_effects(guild: discord.Guild, user_id: str, old_streak: int, new_streak: int):
    if not guild or not str(user_id).isdigit():
        return
    settings = data_manager.get_bonus_settings(guild.id)
    min_req = max(1, int(settings["streak_role_min"]))
    role_id = settings["streak_role_id"]

    member = guild.get_member(int(user_id))
    if not member:
        try:
            member = await guild.fetch_member(int(user_id))
        except Exception:
            member = None
    if not member:
        return

    if role_id and str(role_id).isdigit():
        role = guild.get_role(int(role_id))
        if role:
            try:
                if new_streak >= min_req and role not in member.roles:
                    await member.add_roles(role, reason=f"{data_manager.BOT_NAME} Streak ({new_streak})")
                elif new_streak < min_req and role in member.roles:
                    await member.remove_roles(role, reason=f"{data_manager.BOT_NAME} Streak reset")
            except Exception as e:
                print(f"Streak Role Sync Error: {e}")

    if settings["announce_enabled"] and settings["announce_channel_id"]:
        crossed_threshold = (old_streak < min_req <= new_streak)
        milestone = (new_streak > min_req and new_streak > old_streak and new_streak % 5 == 0)
        if crossed_threshold or milestone:
            try:
                g_lang = i18n.get_guild_lang(guild.id)
                ch = guild.get_channel(int(settings["announce_channel_id"])) or await guild.fetch_channel(int(settings["announce_channel_id"]))
                if ch:
                    emb = discord.Embed(
                        title=i18n.t(g_lang, "bonus_ann_title"),
                        description=i18n.t(g_lang, "bonus_ann_desc", mention=member.mention, streak=new_streak),
                        color=discord.Color.orange(),
                        timestamp=datetime.now()
                    )
                    await ch.send(embed=emb)
            except Exception as e:
                print(f"Streak Announce Error: {e}")


# ==============================================================================
# 1. SPIELER-BEREICH: HAUPT-EMBED, SHOP & LEADERBOARD
# ==============================================================================
def build_bonus_main_embed(guild: discord.Guild, user: discord.Member, lang: str) -> discord.Embed:
    u_data = data_manager.get_bonus_user(guild.id, user.id)
    settings = data_manager.get_bonus_settings(guild.id)
    rewards = data_manager.get_bonus_rewards(guild.id)
    pts_lbl = i18n.t(lang, "bonus_pts_short")

    next_pts = min(u_data["streak"] + 1, settings["streak_cap"])
    embed = discord.Embed(
        title=i18n.t(lang, "bonus_main_title", guild=guild.name),
        description=i18n.t(lang, "bonus_main_desc"),
        color=discord.Color.gold()
    )
    embed.add_field(
        name=i18n.t(lang, "bonus_acc_title", name=user.display_name),
        value=i18n.t(
            lang, "bonus_acc_val",
            pts=u_data["points"],
            earned=u_data["total_earned"],
            streak=u_data["streak"],
            best=u_data["best_streak"],
            next_pts=next_pts,
            cap=settings["streak_cap"]
        ),
        inline=False
    )

    if rewards:
        rew_lines = [
            f"• **{r['name']}** — **`{r['cost']} {pts_lbl}`**\n  └ *{r['description']}*" if r["description"]
            else f"• **{r['name']}** — **`{r['cost']} {pts_lbl}`**"
            for r in rewards
        ]
        embed.add_field(name=i18n.t(lang, "bonus_shop_title"), value="\n".join(rew_lines)[:1024], inline=False)
    else:
        embed.add_field(name=i18n.t(lang, "bonus_shop_title"), value=i18n.t(lang, "bonus_shop_empty"), inline=False)

    if settings["streak_role_id"]:
        embed.set_footer(text=i18n.t(lang, "bonus_footer_role", min_s=settings["streak_role_min"]))
    else:
        embed.set_footer(text=i18n.t(lang, "bonus_footer_std"))
    return embed


class RedeemNoteModal(ui.Modal):
    def __init__(self, reward: dict, lang: str):
        super().__init__(title=i18n.t(lang, "bonus_redeem_modal_title", name=reward["name"][:25])[:45])
        self.reward = reward
        self.lang = lang
        self.note = ui.TextInput(
            label=i18n.t(lang, "bonus_redeem_note_lbl")[:45],
            style=discord.TextStyle.paragraph,
            placeholder=i18n.t(lang, "bonus_redeem_note_ph")[:100],
            required=True,
            max_length=240
        )
        self.add_item(self.note)

    async def on_submit(self, interaction: discord.Interaction):
        await execute_redemption(interaction, self.reward, self.note.value.strip(), self.lang)


async def execute_redemption(interaction: discord.Interaction, reward: dict, note_text: str, u_lang: str):
    await interaction.response.defer(ephemeral=True)
    ok, res = data_manager.redeem_bonus_reward(
        interaction.guild_id, interaction.user.id, interaction.user.display_name, reward["id"], note_text
    )
    if not ok:
        await interaction.followup.send(f"❌ {res}", ephemeral=True)
        return

    g_lang = i18n.get_guild_lang(interaction.guild_id)
    settings = data_manager.get_bonus_settings(interaction.guild_id)
    notify_emb = discord.Embed(
        title=i18n.t(g_lang, "bonus_log_redeem_title"),
        description=i18n.t(
            g_lang, "bonus_log_redeem_desc",
            mention=interaction.user.mention,
            name=interaction.user.display_name,
            reward=res["reward_name"],
            cost=res["cost"],
            rem=res["remaining_points"]
        ),
        color=discord.Color.green(),
        timestamp=datetime.now()
    )
    if note_text:
        notify_emb.add_field(name=i18n.t(g_lang, "bonus_log_note_fld"), value=note_text, inline=False)

    target_ch_id = settings.get("shop_log_channel_id") or settings.get("announce_channel_id")
    if target_ch_id and interaction.guild:
        try:
            ch = interaction.guild.get_channel(int(target_ch_id)) or await interaction.guild.fetch_channel(int(target_ch_id))
            if ch:
                await ch.send(embed=notify_emb)
        except Exception:
            pass

    await interaction.followup.send(
        i18n.t(u_lang, "bonus_redeem_success", reward=res["reward_name"], cost=res["cost"], rem=res["remaining_points"]),
        ephemeral=True
    )


class ShopRedeemSelect(ui.Select):
    def __init__(self, rewards: list[dict], user_points: int, lang: str):
        self.rewards_map = {str(r["id"]): r for r in rewards}
        self.lang = lang
        pts_lbl = i18n.t(lang, "bonus_pts_short")
        options = []
        for r in rewards[:25]:
            affordable = user_points >= r["cost"]
            emoji = "🎁" if affordable else "🔒"
            desc = (
                f"{r['cost']} {pts_lbl}"
                if affordable
                else i18n.t(lang, "bonus_shop_missing_pts", cost=r["cost"], diff=(r["cost"] - user_points))
            )
            options.append(discord.SelectOption(label=r["name"][:95], description=desc[:100], value=str(r["id"]), emoji=emoji))
        super().__init__(placeholder=i18n.t(lang, "bonus_shop_ph"), options=options, row=0)

    async def callback(self, interaction: discord.Interaction):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        if isinstance(interaction.user, discord.Member) and data_manager.is_member_observer(interaction.user):
            await interaction.response.send_message(i18n.t(u_lang, "observer_blocked"), ephemeral=True)
            return
        reward = self.rewards_map.get(self.values[0])
        if not reward:
            await interaction.response.send_message(i18n.t(u_lang, "bonus_err_reward_gone"), ephemeral=True)
            return
        u_data = data_manager.get_bonus_user(interaction.guild_id, interaction.user.id)
        if u_data["points"] < reward["cost"]:
            await interaction.response.send_message(
                i18n.t(u_lang, "bonus_err_not_enough_pts", have=u_data["points"], need=reward["cost"], name=reward["name"]),
                ephemeral=True
            )
            return
        if reward["requires_note"]:
            await interaction.response.send_modal(RedeemNoteModal(reward, u_lang))
        else:
            await execute_redemption(interaction, reward, "", u_lang)


# ==============================================================================
# 2. TRAINER-BEREICH (Berechtigung: bonus_manage)
# ==============================================================================
class ManualPointsModal(ui.Modal):
    def __init__(self, target_member: discord.Member, lang: str):
        super().__init__(title=i18n.t(lang, "bonus_man_modal_title")[:45])
        self.target_member = target_member
        self.lang = lang
        self.delta = ui.TextInput(label=i18n.t(lang, "bonus_man_delta_lbl")[:45], placeholder="+5 / -10", required=True, max_length=10)
        self.streak = ui.TextInput(label=i18n.t(lang, "bonus_man_streak_lbl")[:45], required=False, max_length=5)
        self.add_item(self.delta)
        self.add_item(self.streak)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            d_val = int(self.delta.value.strip().replace("+", ""))
            s_val = int(self.streak.value.strip()) if self.streak.value.strip() else None
            if s_val is not None and s_val < 0:
                raise ValueError()
        except ValueError:
            await interaction.response.send_message(i18n.t(self.lang, "bonus_err_number"), ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        old_u = data_manager.get_bonus_user(interaction.guild_id, self.target_member.id)
        res = data_manager.adjust_bonus_points_manual(interaction.guild_id, self.target_member.id, d_val, s_val)
        if not res:
            await interaction.followup.send(i18n.t(self.lang, "db_error"), ephemeral=True)
            return

        await handle_streak_effects(interaction.guild, str(self.target_member.id), old_u["streak"], res["streak"])
        await interaction.followup.send(
            i18n.t(self.lang, "bonus_man_saved", name=self.target_member.display_name, pts=res["points"], streak=res["streak"]),
            ephemeral=True
        )


class CustomTargetedTaskModal(ui.Modal):
    def __init__(self, guild: discord.Guild, custom_id: str, member: discord.Member, lang: str, parent_manage_view=None):
        super().__init__(title=i18n.t(lang, "bonus_assign_custom_title")[:45])
        self.guild = guild
        self.custom_id = custom_id
        self.member = member
        self.lang = lang
        self.parent_manage_view = parent_manage_view
        self.task_input = ui.TextInput(label=i18n.t(lang, "bonus_cat_name_lbl")[:45], required=True, max_length=100)
        self.add_item(self.task_input)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        t_name = self.task_input.value.strip()
        ok, msg = data_manager.assign_single_training_task(
            self.guild.id, self.custom_id, t_name, self.member.id, self.member.display_name
        )
        if not ok:
            await interaction.followup.send(f"❌ {msg}", ephemeral=True)
            return
        await refresh_training_message_embed(self.guild, self.custom_id)
        if self.parent_manage_view:
            self.parent_manage_view.rebuild_components()
            try:
                await self.parent_manage_view.host_interaction.edit_original_response(
                    embed=self.parent_manage_view.build_embed(), view=self.parent_manage_view
                )
            except Exception:
                pass
        await interaction.followup.send(
            i18n.t(self.lang, "bonus_assign_saved", task=t_name, mention=self.member.mention),
            ephemeral=True
        )


class TargetedTaskAssignView(ui.View):
    def __init__(self, guild: discord.Guild, custom_id: str, lang: str, parent_manage_view=None):
        super().__init__(timeout=180)
        self.guild = guild
        self.custom_id = custom_id
        self.lang = lang
        self.parent_manage_view = parent_manage_view

        catalog = data_manager.get_bonus_task_catalog(guild.id)
        cat_names = list(dict.fromkeys([c["task_name"] for c in catalog]))

        t_opts = [discord.SelectOption(label=t[:95], value=t[:95], default=(idx == 0)) for idx, t in enumerate(cat_names[:24])]
        t_opts.append(discord.SelectOption(
            label=i18n.t(lang, "bonus_assign_custom_opt")[:95],
            value="__CUSTOM__",
            emoji="✏️",
            default=(len(cat_names) == 0)
        ))
        self.chosen_task = cat_names[0] if cat_names else "__CUSTOM__"
        self.chosen_member: discord.Member | None = None

        self.task_sel = ui.Select(placeholder=i18n.t(lang, "bonus_assign_ph_task"), options=t_opts, row=0)
        self.task_sel.callback = self._on_task
        self.add_item(self.task_sel)

        self.user_sel = ui.UserSelect(placeholder=i18n.t(lang, "bonus_assign_ph_user"), max_values=1, row=1)
        self.user_sel.callback = self._on_user
        self.add_item(self.user_sel)

        btn_save = ui.Button(label=i18n.t(lang, "bonus_btn_targeted"), style=discord.ButtonStyle.success, emoji="📌", row=2)
        btn_save.callback = self._on_save
        self.add_item(btn_save)

    async def _on_task(self, i: discord.Interaction):
        self.chosen_task = self.task_sel.values[0]
        await i.response.defer()

    async def _on_user(self, i: discord.Interaction):
        self.chosen_member = self.user_sel.values[0]
        await i.response.defer()

    async def _on_save(self, i: discord.Interaction):
        if not self.chosen_member:
            await i.response.send_message(i18n.t(self.lang, "bonus_assign_err_user"), ephemeral=True)
            return
        if self.chosen_task == "__CUSTOM__":
            await i.response.send_modal(CustomTargetedTaskModal(self.guild, self.custom_id, self.chosen_member, self.lang, self.parent_manage_view))
            return

        await i.response.defer(ephemeral=True)
        ok, msg = data_manager.assign_single_training_task(
            self.guild.id, self.custom_id, self.chosen_task, self.chosen_member.id, self.chosen_member.display_name
        )
        if not ok:
            await i.followup.send(f"❌ {msg}", ephemeral=True)
            return
        await refresh_training_message_embed(self.guild, self.custom_id)
        if self.parent_manage_view:
            self.parent_manage_view.rebuild_components()
            try:
                await self.parent_manage_view.host_interaction.edit_original_response(
                    embed=self.parent_manage_view.build_embed(), view=self.parent_manage_view
                )
            except Exception:
                pass
        await i.followup.send(
            i18n.t(self.lang, "bonus_assign_saved", task=self.chosen_task, mention=self.chosen_member.mention),
            ephemeral=True
        )


class TaskEvaluateSelect(ui.Select):
    def __init__(self, tasks_rows: list[dict], completed_mode: bool, parent_view, lang: str):
        self.completed_mode = completed_mode
        self.parent_view = parent_view
        self.lang = lang
        emoji = "✅" if completed_mode else "❌"
        options = []
        for t in tasks_rows[:25]:
            if t["status"] == "done":
                st_lbl = f"✅ {i18n.t(lang, 'bonus_state_done')}"
            elif t["status"] == "failed":
                st_lbl = f"❌ {i18n.t(lang, 'bonus_state_failed')}"
            else:
                st_lbl = f"⏳ {i18n.t(lang, 'bonus_state_pending')}"
            options.append(discord.SelectOption(
                label=f"{t['task_name']} – {t['user_name']}"[:95],
                description=st_lbl[:100],
                value=str(t["id"]),
                emoji=emoji
            ))
        ph_key = "bonus_eval_ph_done" if completed_mode else "bonus_eval_ph_fail"
        super().__init__(placeholder=i18n.t(lang, ph_key), min_values=1, max_values=len(options), options=options)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        lines = []
        for tid_str in self.values:
            res = data_manager.evaluate_training_task(interaction.guild_id, int(tid_str), self.completed_mode)
            if not res or not res["changed"]:
                continue
            await handle_streak_effects(interaction.guild, res["user_id"], res["old_streak"], res["new_streak"])
            if self.completed_mode:
                lines.append(i18n.t(
                    self.lang, "bonus_eval_line_done",
                    name=res["user_name"], task=res["task_name"],
                    delta=res["points_delta"], streak=res["new_streak"], pts=res["new_points"]
                ))
            else:
                lines.append(i18n.t(self.lang, "bonus_eval_line_fail", name=res["user_name"], task=res["task_name"]))

        await refresh_training_message_embed(interaction.guild, self.parent_view.custom_id)
        emb = self.parent_view.build_embed()
        self.parent_view.rebuild_components()
        try:
            await self.parent_view.host_interaction.edit_original_response(embed=emb, view=self.parent_view)
        except Exception:
            pass

        await interaction.followup.send("\n".join(lines) if lines else i18n.t(self.lang, "bonus_eval_no_change"), ephemeral=True)


class TrainerTaskManageView(ui.View):
    def __init__(self, guild: discord.Guild, custom_id: str, training_title: str, host_interaction: discord.Interaction, lang: str):
        super().__init__(timeout=300)
        self.guild = guild
        self.custom_id = custom_id
        self.training_title = training_title
        self.host_interaction = host_interaction
        self.lang = lang
        self.rebuild_components()

    def build_embed(self) -> discord.Embed:
        team_members = get_confirmed_team_members(self.guild, self.custom_id)
        emb = discord.Embed(
            title=i18n.t(self.lang, "bonus_tr_title", title=self.training_title),
            description=i18n.t(self.lang, "bonus_tr_desc", count=len(team_members)),
            color=discord.Color.teal()
        )
        field_txt = build_training_tasks_embed_field(str(self.guild.id), self.custom_id)
        if field_txt:
            emb.add_field(name=i18n.t(self.lang, "bonus_tr_tasks_fld"), value=field_txt, inline=False)
        else:
            emb.add_field(name=i18n.t(self.lang, "bonus_tr_tasks_fld"), value=i18n.t(self.lang, "bonus_tr_tasks_empty"), inline=False)
        emb.set_footer(text=f"ID: {self.custom_id}")
        return emb

    def rebuild_components(self):
        self.clear_items()
        tasks_rows = data_manager.get_training_tasks(self.guild.id, self.custom_id)
        has_pending = any(t["status"] == "pending" for t in tasks_rows)

        if has_pending:
            btn_all_done = ui.Button(label=i18n.t(self.lang, "bonus_btn_all_done"), style=discord.ButtonStyle.success, emoji="✅", row=0)
            btn_all_done.callback = self._on_all_done
            self.add_item(btn_all_done)

        btn_draw = ui.Button(label=i18n.t(self.lang, "bonus_btn_draw"), style=discord.ButtonStyle.primary, emoji="🎲", row=0)
        btn_draw.callback = self._on_draw
        self.add_item(btn_draw)

        btn_assign = ui.Button(label=i18n.t(self.lang, "bonus_btn_targeted"), style=discord.ButtonStyle.secondary, emoji="📌", row=0)
        btn_assign.callback = self._on_targeted
        self.add_item(btn_assign)

        btn_manual_pts = ui.Button(label=i18n.t(self.lang, "bonus_btn_manual_pts"), style=discord.ButtonStyle.secondary, emoji="✏️", row=0)
        btn_manual_pts.callback = self._on_manual_pts
        self.add_item(btn_manual_pts)

        if tasks_rows:
            sel_done = TaskEvaluateSelect(tasks_rows, True, self, self.lang)
            sel_done.row = 1
            self.add_item(sel_done)

            sel_fail = TaskEvaluateSelect(tasks_rows, False, self, self.lang)
            sel_fail.row = 2
            self.add_item(sel_fail)

    async def _on_all_done(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        tasks_rows = data_manager.get_training_tasks(self.guild.id, self.custom_id)
        pending_rows = [t for t in tasks_rows if t["status"] == "pending"]

        lines = []
        for t in pending_rows:
            res = data_manager.evaluate_training_task(self.guild.id, int(t["id"]), True)
            if not res or not res["changed"]:
                continue
            await handle_streak_effects(self.guild, res["user_id"], res["old_streak"], res["new_streak"])
            lines.append(i18n.t(
                self.lang, "bonus_eval_line_done",
                name=res["user_name"], task=res["task_name"],
                delta=res["points_delta"], streak=res["new_streak"], pts=res["new_points"]
            ))

        await refresh_training_message_embed(self.guild, self.custom_id)
        self.rebuild_components()
        await interaction.edit_original_response(embed=self.build_embed(), view=self)
        await interaction.followup.send("\n".join(lines) if lines else i18n.t(self.lang, "bonus_eval_no_change"), ephemeral=True)

    async def _on_draw(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        ok, info = await draw_or_rebalance_tasks_for_training(self.guild, self.custom_id, lang=self.lang, force_full_redraw=True)
        self.rebuild_components()
        await interaction.edit_original_response(embed=self.build_embed(), view=self)
        await interaction.followup.send(f"{'✅' if ok else '⚠️'} {info}", ephemeral=True)

    async def _on_targeted(self, interaction: discord.Interaction):
        await interaction.response.send_message(
            i18n.t(self.lang, "bonus_assign_prompt"),
            view=TargetedTaskAssignView(self.guild, self.custom_id, self.lang, parent_manage_view=self),
            ephemeral=True
        )

    async def _on_manual_pts(self, interaction: discord.Interaction):
        v = ui.View(timeout=120)
        u_sel = ui.UserSelect(placeholder=i18n.t(self.lang, "bonus_man_pick_ph"), max_values=1)
        u_sel.callback = lambda inter: inter.response.send_modal(ManualPointsModal(u_sel.values[0], self.lang))
        v.add_item(u_sel)
        await interaction.response.send_message(i18n.t(self.lang, "bonus_man_pick_prompt"), view=v, ephemeral=True)


class TrainerTrainingPickSelect(ui.Select):
    def __init__(self, trainings: list[tuple[str, str]], lang: str):
        self.lang = lang
        def _sort_key(item):
            nums = re.findall(r"\d+", str(item[1]))
            return (int(nums[0]), int(nums[-1])) if len(nums) >= 2 else (0, 0)

        sorted_tr = sorted(trainings, key=_sort_key, reverse=True)
        opts, seen = [], set()
        for tid, cid in sorted_tr:
            if not cid or cid in seen:
                continue
            seen.add(cid)
            opts.append(discord.SelectOption(label=str(tid)[:95], description=f"ID: {cid}", value=f"{cid}|{tid}"[:100], emoji="🏃"))
            if len(opts) >= 25:
                break
        super().__init__(placeholder=i18n.t(lang, "bonus_pick_train_ph"), options=opts)

    async def callback(self, interaction: discord.Interaction):
        cid, tid = self.values[0].split("|", 1)
        m_view = TrainerTaskManageView(interaction.guild, cid, tid, interaction, self.lang)
        await interaction.response.edit_message(content=None, embed=m_view.build_embed(), view=m_view)


# ==============================================================================
# 3. MODERATIONS-BEREICH (Berechtigung: bonus_mod – inkl. eigenem Aufgaben-Katalog)
# ==============================================================================
class BonusSettingsModal(ui.Modal):
    def __init__(self, current: dict, parent_view, lang: str):
        super().__init__(title=i18n.t(lang, "bonus_cfg_modal_title")[:45])
        self.parent_view = parent_view
        self.lang = lang

        self.en_input = ui.TextInput(
            label=i18n.t(lang, "bonus_cfg_enabled_lbl")[:45],
            default="yes" if current["enabled"] else "no",
            required=True, max_length=10
        )
        self.auto_input = ui.TextInput(
            label=i18n.t(lang, "bonus_cfg_autodraw_lbl")[:45],
            default="yes" if current["auto_draw"] else "no",
            required=True, max_length=10
        )
        self.min_mem_input = ui.TextInput(
            label=i18n.t(lang, "bonus_cfg_minmem_lbl")[:45],
            default=str(current["min_members_for_draw"]),
            required=True, max_length=3
        )
        self.cap_input = ui.TextInput(
            label=i18n.t(lang, "bonus_cfg_cap_lbl")[:45],
            default=str(current["streak_cap"]),
            required=True, max_length=3
        )
        self.role_min_ch = ui.TextInput(
            label=i18n.t(lang, "bonus_cfg_rolemin_ann_lbl")[:45],
            default=f"{current['streak_role_min']} | {'yes' if current['announce_enabled'] else 'no'}",
            required=True, max_length=20
        )
        for item in (self.en_input, self.auto_input, self.min_mem_input, self.cap_input, self.role_min_ch):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            mm = max(1, int(self.min_mem_input.value.strip()))
            cap = max(1, int(self.cap_input.value.strip()))
            parts = [p.strip() for p in self.role_min_ch.value.split("|")]
            r_min = max(1, int(parts[0]))
            ann_en = _parse_yes(parts[1]) if len(parts) > 1 else True
        except ValueError:
            await interaction.response.send_message(i18n.t(self.lang, "bonus_err_number"), ephemeral=True)
            return

        data_manager.update_bonus_settings(
            interaction.guild_id,
            enabled=_parse_yes(self.en_input.value),
            auto_draw=_parse_yes(self.auto_input.value),
            min_members_for_draw=mm,
            streak_cap=cap,
            streak_role_min=r_min,
            announce_enabled=ann_en
        )
        await interaction.response.edit_message(embed=self.parent_view.build_embed(interaction.guild), view=self.parent_view)


class CatalogTaskModal(ui.Modal):
    def __init__(self, parent_cat_view, mod_view, lang: str, existing: dict = None):
        t_key = "bonus_cat_edit_title" if existing else "bonus_cat_add_title"
        super().__init__(title=i18n.t(lang, t_key)[:45])
        self.parent_cat_view = parent_cat_view
        self.mod_view = mod_view
        self.lang = lang
        self.existing = existing

        self.t_name = ui.TextInput(
            label=i18n.t(lang, "bonus_cat_name_lbl")[:45],
            default=existing["task_name"] if existing else "",
            required=True, max_length=100
        )
        self.t_min = ui.TextInput(
            label=i18n.t(lang, "bonus_cat_min_lbl")[:45],
            default=str(existing["min_members"]) if existing else "3",
            required=True, max_length=3
        )
        self.add_item(self.t_name)
        self.add_item(self.t_min)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            min_m = max(1, int(self.t_min.value.strip()))
        except ValueError:
            await interaction.response.send_message(i18n.t(self.lang, "bonus_err_number"), ephemeral=True)
            return

        tid = self.existing["id"] if self.existing else None
        data_manager.save_bonus_catalog_task(interaction.guild_id, self.t_name.value.strip(), min_m, task_id=tid)
        self.parent_cat_view.rebuild(interaction.guild_id)
        await interaction.response.edit_message(embed=self.parent_cat_view.build_embed(interaction.guild_id), view=self.parent_cat_view)
        if self.mod_view and self.mod_view.host_interaction:
            try:
                await self.mod_view.host_interaction.edit_original_response(
                    embed=self.mod_view.build_embed(interaction.guild), view=self.mod_view
                )
            except Exception:
                pass


class TaskCatalogManageView(ui.View):
    def __init__(self, guild_id: int, lang: str, mod_view=None):
        super().__init__(timeout=240)
        self.lang = lang
        self.mod_view = mod_view
        self.rebuild(guild_id)

    def build_embed(self, guild_id: int) -> discord.Embed:
        catalog = data_manager.get_bonus_task_catalog(guild_id)
        emb = discord.Embed(
            title=i18n.t(self.lang, "bonus_cat_hub_title"),
            description=i18n.t(self.lang, "bonus_cat_hub_desc"),
            color=discord.Color.teal()
        )
        if catalog:
            lines = [
                i18n.t(self.lang, "bonus_cat_line", name=c["task_name"], min_m=c["min_members"])
                for c in catalog
            ]
            emb.add_field(name=i18n.t(self.lang, "bonus_cat_list_fld", count=len(catalog)), value="\n".join(lines)[:1024], inline=False)
        else:
            emb.add_field(name=i18n.t(self.lang, "bonus_cat_list_fld", count=0), value=i18n.t(self.lang, "bonus_cat_empty"), inline=False)
        return emb

    def rebuild(self, guild_id: int):
        self.clear_items()
        catalog = data_manager.get_bonus_task_catalog(guild_id)

        b_add = ui.Button(label=i18n.t(self.lang, "bonus_cat_btn_add"), style=discord.ButtonStyle.success, emoji="➕", row=0)
        b_add.callback = lambda inter: inter.response.send_modal(CatalogTaskModal(self, self.mod_view, self.lang, existing=None))
        self.add_item(b_add)

        if catalog:
            opts_edit = [
                discord.SelectOption(label=f"{c['task_name']} (>={c['min_members']})"[:95], value=str(c["id"]), emoji="✏️")
                for c in catalog[:25]
            ]
            s_edit = ui.Select(placeholder=i18n.t(self.lang, "bonus_cat_ph_edit"), options=opts_edit, row=1)
            s_edit.callback = self._on_edit
            self.add_item(s_edit)

            opts_del = [
                discord.SelectOption(label=f"{c['task_name']} (>={c['min_members']})"[:95], value=str(c["id"]), emoji="🗑️")
                for c in catalog[:25]
            ]
            s_del = ui.Select(placeholder=i18n.t(self.lang, "bonus_cat_ph_del"), options=opts_del, row=2)
            s_del.callback = self._on_del
            self.add_item(s_del)

    async def _on_edit(self, interaction: discord.Interaction):
        tid = int(interaction.data["values"][0])
        catalog = data_manager.get_bonus_task_catalog(interaction.guild_id)
        target = next((c for c in catalog if c["id"] == tid), None)
        if not target:
            return
        await interaction.response.send_modal(CatalogTaskModal(self, self.mod_view, self.lang, existing=target))

    async def _on_del(self, interaction: discord.Interaction):
        tid = int(interaction.data["values"][0])
        data_manager.delete_bonus_catalog_task(interaction.guild_id, tid)
        self.rebuild(interaction.guild_id)
        await interaction.response.edit_message(embed=self.build_embed(interaction.guild_id), view=self)
        if self.mod_view and self.mod_view.host_interaction:
            try:
                await self.mod_view.host_interaction.edit_original_response(
                    embed=self.mod_view.build_embed(interaction.guild), view=self.mod_view
                )
            except Exception:
                pass


class RewardEditModal(ui.Modal):
    def __init__(self, parent_view, lang: str, existing: dict = None):
        t_key = "bonus_rew_edit_title" if existing else "bonus_rew_add_title"
        super().__init__(title=i18n.t(lang, t_key)[:45])
        self.parent_view = parent_view
        self.lang = lang
        self.existing = existing

        self.r_name = ui.TextInput(label=i18n.t(lang, "bonus_rew_name_lbl")[:45], default=existing["name"] if existing else "", required=True, max_length=95)
        self.r_cost = ui.TextInput(label=i18n.t(lang, "bonus_rew_cost_lbl")[:45], default=str(existing["cost"]) if existing else "", required=True, max_length=8)
        self.r_desc = ui.TextInput(label=i18n.t(lang, "bonus_rew_desc_lbl")[:45], default=existing["description"] if existing else "", style=discord.TextStyle.paragraph, required=False, max_length=240)
        self.r_note = ui.TextInput(label=i18n.t(lang, "bonus_rew_note_lbl")[:45], default=("yes" if existing["requires_note"] else "no") if existing else "yes", required=True, max_length=10)
        for item in (self.r_name, self.r_cost, self.r_desc, self.r_note):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            cost = int(self.r_cost.value.strip())
            if cost <= 0:
                raise ValueError()
        except ValueError:
            await interaction.response.send_message(i18n.t(self.lang, "bonus_err_number"), ephemeral=True)
            return

        rid = self.existing["id"] if self.existing else None
        data_manager.save_bonus_reward(
            interaction.guild_id, self.r_name.value.strip(), cost,
            self.r_desc.value.strip(), _parse_yes(self.r_note.value), reward_id=rid
        )
        self.parent_view.rebuild(interaction.guild_id)
        await interaction.response.edit_message(embed=self.parent_view.build_embed(interaction.guild), view=self.parent_view)


class BonusModerationView(ui.View):
    def __init__(self, guild_id: int, lang: str, host_interaction: discord.Interaction = None):
        super().__init__(timeout=300)
        self.lang = lang
        self.host_interaction = host_interaction
        self.rebuild(guild_id)

    def build_embed(self, guild: discord.Guild) -> discord.Embed:
        s = data_manager.get_bonus_settings(guild.id)
        rewards = data_manager.get_bonus_rewards(guild.id)
        catalog = data_manager.get_bonus_task_catalog(guild.id)
        na = i18n.t(self.lang, "not_configured")
        pts_lbl = i18n.t(self.lang, "bonus_pts_short")

        role_txt = f"<@&{s['streak_role_id']}>" if s["streak_role_id"] else f"`{na}`"
        ann_ch_txt = f"<#{s['announce_channel_id']}>" if s["announce_channel_id"] else f"`{na}`"
        shop_ch_txt = f"<#{s['shop_log_channel_id']}>" if s["shop_log_channel_id"] else f"`{na}`"

        emb = discord.Embed(title=i18n.t(self.lang, "bonus_mod_title"), color=discord.Color.dark_gold())
        emb.add_field(
            name=i18n.t(self.lang, "bonus_mod_cfg_fld"),
            value=i18n.t(
                self.lang, "bonus_mod_cfg_val",
                en="✅" if s["enabled"] else "❌",
                auto="✅" if s["auto_draw"] else "❌",
                min_m=s["min_members_for_draw"],
                cap=s["streak_cap"],
                role=role_txt,
                r_min=s["streak_role_min"],
                ann_ch=ann_ch_txt,
                ann_en="✅" if s["announce_enabled"] else "❌",
                shop_ch=shop_ch_txt
            ),
            inline=False
        )

        cat_txt = "\n".join(
            i18n.t(self.lang, "bonus_cat_line", name=c["task_name"], min_m=c["min_members"])
            for c in catalog
        )
        emb.add_field(
            name=i18n.t(self.lang, "bonus_cat_list_fld", count=len(catalog)),
            value=cat_txt[:1024] if cat_txt else i18n.t(self.lang, "bonus_cat_empty"),
            inline=False
        )

        rew_txt = "\n".join(f"• **`{r['cost']} {pts_lbl}`** — **{r['name']}**" for r in rewards)
        emb.add_field(
            name=i18n.t(self.lang, "bonus_mod_rew_fld", count=len(rewards)),
            value=rew_txt[:1024] if rew_txt else i18n.t(self.lang, "bonus_shop_empty"),
            inline=False
        )
        return emb

    def rebuild(self, guild_id: int):
        self.clear_items()
        rewards = data_manager.get_bonus_rewards(guild_id)
        pts_lbl = i18n.t(self.lang, "bonus_pts_short")

        b_cfg = ui.Button(label=i18n.t(self.lang, "bonus_mod_btn_rules"), style=discord.ButtonStyle.primary, emoji="🔥", row=0)
        b_cfg.callback = self._on_cfg
        self.add_item(b_cfg)

        b_tasks = ui.Button(label=i18n.t(self.lang, "bonus_mod_btn_tasks"), style=discord.ButtonStyle.primary, emoji="🧹", row=0)
        b_tasks.callback = self._on_tasks_catalog
        self.add_item(b_tasks)

        b_add = ui.Button(label=i18n.t(self.lang, "bonus_mod_btn_rew_add"), style=discord.ButtonStyle.success, emoji="➕", row=0)
        b_add.callback = lambda inter: inter.response.send_modal(RewardEditModal(self, self.lang, existing=None))
        self.add_item(b_add)

        if rewards:
            b_del = ui.Button(label=i18n.t(self.lang, "bonus_mod_btn_rew_del"), style=discord.ButtonStyle.danger, emoji="🗑️", row=0)
            b_del.callback = self._on_open_delete_reward
            self.add_item(b_del)

        b_clr = ui.Button(label=i18n.t(self.lang, "bonus_mod_btn_reset_ch"), style=discord.ButtonStyle.secondary, emoji="🔄", row=0)
        b_clr.callback = self._on_clear_targets
        self.add_item(b_clr)

        r_sel = ui.RoleSelect(placeholder=i18n.t(self.lang, "bonus_mod_ph_role"), max_values=1, row=1)
        r_sel.callback = self._on_role_pick
        self.add_item(r_sel)

        c_ann_sel = ui.ChannelSelect(placeholder=i18n.t(self.lang, "bonus_mod_ph_ann_ch"), channel_types=[discord.ChannelType.text], max_values=1, row=2)
        c_ann_sel.callback = self._on_announce_channel_pick
        self.add_item(c_ann_sel)

        c_shop_sel = ui.ChannelSelect(placeholder=i18n.t(self.lang, "bonus_mod_ph_shop_ch"), channel_types=[discord.ChannelType.text], max_values=1, row=3)
        c_shop_sel.callback = self._on_shop_channel_pick
        self.add_item(c_shop_sel)

        if rewards:
            opts_edit = [
                discord.SelectOption(label=f"{r['name']} ({r['cost']} {pts_lbl})"[:95], value=str(r["id"]), emoji="✏️")
                for r in rewards[:25]
            ]
            s_edit = ui.Select(placeholder=i18n.t(self.lang, "bonus_mod_ph_rew_edit"), options=opts_edit, row=4)
            s_edit.callback = self._on_edit_reward
            self.add_item(s_edit)

    async def _on_cfg(self, i: discord.Interaction):
        curr = data_manager.get_bonus_settings(i.guild_id)
        await i.response.send_modal(BonusSettingsModal(curr, self, self.lang))

    async def _on_tasks_catalog(self, i: discord.Interaction):
        cat_view = TaskCatalogManageView(i.guild_id, self.lang, mod_view=self)
        await i.response.send_message(embed=cat_view.build_embed(i.guild_id), view=cat_view, ephemeral=True)

    async def _on_open_delete_reward(self, i: discord.Interaction):
        rewards = data_manager.get_bonus_rewards(i.guild_id)
        if not rewards:
            return
        pts_lbl = i18n.t(self.lang, "bonus_pts_short")
        opts_del = [
            discord.SelectOption(label=f"{r['name']} ({r['cost']} {pts_lbl})"[:95], value=str(r["id"]), emoji="🗑️")
            for r in rewards[:25]
        ]
        v = ui.View(timeout=120)
        sel = ui.Select(placeholder=i18n.t(self.lang, "bonus_mod_ph_rew_del"), options=opts_del)
        mod_parent = self

        async def _do_del(inter: discord.Interaction):
            data_manager.delete_bonus_reward(inter.guild_id, int(sel.values[0]))
            mod_parent.rebuild(inter.guild_id)
            if mod_parent.host_interaction:
                try:
                    await mod_parent.host_interaction.edit_original_response(
                        embed=mod_parent.build_embed(inter.guild), view=mod_parent
                    )
                except Exception:
                    pass
            await inter.response.edit_message(content=i18n.t(self.lang, "bonus_rew_deleted"), view=None)

        sel.callback = _do_del
        v.add_item(sel)
        await i.response.send_message(i18n.t(self.lang, "bonus_mod_ph_rew_del"), view=v, ephemeral=True)

    async def _on_clear_targets(self, i: discord.Interaction):
        data_manager.update_bonus_settings(i.guild_id, streak_role_id=None, announce_channel_id=None, shop_log_channel_id=None)
        await i.response.edit_message(embed=self.build_embed(i.guild), view=self)

    async def _on_role_pick(self, i: discord.Interaction):
        data_manager.update_bonus_settings(i.guild_id, streak_role_id=str(i.data["values"][0]))
        await i.response.edit_message(embed=self.build_embed(i.guild), view=self)

    async def _on_announce_channel_pick(self, i: discord.Interaction):
        data_manager.update_bonus_settings(i.guild_id, announce_channel_id=str(i.data["values"][0]))
        await i.response.edit_message(embed=self.build_embed(i.guild), view=self)

    async def _on_shop_channel_pick(self, i: discord.Interaction):
        data_manager.update_bonus_settings(i.guild_id, shop_log_channel_id=str(i.data["values"][0]))
        await i.response.edit_message(embed=self.build_embed(i.guild), view=self)

    async def _on_edit_reward(self, i: discord.Interaction):
        rid = int(i.data["values"][0])
        rewards = data_manager.get_bonus_rewards(i.guild_id)
        target = next((r for r in rewards if r["id"] == rid), None)
        if target:
            await i.response.send_modal(RewardEditModal(self, self.lang, existing=target))


# ==============================================================================
# 4. HAUPT-VIEW FÜR /bonus & HINTERGRUND-LOOP
# ==============================================================================
class BonusMainView(ui.View):
    def __init__(self, guild_id: int, user_id: int, can_manage: bool, can_mod: bool, lang: str):
        super().__init__(timeout=300)
        self.lang = lang
        rewards = data_manager.get_bonus_rewards(guild_id)
        u_data = data_manager.get_bonus_user(guild_id, user_id)

        if rewards:
            self.add_item(ShopRedeemSelect(rewards, u_data["points"], lang))

        btn_lb = ui.Button(label=i18n.t(lang, "bonus_btn_leaderboard"), style=discord.ButtonStyle.primary, emoji="🏆", row=1)
        btn_lb.callback = self._on_leaderboard
        self.add_item(btn_lb)

        btn_ref = ui.Button(label=i18n.t(lang, "btn_refresh"), style=discord.ButtonStyle.secondary, emoji="🔄", row=1)
        btn_ref.callback = self._on_refresh
        self.add_item(btn_ref)

        if can_manage:
            btn_tr = ui.Button(label=i18n.t(lang, "bonus_btn_trainer"), style=discord.ButtonStyle.success, emoji="🎯", row=2)
            btn_tr.callback = self._on_trainer
            self.add_item(btn_tr)

        if can_mod:
            btn_mod = ui.Button(label=i18n.t(lang, "bonus_btn_mod"), style=discord.ButtonStyle.danger, emoji="⚙️", row=2)
            btn_mod.callback = self._on_mod
            self.add_item(btn_mod)

    async def _on_refresh(self, interaction: discord.Interaction):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        can_manage = has_perm(interaction, "bonus_manage")
        can_mod = has_perm(interaction, "bonus_mod")
        new_view = BonusMainView(interaction.guild_id, interaction.user.id, can_manage, can_mod, u_lang)
        await interaction.response.edit_message(embed=build_bonus_main_embed(interaction.guild, interaction.user, u_lang), view=new_view)

    async def _on_leaderboard(self, interaction: discord.Interaction):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        rows = data_manager.get_bonus_leaderboard(interaction.guild_id, limit=15)
        emb = discord.Embed(title=i18n.t(u_lang, "bonus_lb_title"), color=discord.Color.gold())
        if not rows:
            emb.description = i18n.t(u_lang, "bonus_lb_empty")
        else:
            medals = ["🥇", "🥈", "🥉"]
            lines = []
            for idx, (uid, pts, streak, best, earned) in enumerate(rows):
                rank = medals[idx] if idx < 3 else f"`#{idx + 1}`"
                streak_str = f" • 🔥 `{streak}`" if streak > 0 else ""
                lines.append(i18n.t(
                    u_lang, "bonus_lb_line",
                    rank=rank, uid=uid, pts=pts, streak_str=streak_str, earned=earned, best=best
                ))
            emb.description = "\n".join(lines)
        await interaction.response.send_message(embed=emb, ephemeral=True)

    async def _on_trainer(self, interaction: discord.Interaction):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        if not has_perm(interaction, "bonus_manage"):
            await interaction.response.send_message(i18n.t(u_lang, "no_permission"), ephemeral=True)
            return
        trainings = get_recent_and_active_trainings(interaction.guild_id)
        if not trainings:
            await interaction.response.send_message(i18n.t(u_lang, "bonus_err_no_trainings"), ephemeral=True)
            return
        v = ui.View(timeout=180)
        v.add_item(TrainerTrainingPickSelect(trainings, u_lang))
        await interaction.response.send_message(i18n.t(u_lang, "bonus_pick_train_prompt"), view=v, ephemeral=True)

    async def _on_mod(self, interaction: discord.Interaction):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        if not has_perm(interaction, "bonus_mod"):
            await interaction.response.send_message(i18n.t(u_lang, "no_permission"), ephemeral=True)
            return
        mod_view = BonusModerationView(interaction.guild_id, u_lang, host_interaction=interaction)
        await interaction.response.send_message(embed=mod_view.build_embed(interaction.guild), view=mod_view, ephemeral=True)


class Bonus(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        if not self.auto_draw_tasks_loop.is_running():
            self.auto_draw_tasks_loop.start()

    async def cog_unload(self):
        self.auto_draw_tasks_loop.cancel()

    @tasks.loop(minutes=5)
    async def auto_draw_tasks_loop(self):
        """Lost automatisch Trainingsaufgaben aus, sobald die servereigene Trainings-Deadline erreicht ist (sofern auto_draw auf dem Server aktiviert ist)."""
        pending_events = data_manager.get_trainings_pending_task_draw()
        now = datetime.now()

        for title, custom_id, guild_id, channel_id, message_id in pending_events:
            if not title or not custom_id or not guild_id:
                continue
            if str(title).startswith("❌"):
                data_manager.mark_training_tasks_drawn(guild_id, custom_id)
                continue

            b_settings = data_manager.get_bonus_settings(guild_id)
            if not b_settings.get("enabled", True) or not b_settings.get("auto_draw", False):
                continue

            m = re.search(r'(\d{1,2}\.\d{1,2}\.\d{4}\s+\d{1,2}:\d{2})', str(title))
            if not m:
                continue
            try:
                event_time = datetime.strptime(m.group(1), "%d.%m.%Y %H:%M")
            except ValueError:
                continue

            s_settings = data_manager.get_server_settings(guild_id)
            dl_hours = float(s_settings.get("training_deadline_hours", 30.5))
            deadline = event_time - timedelta(hours=dl_hours)

            if now < deadline:
                continue
            if now > event_time + timedelta(hours=4):
                data_manager.mark_training_tasks_drawn(guild_id, custom_id)
                continue

            guild = self.bot.get_guild(int(guild_id)) if str(guild_id).isdigit() else None
            if not guild:
                continue

            try:
                ch = guild.get_channel(int(channel_id)) or await guild.fetch_channel(int(channel_id))
                msg = await ch.fetch_message(int(message_id))
                if msg.embeds and (msg.embeds[0].title or "").startswith("❌"):
                    data_manager.mark_training_tasks_drawn(guild_id, custom_id)
                    continue
            except Exception:
                continue

            await draw_or_rebalance_tasks_for_training(guild, custom_id, force_full_redraw=True)
            data_manager.mark_training_tasks_drawn(guild_id, custom_id)

    @auto_draw_tasks_loop.before_loop
    async def before_auto_draw(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="bonus", description="Opens the Bonus & Streak System (Points, Shop, Leaderboard & Tasks)")
    @app_commands.check(check_bonus_base_auth)
    async def bonus(self, interaction: discord.Interaction):
        if not interaction.guild:
            await interaction.response.send_message(i18n.t("en", "server_only"), ephemeral=True)
            return

        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        b_settings = data_manager.get_bonus_settings(interaction.guild_id)
        can_manage = has_perm(interaction, "bonus_manage")
        can_mod = has_perm(interaction, "bonus_mod")

        if not b_settings.get("enabled", True) and not can_mod:
            await interaction.response.send_message(i18n.t(u_lang, "bonus_err_disabled"), ephemeral=True)
            return

        view = BonusMainView(interaction.guild_id, interaction.user.id, can_manage, can_mod, u_lang)
        embed = build_bonus_main_embed(interaction.guild, interaction.user, u_lang)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @bonus.error
    async def bonus_error(self, interaction: discord.Interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            await interaction.response.send_message(i18n.t(interaction, "no_permission"), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Bonus(bot))
