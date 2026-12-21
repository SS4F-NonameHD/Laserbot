import discord
from discord import ui
from discord.ext import commands
import datetime
import re
import data_manager
import i18n

CATEGORY_EMOJIS = {
    "hotel": "🏨",
    "car": "🚗",
    "fee": "🏆",
    "other": "🍕"
}


def get_cat_info(lang: str, cat_key: str) -> tuple[str, str]:
    emoji = CATEGORY_EMOJIS.get(cat_key, "💰")
    i18n_key = f"exp_cat_{cat_key}"
    label = i18n.t(lang, i18n_key) if cat_key in CATEGORY_EMOJIS else cat_key
    return emoji, label


def get_guild_currency_spec(guild_id) -> tuple[str, str, int, str]:
    s = data_manager.get_server_settings(guild_id)
    code = s.get("currency", "EUR")
    if code not in data_manager.SUPPORTED_CURRENCIES:
        code = "EUR"
    sym, dec, pos = data_manager.SUPPORTED_CURRENCIES[code]
    return code, sym, dec, pos


def fmt_money(guild_id, minor_units: int) -> str:
    _code, sym, dec, pos = get_guild_currency_spec(guild_id)
    lang = i18n.get_guild_lang(guild_id)
    if dec == 0:
        num_str = f"{int(minor_units):,}"
    else:
        val = minor_units / (10 ** dec)
        num_str = f"{val:.{dec}f}"
        if lang in ("de", "cs", "it"):
            num_str = num_str.replace(".", ",")
    return f"{sym}{num_str}" if pos == "before" else f"{num_str} {sym}"


def parse_money_to_minor(guild_id, raw: str) -> int | None:
    _code, sym, dec, _pos = get_guild_currency_spec(guild_id)
    cleaned = raw
    for token in (sym, "€", "$", "£", "¥", "Kč", "CHF", "EUR", "USD", "CZK", "JPY", "GBP", " "):
        cleaned = cleaned.replace(token, "")
    cleaned = cleaned.strip().replace(",", ".")
    if dec == 0:
        if not re.match(r"^\d+$", cleaned):
            return None
        val = int(cleaned)
    else:
        if not re.match(rf"^\d+(\.\d{{1,{dec}}})?$", cleaned):
            return None
        val = round(float(cleaned) * (10 ** dec))
    return val if val > 0 else None


def is_orga_user(interaction: discord.Interaction) -> bool:
    if interaction.user.id in data_manager.DEVELOPER_IDS:
        return True
    if interaction.guild_id and isinstance(interaction.user, discord.Member):
        if interaction.user.guild_permissions.administrator:
            return True
        allowed = data_manager.get_allowed_roles(str(interaction.guild_id), "orgateam")
        if allowed and set(allowed) & {str(r.id) for r in interaction.user.roles}:
            return True
    return False


def get_clean_guest_name(raw_name: str) -> str:
    for prefix in ("Gast: ", "Guest: "):
        if raw_name.startswith(prefix):
            return raw_name[len(prefix):]
    return raw_name


def get_tourn_participants_list(guild_id, tourn_id: str) -> list[tuple[str, str]]:
    parts = data_manager.get_tournament_participants(guild_id, tourn_id)
    res = []
    seen = set()
    for disp_name, info in parts.items():
        if info.get("status") != "Zusagen":
            continue
        uid = str(info.get("user_id"))
        if uid in seen:
            continue
        seen.add(uid)
        res.append((uid, get_clean_guest_name(disp_name)))
    return res


def build_public_expense_fields(guild_id, tourn_id: str) -> list[tuple[str, str, bool]]:
    lang = i18n.get_guild_lang(guild_id)
    expenses, settlements = data_manager.get_tournament_expenses_full(guild_id, tourn_id)
    if not expenses and not settlements:
        return []

    transfers, _names, onsite_items = data_manager.calculate_tournament_net_debts(expenses, settlements)
    split_items = [e for e in expenses if e["payment_mode"] != "onsite"]
    fields = []

    posten_lines = []
    for e in split_items:
        emoji, _ = get_cat_info(lang, e["category"])
        count = len(e["shares"])
        paid_info = i18n.t(lang, "exp_pub_paid_by", payer=e["payer_name"], count=count)
        posten_lines.append(
            f"{emoji} **{e['title']}** — `{fmt_money(guild_id, e['total_cents'])}` *({paid_info})*"
        )
    for e in onsite_items:
        emoji, _ = get_cat_info(lang, e["category"])
        statuses = [
            f"{'✅' if sh['onsite_paid'] else '🏨'} {sh['user_name']} (`{fmt_money(guild_id, sh['share_cents'])}`)"
            for sh in e["shares"]
        ]
        posten_lines.append(
            f"{emoji} **{e['title']}** *({i18n.t(lang, 'exp_pub_onsite_tag')})*:\n    └ " + ", ".join(statuses)
        )

    if posten_lines:
        val = "\n".join(posten_lines)
        if len(val) > 1020:
            val = val[:1015] + "\n..."
        fields.append((i18n.t(lang, "exp_pub_items_field"), val, False))

    if split_items or settlements:
        if transfers:
            t_lines = [
                f"⏳ **{t['from_name']}** ➔ **{t['to_name']}**: `{fmt_money(guild_id, t['cents'])}`"
                for t in transfers
            ]
            t_val = "\n".join(t_lines)
            if len(t_val) > 1020:
                t_val = t_val[:1015] + "\n..."
        else:
            t_val = i18n.t(lang, "exp_pub_all_settled")
        fields.append((i18n.t(lang, "exp_pub_net_field"), t_val, False))

    return fields


def build_ephemeral_expense_embed(guild_id, tourn_id: str, event_title: str, viewer_id: str, lang: str = "en") -> discord.Embed:
    expenses, settlements = data_manager.get_tournament_expenses_full(guild_id, tourn_id)
    transfers, _names, onsite_items = data_manager.calculate_tournament_net_debts(expenses, settlements)

    clean_title = (event_title or "").replace("\u200b", "").strip()
    embed = discord.Embed(
        title=i18n.t(lang, "exp_eph_title", title=clean_title),
        color=discord.Color.gold()
    )
    embed.set_footer(text=i18n.t(lang, "exp_eph_footer", cid=tourn_id))

    if not expenses and not settlements:
        embed.description = i18n.t(lang, "exp_eph_empty")
        return embed

    my_to_pay = [t for t in transfers if t["from_id"] == str(viewer_id)]
    my_to_get = [t for t in transfers if t["to_id"] == str(viewer_id)]
    my_onsite = [
        (e["title"], sh["share_cents"])
        for e in onsite_items
        for sh in e["shares"]
        if sh["user_id"] == str(viewer_id) and not sh["onsite_paid"]
    ]

    personal_lines = []
    for t in my_to_pay:
        personal_lines.append(i18n.t(lang, "exp_eph_my_pay", name=t["to_name"], amt=fmt_money(guild_id, t["cents"])))
    for t in my_to_get:
        personal_lines.append(i18n.t(lang, "exp_eph_my_get", name=t["from_name"], amt=fmt_money(guild_id, t["cents"])))
    for title_on, cents_on in my_onsite:
        personal_lines.append(i18n.t(lang, "exp_eph_my_onsite", title=title_on, amt=fmt_money(guild_id, cents_on)))

    if not personal_lines:
        personal_lines.append(i18n.t(lang, "exp_eph_my_clear"))

    embed.add_field(name=i18n.t(lang, "exp_eph_my_title"), value="\n".join(personal_lines)[:1024], inline=False)

    split_items = [e for e in expenses if e["payment_mode"] != "onsite"]
    if split_items or settlements:
        if transfers:
            net_txt = "\n".join(
                f"⏳ **{t['from_name']}** ➔ **{t['to_name']}**: `{fmt_money(guild_id, t['cents'])}`"
                for t in transfers
            )
        else:
            net_txt = i18n.t(lang, "exp_pub_all_settled")
        embed.add_field(name=i18n.t(lang, "exp_eph_net_title"), value=net_txt[:1024], inline=False)

    exp_lines = []
    for e in expenses:
        emoji, _ = get_cat_info(lang, e["category"])
        if e["payment_mode"] == "onsite":
            sh_txt = ", ".join(
                f"{'✅' if s['onsite_paid'] else '🏨'} {s['user_name']} ({fmt_money(guild_id, s['share_cents'])})"
                for s in e["shares"]
            )
            exp_lines.append(f"`#{e['id']}` {emoji} **{e['title']}** *({i18n.t(lang, 'exp_eph_onsite_short')})* — {sh_txt}")
        else:
            sh_names = ", ".join(f"{s['user_name']} ({fmt_money(guild_id, s['share_cents'])})" for s in e["shares"])
            exp_lines.append(
                f"`#{e['id']}` {emoji} **{e['title']}** — `{fmt_money(guild_id, e['total_cents'])}` *({e['payer_name']})*\n"
                f"  └ {i18n.t(lang, 'exp_eph_shares_lbl')}: {sh_names}"
            )
    if exp_lines:
        joined = "\n".join(exp_lines)
        if len(joined) > 1020:
            joined = joined[:1015] + "\n..."
        embed.add_field(name=i18n.t(lang, "exp_eph_items_title"), value=joined, inline=False)

    if settlements:
        st_lines = [
            f"✅ **{s['from_name']}** ➔ **{s['to_name']}**: `{fmt_money(guild_id, s['amount_cents'])}`"
            for s in settlements[-10:]
        ]
        embed.add_field(name=i18n.t(lang, "exp_eph_settled_title"), value="\n".join(st_lines)[:1024], inline=False)

    return embed


async def refresh_main_tournament_message(main_msg: discord.Message):
    if not main_msg or not main_msg.guild:
        return
    try:
        from commands.tournaments import TournamentView
        g_lang = i18n.get_guild_lang(main_msg.guild.id)
        await TournamentView(g_lang).update_embed(main_msg)
    except Exception as e:
        print(f"Expense Embed Sync Error: {e}")


class ExpenseAmountModal(ui.Modal):
    def __init__(self, guild_id, u_lang: str, tourn_id: str, event_title: str, main_msg: discord.Message,
                 category: str, payment_mode: str, payer_id: str, payer_name: str,
                 beneficiaries: list[tuple[str, str]]):
        m_title = i18n.t(u_lang, "exp_modal_title_onsite" if payment_mode == "onsite" else "exp_modal_title_split")
        super().__init__(title=m_title[:45])
        self.guild_id = guild_id
        self.u_lang = u_lang
        self.tourn_id = tourn_id
        self.event_title = event_title
        self.main_msg = main_msg
        self.category = category
        self.payment_mode = payment_mode
        self.payer_id = payer_id
        self.payer_name = payer_name
        self.beneficiaries = beneficiaries

        curr_code, _sym, dec, _pos = get_guild_currency_spec(guild_id)
        self.example_val = "5000" if dec == 0 else ("120,00" if u_lang in ("de", "cs", "it") else "120.00")

        self.exp_title = ui.TextInput(
            label=i18n.t(u_lang, "exp_modal_lbl_title")[:45],
            placeholder=i18n.t(u_lang, "exp_modal_ph_title")[:100],
            required=True,
            max_length=80
        )
        self.amount_input = ui.TextInput(
            label=i18n.t(u_lang, "exp_modal_lbl_amt", curr=curr_code, example=self.example_val)[:45],
            placeholder=self.example_val,
            required=True,
            max_length=20
        )
        self.calc_type = ui.TextInput(
            label=i18n.t(u_lang, "exp_modal_lbl_calc")[:45],
            default="total",
            required=True,
            max_length=20
        )
        self.add_item(self.exp_title)
        self.add_item(self.amount_input)
        self.add_item(self.calc_type)

    async def on_submit(self, interaction: discord.Interaction):
        minor = parse_money_to_minor(self.guild_id, self.amount_input.value)
        if not minor:
            await interaction.response.send_message(
                i18n.t(self.u_lang, "exp_err_invalid_amt", example=self.example_val),
                ephemeral=True
            )
            return

        ctype = self.calc_type.value.strip().lower()
        is_per_person = ctype in (
            "per_person", "per person", "pro_person", "pro person",
            "einzeln", "pp", "p", "person", "osoba", "1人あたり"
        )

        count = len(self.beneficiaries)
        shares = []
        if is_per_person:
            total_minor = minor * count
            for uid, uname in self.beneficiaries:
                shares.append((uid, uname, minor))
        else:
            total_minor = minor
            base = minor // count
            rem = minor % count
            for idx, (uid, uname) in enumerate(self.beneficiaries):
                shares.append((uid, uname, base + (1 if idx < rem else 0)))

        await interaction.response.defer(ephemeral=True)

        exp_id = data_manager.create_tournament_expense(
            guild_id=interaction.guild_id,
            custom_id=self.tourn_id,
            title=self.exp_title.value.strip(),
            category=self.category,
            payer_id=self.payer_id,
            payer_name=self.payer_name,
            total_cents=total_minor,
            payment_mode=self.payment_mode,
            created_by=interaction.user.id,
            shares=shares
        )

        if not exp_id:
            await interaction.followup.send(i18n.t(self.u_lang, "db_error"), ephemeral=True)
            return

        await refresh_main_tournament_message(self.main_msg)

        g_lang = i18n.get_guild_lang(interaction.guild_id)
        emoji, cat_name = get_cat_info(g_lang, self.category)
        clean_event = (self.event_title or "").replace("\u200b", "").strip()
        jump_line = i18n.t(g_lang, "exp_jump_tournament", url=self.main_msg.jump_url) if self.main_msg else ""

        dm_sent = 0
        for uid, _uname, s_minor in shares:
            if not str(uid).isdigit() or str(uid) == str(interaction.user.id):
                continue
            if self.payment_mode == "split" and str(uid) == str(self.payer_id):
                continue

            if self.payment_mode == "onsite":
                dm_title = i18n.t(g_lang, "exp_dm_onsite_title", event=clean_event)
                dm_desc = i18n.t(
                    g_lang, "exp_dm_onsite_desc",
                    event=clean_event, emoji=emoji, title=self.exp_title.value.strip(),
                    cat=cat_name, amt=fmt_money(interaction.guild_id, s_minor), jump=jump_line
                )
                dm_color = discord.Color.blue()
            else:
                dm_title = i18n.t(g_lang, "exp_dm_split_title", event=clean_event)
                dm_desc = i18n.t(
                    g_lang, "exp_dm_split_desc",
                    event=clean_event, emoji=emoji, title=self.exp_title.value.strip(),
                    cat=cat_name, payer=self.payer_name,
                    amt=fmt_money(interaction.guild_id, s_minor),
                    total=fmt_money(interaction.guild_id, total_minor),
                    jump=jump_line
                )
                dm_color = discord.Color.gold()

            dm_emb = discord.Embed(title=dm_title, description=dm_desc, color=dm_color, timestamp=datetime.datetime.now())
            guild_label = interaction.guild.name if interaction.guild else data_manager.BOT_NAME
            dm_emb.set_footer(text=f"ID: {self.tourn_id} • {guild_label}")

            try:
                target_user = interaction.client.get_user(int(uid)) or await interaction.client.fetch_user(int(uid))
                if target_user:
                    await target_user.send(embed=dm_emb)
                    dm_sent += 1
            except Exception:
                pass

        await interaction.followup.send(
            i18n.t(
                self.u_lang, "exp_saved_msg",
                title=self.exp_title.value.strip(),
                amt=fmt_money(interaction.guild_id, total_minor),
                count=count,
                dms=dm_sent
            ),
            ephemeral=True
        )


class AddExpenseSetupView(ui.View):
    def __init__(self, guild_id, u_lang: str, tourn_id: str, event_title: str, main_msg: discord.Message,
                 invoker: discord.Member, participants: list[tuple[str, str]]):
        super().__init__(timeout=180)
        self.guild_id = guild_id
        self.u_lang = u_lang
        self.tourn_id = tourn_id
        self.event_title = event_title
        self.main_msg = main_msg
        self.participants = participants
        self.p_dict = {uid: name for uid, name in participants}

        self.category = "hotel"
        self.payment_mode = "split"
        self.payer_id = str(invoker.id)
        self.payer_name = get_clean_guest_name(invoker.display_name)
        self.selected_beneficiaries: list[str] = []

        cat_opts = [
            discord.SelectOption(label=i18n.t(u_lang, "exp_cat_hotel"), value="hotel", emoji="🏨", default=True),
            discord.SelectOption(label=i18n.t(u_lang, "exp_cat_car"), value="car", emoji="🚗"),
            discord.SelectOption(label=i18n.t(u_lang, "exp_cat_fee"), value="fee", emoji="🏆"),
            discord.SelectOption(label=i18n.t(u_lang, "exp_cat_other"), value="other", emoji="🍕")
        ]
        self.cat_sel = ui.Select(placeholder=i18n.t(u_lang, "exp_ph_cat"), options=cat_opts, row=0)
        self.cat_sel.callback = self._on_cat
        self.add_item(self.cat_sel)

        mode_opts = [
            discord.SelectOption(
                label=i18n.t(u_lang, "exp_mode_split_lbl")[:95],
                description=i18n.t(u_lang, "exp_mode_split_desc")[:100],
                value="split", emoji="💸", default=True
            ),
            discord.SelectOption(
                label=i18n.t(u_lang, "exp_mode_onsite_lbl")[:95],
                description=i18n.t(u_lang, "exp_mode_onsite_desc")[:100],
                value="onsite", emoji="🏨"
            )
        ]
        self.mode_sel = ui.Select(placeholder=i18n.t(u_lang, "exp_ph_mode"), options=mode_opts, row=1)
        self.mode_sel.callback = self._on_mode
        self.add_item(self.mode_sel)

        ben_opts = [
            discord.SelectOption(
                label=i18n.t(u_lang, "exp_all_committed", count=len(participants))[:95],
                description=i18n.t(u_lang, "exp_all_committed_desc")[:100],
                value="__ALL__", emoji="👥"
            )
        ]
        for uid, uname in participants[:24]:
            ben_opts.append(discord.SelectOption(label=uname[:95], value=uid, emoji="👤"))

        self.ben_sel = ui.Select(
            placeholder=i18n.t(u_lang, "exp_ph_ben"),
            min_values=1,
            max_values=len(ben_opts),
            options=ben_opts,
            row=2
        )
        self.ben_sel.callback = self._on_ben
        self.add_item(self.ben_sel)

        payer_opts = [
            discord.SelectOption(
                label=i18n.t(u_lang, "exp_me_payer", name=self.payer_name)[:95],
                value=self.payer_id, emoji="💳", default=True
            )
        ]
        seen_p = {self.payer_id}
        for uid, uname in participants:
            if uid in seen_p:
                continue
            seen_p.add(uid)
            payer_opts.append(discord.SelectOption(label=uname[:95], value=uid, emoji="👤"))
            if len(payer_opts) >= 25:
                break

        self.payer_sel = ui.Select(placeholder=i18n.t(u_lang, "exp_ph_payer"), options=payer_opts, row=3)
        self.payer_sel.callback = self._on_payer
        self.add_item(self.payer_sel)

        btn_next = ui.Button(label=i18n.t(u_lang, "exp_btn_next_modal"), style=discord.ButtonStyle.success, emoji="➡️", row=4)
        btn_next.callback = self._on_next
        self.add_item(btn_next)

    async def _on_cat(self, i: discord.Interaction):
        self.category = self.cat_sel.values[0]
        await i.response.defer()

    async def _on_mode(self, i: discord.Interaction):
        self.payment_mode = self.mode_sel.values[0]
        await i.response.defer()

    async def _on_ben(self, i: discord.Interaction):
        if "__ALL__" in self.ben_sel.values:
            self.selected_beneficiaries = [uid for uid, _ in self.participants]
        else:
            self.selected_beneficiaries = list(self.ben_sel.values)
        await i.response.defer()

    async def _on_payer(self, i: discord.Interaction):
        pid = self.payer_sel.values[0]
        self.payer_id = pid
        if pid == str(i.user.id):
            self.payer_name = get_clean_guest_name(i.user.display_name)
        else:
            self.payer_name = self.p_dict.get(pid, f"User {pid}")
        await i.response.defer()

    async def _on_next(self, i: discord.Interaction):
        if not self.selected_beneficiaries:
            await i.response.send_message(i18n.t(self.u_lang, "exp_err_pick_ben"), ephemeral=True)
            return
        chosen_tuples = [(uid, self.p_dict.get(uid, f"User {uid}")) for uid in self.selected_beneficiaries]
        await i.response.send_modal(
            ExpenseAmountModal(
                guild_id=self.guild_id,
                u_lang=self.u_lang,
                tourn_id=self.tourn_id,
                event_title=self.event_title,
                main_msg=self.main_msg,
                category=self.category,
                payment_mode=self.payment_mode,
                payer_id=self.payer_id,
                payer_name=self.payer_name,
                beneficiaries=chosen_tuples
            )
        )


class SettleDebtSelect(ui.Select):
    def __init__(self, guild_id, u_lang: str, tourn_id: str, event_title: str, main_msg: discord.Message,
                 transfers: list[dict], onsite_items: list[dict], viewer_id: str, is_orga: bool):
        self.guild_id = guild_id
        self.u_lang = u_lang
        self.tourn_id = tourn_id
        self.event_title = event_title
        self.main_msg = main_msg
        self.transfers = transfers

        options = []
        for idx, t in enumerate(transfers):
            if is_orga or viewer_id in (t["from_id"], t["to_id"]):
                amt_str = fmt_money(guild_id, t["cents"])
                if viewer_id == t["from_id"]:
                    lbl = i18n.t(u_lang, "exp_settle_paid_to", name=t["to_name"], amt=amt_str)
                    desc = i18n.t(u_lang, "exp_settle_paid_desc")
                elif viewer_id == t["to_id"]:
                    lbl = i18n.t(u_lang, "exp_settle_recv_from", name=t["from_name"], amt=amt_str)
                    desc = i18n.t(u_lang, "exp_settle_recv_desc")
                else:
                    lbl = i18n.t(u_lang, "exp_settle_orga", frm=t["from_name"], to=t["to_name"], amt=amt_str)
                    desc = i18n.t(u_lang, "exp_settle_paid_desc")
                options.append(discord.SelectOption(label=lbl[:95], description=desc[:100], value=f"NET|{idx}", emoji="💸"))
            if len(options) >= 20:
                break

        for e in onsite_items:
            for sh in e["shares"]:
                if is_orga or viewer_id == sh["user_id"] or viewer_id == e["created_by"]:
                    state_txt = i18n.t(u_lang, "exp_settle_onsite_open" if sh["onsite_paid"] else "exp_settle_onsite_paid")
                    emoji = "↩️" if sh["onsite_paid"] else "🏨"
                    lbl = f"[{i18n.t(u_lang, 'exp_eph_onsite_short')}] {e['title']} – {sh['user_name']} ({fmt_money(guild_id, sh['share_cents'])})"
                    options.append(discord.SelectOption(
                        label=lbl[:95],
                        description=state_txt[:100],
                        value=f"ONSITE|{e['id']}|{sh['user_id']}",
                        emoji=emoji
                    ))
                if len(options) >= 25:
                    break
            if len(options) >= 25:
                break

        super().__init__(placeholder=i18n.t(u_lang, "exp_ph_settle"), options=options)

    async def callback(self, interaction: discord.Interaction):
        val = self.values[0]
        await interaction.response.defer(ephemeral=True)
        g_lang = i18n.get_guild_lang(interaction.guild_id)

        if val.startswith("NET|"):
            idx = int(val.split("|")[1])
            if idx >= len(self.transfers):
                await interaction.followup.send(i18n.t(self.u_lang, "exp_settle_outdated"), ephemeral=True)
                return
            t = self.transfers[idx]
            ok = data_manager.add_tournament_settlement(
                guild_id=interaction.guild_id,
                custom_id=self.tourn_id,
                from_id=t["from_id"],
                from_name=t["from_name"],
                to_id=t["to_id"],
                to_name=t["to_name"],
                amount_cents=t["cents"],
                confirmed_by=interaction.user.id
            )
            if not ok:
                await interaction.followup.send(i18n.t(self.u_lang, "db_error"), ephemeral=True)
                return

            await refresh_main_tournament_message(self.main_msg)

            other_id = t["to_id"] if str(interaction.user.id) == t["from_id"] else t["from_id"]
            amt_str = fmt_money(interaction.guild_id, t["cents"])
            if str(other_id).isdigit() and str(other_id) != str(interaction.user.id):
                clean_event = (self.event_title or "").replace("\u200b", "").strip()
                dm_emb = discord.Embed(
                    title=i18n.t(g_lang, "exp_dm_settled_title", event=clean_event),
                    description=i18n.t(
                        g_lang, "exp_dm_settled_desc",
                        actor=interaction.user.display_name, amt=amt_str,
                        frm=t["from_name"], to=t["to_name"], event=clean_event
                    ),
                    color=discord.Color.green(),
                    timestamp=datetime.datetime.now()
                )
                try:
                    u = interaction.client.get_user(int(other_id)) or await interaction.client.fetch_user(int(other_id))
                    if u:
                        await u.send(embed=dm_emb)
                except Exception:
                    pass

            await interaction.followup.send(
                i18n.t(self.u_lang, "exp_settle_done", frm=t["from_name"], to=t["to_name"], amt=amt_str),
                ephemeral=True
            )

        elif val.startswith("ONSITE|"):
            _, eid_str, uid_str = val.split("|", 2)
            new_state = data_manager.toggle_onsite_share_paid(interaction.guild_id, int(eid_str), uid_str)
            if new_state is None:
                await interaction.followup.send(i18n.t(self.u_lang, "db_error"), ephemeral=True)
                return
            await refresh_main_tournament_message(self.main_msg)
            await interaction.followup.send(
                i18n.t(self.u_lang, "exp_onsite_toggled_paid" if new_state else "exp_onsite_toggled_open"),
                ephemeral=True
            )


class DeleteExpenseOrSettlementSelect(ui.Select):
    def __init__(self, guild_id, u_lang: str, tourn_id: str, main_msg: discord.Message,
                 expenses: list[dict], settlements: list[dict], viewer_id: str, is_orga: bool):
        self.guild_id = guild_id
        self.u_lang = u_lang
        self.tourn_id = tourn_id
        self.main_msg = main_msg

        options = []
        for e in expenses:
            if is_orga or viewer_id in (e["payer_id"], e["created_by"]):
                lbl = i18n.t(u_lang, "exp_del_exp_lbl", id=e["id"], title=e["title"], amt=fmt_money(guild_id, e["total_cents"]))
                options.append(discord.SelectOption(
                    label=lbl[:95],
                    description=e["payer_name"][:100],
                    value=f"EXP|{e['id']}",
                    emoji="🗑️"
                ))
            if len(options) >= 20:
                break

        for s in settlements:
            if is_orga or viewer_id in (s["from_id"], s["to_id"], s["confirmed_by"]):
                lbl = i18n.t(u_lang, "exp_del_set_lbl", frm=s["from_name"], to=s["to_name"], amt=fmt_money(guild_id, s["amount_cents"]))
                options.append(discord.SelectOption(
                    label=lbl[:95],
                    value=f"SET|{s['id']}",
                    emoji="↩️"
                ))
            if len(options) >= 25:
                break

        super().__init__(placeholder=i18n.t(u_lang, "exp_ph_delete"), options=options)

    async def callback(self, interaction: discord.Interaction):
        kind, raw_id = self.values[0].split("|", 1)
        await interaction.response.defer(ephemeral=True)
        if kind == "EXP":
            ok = data_manager.delete_tournament_expense(interaction.guild_id, int(raw_id))
            msg = i18n.t(self.u_lang, "exp_del_exp_done", id=raw_id) if ok else i18n.t(self.u_lang, "db_error")
        else:
            ok = data_manager.delete_tournament_settlement(interaction.guild_id, int(raw_id))
            msg = i18n.t(self.u_lang, "exp_del_set_done") if ok else i18n.t(self.u_lang, "db_error")

        await refresh_main_tournament_message(self.main_msg)
        await interaction.followup.send(msg, ephemeral=True)


class ExpenseDashboardView(ui.View):
    def __init__(self, guild_id, tourn_id: str, event_title: str, main_msg: discord.Message, lang: str = "en"):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.tourn_id = tourn_id
        self.event_title = event_title
        self.main_msg = main_msg
        self.lang = lang

        self.btn_add.label = i18n.t(lang, "exp_btn_add")
        self.btn_settle.label = i18n.t(lang, "exp_btn_settle")
        self.btn_delete.label = i18n.t(lang, "exp_btn_delete")
        self.btn_refresh.label = i18n.t(lang, "btn_refresh")

    @ui.button(label="Add Expense", style=discord.ButtonStyle.success, emoji="➕", row=0)
    async def btn_add(self, interaction: discord.Interaction, button: ui.Button):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        if isinstance(interaction.user, discord.Member) and data_manager.is_member_observer(interaction.user):
            await interaction.response.send_message(i18n.t(u_lang, "observer_blocked"), ephemeral=True)
            return

        participants = get_tourn_participants_list(interaction.guild_id, self.tourn_id)
        is_orga = is_orga_user(interaction)
        invoker_is_part = any(uid == str(interaction.user.id) for uid, _ in participants)

        if not (is_orga or invoker_is_part):
            await interaction.response.send_message(i18n.t(u_lang, "exp_err_only_part"), ephemeral=True)
            return

        if not participants:
            await interaction.response.send_message(i18n.t(u_lang, "exp_err_no_parts"), ephemeral=True)
            return

        setup_view = AddExpenseSetupView(interaction.guild_id, u_lang, self.tourn_id, self.event_title, self.main_msg, interaction.user, participants)
        await interaction.response.send_message(i18n.t(u_lang, "exp_setup_prompt"), view=setup_view, ephemeral=True)

    @ui.button(label="Mark Payment", style=discord.ButtonStyle.primary, emoji="💸", row=0)
    async def btn_settle(self, interaction: discord.Interaction, button: ui.Button):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        expenses, settlements = data_manager.get_tournament_expenses_full(interaction.guild_id, self.tourn_id)
        transfers, _names, onsite_items = data_manager.calculate_tournament_net_debts(expenses, settlements)
        is_orga = is_orga_user(interaction)
        viewer_id = str(interaction.user.id)

        sel = SettleDebtSelect(
            interaction.guild_id, u_lang, self.tourn_id, self.event_title,
            self.main_msg, transfers, onsite_items, viewer_id, is_orga
        )
        if not sel.options:
            await interaction.response.send_message(i18n.t(u_lang, "exp_no_open_settle"), ephemeral=True)
            return

        v = ui.View(timeout=120)
        v.add_item(sel)
        await interaction.response.send_message(i18n.t(u_lang, "exp_settle_prompt"), view=v, ephemeral=True)

    @ui.button(label="Delete / Undo", style=discord.ButtonStyle.danger, emoji="🗑️", row=0)
    async def btn_delete(self, interaction: discord.Interaction, button: ui.Button):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        expenses, settlements = data_manager.get_tournament_expenses_full(interaction.guild_id, self.tourn_id)
        is_orga = is_orga_user(interaction)
        viewer_id = str(interaction.user.id)

        sel = DeleteExpenseOrSettlementSelect(
            interaction.guild_id, u_lang, self.tourn_id, self.main_msg,
            expenses, settlements, viewer_id, is_orga
        )
        if not sel.options:
            await interaction.response.send_message(i18n.t(u_lang, "exp_no_deletable"), ephemeral=True)
            return

        v = ui.View(timeout=120)
        v.add_item(sel)
        await interaction.response.send_message(i18n.t(u_lang, "exp_del_prompt"), view=v, ephemeral=True)

    @ui.button(label="Refresh", style=discord.ButtonStyle.secondary, emoji="🔄", row=0)
    async def btn_refresh(self, interaction: discord.Interaction, button: ui.Button):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        emb = build_ephemeral_expense_embed(interaction.guild_id, self.tourn_id, self.event_title, str(interaction.user.id), u_lang)
        await interaction.response.edit_message(embed=emb, view=self)


class Expenses(commands.Cog):
    def __init__(self, bot):
        self.bot = bot


async def setup(bot):
    await bot.add_cog(Expenses(bot))
