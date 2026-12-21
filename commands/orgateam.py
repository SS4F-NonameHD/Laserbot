import discord
from discord import app_commands, ui
from discord.ext import commands
import datetime
import uuid
import data_manager
import i18n


async def is_authorized_orgateam(interaction: discord.Interaction) -> bool:
    if interaction.user.id in data_manager.DEVELOPER_IDS:
        return True
    if interaction.guild_id and isinstance(interaction.user, discord.Member):
        if interaction.user.guild_permissions.administrator:
            return True
        allowed = data_manager.get_allowed_roles(str(interaction.guild_id), "orgateam")
        if set(allowed) & set([str(r.id) for r in interaction.user.roles]):
            return True
    return False


async def resolve_tournament_message(guild: discord.Guild, tourn_id: str) -> discord.Message | None:
    if not guild:
        return None
    ev = data_manager.get_tournament_event_by_custom_id(guild.id, tourn_id)
    if not ev:
        return None
    ch_id, msg_id = ev[0], ev[1]
    try:
        ch = guild.get_channel(int(ch_id)) or await guild.fetch_channel(int(ch_id))
        if ch:
            return await ch.fetch_message(int(msg_id))
    except Exception:
        pass
    return None


# --- ZIMMER (INKL. DIREKTER KOSTENERFASSUNG IN SERVER-WÄHRUNG) ---
class RoomNameModal(ui.Modal, title="Assign Room & Optional Cost"):
    def __init__(self, guild_id, tourn_id, user_ids, hotel_id, hotel_name, event_title, main_msg=None):
        super().__init__()
        self.guild_id = guild_id
        self.tourn_id = tourn_id
        self.user_ids = user_ids
        self.hotel_id = hotel_id
        self.hotel_name = hotel_name
        self.event_title = event_title
        self.main_msg = main_msg

        from commands.expenses import get_guild_currency_spec
        curr_code, _sym, dec, _pos = get_guild_currency_spec(guild_id)
        ex = "15000" if dec == 0 else "140.00"

        self.room_name = ui.TextInput(
            label="Room Name (e.g. Double 1, Single Smith)",
            required=True,
            max_length=50
        )
        self.room_cost = ui.TextInput(
            label=f"Total Room Price in {curr_code} (optional)",
            placeholder=f"e.g. {ex} (leave empty = no expense entry)",
            required=False,
            max_length=20
        )
        self.payment_type = ui.TextInput(
            label="Payment Mode: 'onsite' or 'split'",
            placeholder="onsite (pay at hotel) or split (paid upfront)",
            default="onsite",
            required=False,
            max_length=20
        )
        self.paid_by = ui.TextInput(
            label="If 'split': Paid by whom? (empty = you)",
            placeholder="Name/mention of payer (only for 'split')",
            required=False,
            max_length=60
        )
        self.add_item(self.room_name)
        self.add_item(self.room_cost)
        self.add_item(self.payment_type)
        self.add_item(self.paid_by)

    async def on_submit(self, i: discord.Interaction):
        r_name_clean = self.room_name.value.strip()
        raw_cost = self.room_cost.value.strip()

        minor_cost = None
        payment_mode = "onsite"
        if raw_cost:
            from commands.expenses import parse_money_to_minor
            minor_cost = parse_money_to_minor(self.guild_id, raw_cost)
            if not minor_cost:
                await i.response.send_message(
                    "❌ Invalid room price! Enter a valid number (or leave the price field empty).",
                    ephemeral=True
                )
                return

            ptype_raw = (self.payment_type.value or "onsite").strip().lower()
            if ptype_raw in ("split", "ausgelegt", "bezahlt", "vorab", "upfront", "paid"):
                payment_mode = "split"
            elif ptype_raw in ("onsite", "on-site", "vor_ort", "vor ort", "hotel", "selbst"):
                payment_mode = "onsite"
            else:
                await i.response.send_message(
                    "❌ Invalid payment mode! Please enter `onsite` (pay at hotel) or `split` (already paid upfront).",
                    ephemeral=True
                )
                return

        await i.response.defer(ephemeral=True)

        success = True
        for uid in self.user_ids:
            if not data_manager.assign_hotel_room(self.guild_id, self.tourn_id, uid, self.hotel_id, r_name_clean):
                success = False

        if not success:
            await i.followup.send(i18n.t(i, "db_error"), ephemeral=True)
            return

        target_msg = self.main_msg
        if target_msg is None and i.guild:
            target_msg = await resolve_tournament_message(i.guild, self.tourn_id)

        cost_feedback = ""

        if minor_cost:
            from commands.expenses import fmt_money, get_tourn_participants_list, get_clean_guest_name

            participants = get_tourn_participants_list(self.guild_id, self.tourn_id)
            p_dict = {uid: uname for uid, uname in participants}

            payer_id = str(i.user.id)
            payer_name = get_clean_guest_name(i.user.display_name)
            paid_by_raw = self.paid_by.value.strip()

            if payment_mode == "split" and paid_by_raw:
                cleaned_search = paid_by_raw.lstrip("@").strip().lower()
                matched = None
                for uid, uname in participants:
                    if uid == cleaned_search or cleaned_search in uname.lower():
                        matched = (uid, uname)
                        break
                if not matched and i.guild:
                    for m in i.guild.members:
                        if str(m.id) == cleaned_search or cleaned_search in m.display_name.lower() or cleaned_search in m.name.lower():
                            matched = (str(m.id), get_clean_guest_name(m.display_name))
                            break
                if matched:
                    payer_id, payer_name = matched

            count = len(self.user_ids)
            base = minor_cost // count
            rem = minor_cost % count
            shares = []
            for idx, uid in enumerate(self.user_ids):
                uid_str = str(uid)
                uname = p_dict.get(uid_str)
                if not uname and i.guild and uid_str.isdigit():
                    m = i.guild.get_member(int(uid_str))
                    if m:
                        uname = get_clean_guest_name(m.display_name)
                shares.append((uid_str, uname or f"User {uid_str}", base + (1 if idx < rem else 0)))

            exp_title = f"{self.hotel_name} – {r_name_clean}"
            existing_exps, _ = data_manager.get_tournament_expenses_full(self.guild_id, self.tourn_id)
            for old_e in existing_exps:
                if old_e["category"] == "hotel" and old_e["title"] == exp_title:
                    data_manager.delete_tournament_expense(self.guild_id, old_e["id"])

            exp_id = data_manager.create_tournament_expense(
                guild_id=self.guild_id,
                custom_id=self.tourn_id,
                title=exp_title,
                category="hotel",
                payer_id=payer_id,
                payer_name=payer_name,
                total_cents=minor_cost,
                payment_mode=payment_mode,
                created_by=i.user.id,
                shares=shares
            )

            if exp_id:
                g_lang = i18n.get_guild_lang(self.guild_id)
                clean_event = (self.event_title or "").replace("\u200b", "").strip()
                jump_line = i18n.t(g_lang, "exp_jump_tournament", url=target_msg.jump_url) if target_msg else ""
                cat_label = i18n.t(g_lang, "exp_cat_hotel")
                dm_sent = 0

                for uid_str, _uname, s_minor in shares:
                    if not uid_str.isdigit():
                        continue
                    if payment_mode == "onsite":
                        dm_emb = discord.Embed(
                            title=i18n.t(g_lang, "exp_dm_onsite_title", event=clean_event),
                            description=i18n.t(
                                g_lang, "exp_dm_onsite_desc",
                                event=clean_event, emoji="🏨", title=exp_title,
                                cat=cat_label, amt=fmt_money(self.guild_id, s_minor), jump=jump_line
                            ),
                            color=discord.Color.blue(),
                            timestamp=datetime.datetime.now()
                        )
                    else:
                        dm_emb = discord.Embed(
                            title=i18n.t(g_lang, "exp_dm_split_title", event=clean_event),
                            description=i18n.t(
                                g_lang, "exp_dm_split_desc",
                                event=clean_event, emoji="🏨", title=exp_title,
                                cat=cat_label, payer=payer_name,
                                amt=fmt_money(self.guild_id, s_minor),
                                total=fmt_money(self.guild_id, minor_cost),
                                jump=jump_line
                            ),
                            color=discord.Color.gold(),
                            timestamp=datetime.datetime.now()
                        )

                    guild_label = i.guild.name if i.guild else data_manager.BOT_NAME
                    dm_emb.set_footer(text=f"ID: {self.tourn_id} • {guild_label}")
                    try:
                        u_obj = i.client.get_user(int(uid_str)) or await i.client.fetch_user(int(uid_str))
                        if u_obj:
                            await u_obj.send(embed=dm_emb)
                            dm_sent += 1
                    except Exception:
                        pass

                mode_lbl = "On-site" if payment_mode == "onsite" else f"Paid by {payer_name}"
                cost_feedback = f"\n💰 **Cost recorded:** `{fmt_money(self.guild_id, minor_cost)}` ({mode_lbl}) • 📩 {dm_sent} DM(s) sent."

        if target_msg:
            try:
                from commands.tournaments import TournamentView
                await TournamentView(i18n.get_guild_lang(self.guild_id)).update_embed(target_msg)
            except Exception as e:
                print(f"Room Assign Embed Refresh Error: {e}")

        await i.followup.send(
            f"✅ Assigned {len(self.user_ids)} player(s) to **{r_name_clean}** ({self.hotel_name})!"
            f"{cost_feedback}\n*(Click 🔄 Refresh in the Orga Dashboard)*",
            ephemeral=True
        )


class HotelSelect(ui.Select):
    def __init__(self, guild_id, tourn_id, user_ids, event_title, event_ort, main_msg=None):
        self.guild_id = guild_id
        self.tourn_id = tourn_id
        self.user_ids = user_ids
        self.event_title = event_title
        self.main_msg = main_msg

        hotels = data_manager.get_hotels(guild_id)
        sorted_hotels = sorted(
            hotels,
            key=lambda h: 0 if (h[1].lower() in (event_ort or "").lower() or h[1].lower() in (event_title or "").lower()) else 1
        )
        self.hotel_names = {str(h[0]): h[2] for h in sorted_hotels}

        options = [
            discord.SelectOption(label=f"{h[1].capitalize()} — {h[2][:75]}", value=str(h[0]), emoji="🏨")
            for h in sorted_hotels[:25]
        ]
        if not options:
            options = [discord.SelectOption(label="No hotels configured (/hotel_add)", value="0")]

        super().__init__(placeholder="Step 2: Select hotel...", options=options, custom_id=f"hot_sel_{uuid.uuid4().hex[:8]}")

    async def callback(self, i: discord.Interaction):
        if self.values[0] == "0":
            await i.response.send_message("❌ Please add a hotel via `/hotel_add` first.", ephemeral=True)
            return
        hid_str = self.values[0]
        h_name = self.hotel_names.get(hid_str, "Hotel")
        await i.response.send_modal(
            RoomNameModal(self.guild_id, self.tourn_id, self.user_ids, int(hid_str), h_name, self.event_title, self.main_msg)
        )


class UserAssignSelect(ui.Select):
    def __init__(self, guild_id, tourn_id, event_title, event_ort, main_msg=None):
        self.guild_id = guild_id
        self.tourn_id = tourn_id
        self.event_title = event_title
        self.event_ort = event_ort
        self.main_msg = main_msg

        data = data_manager.get_travel_planning_data(guild_id, tourn_id)
        users = [r for r in data if not r[11] and not r[3]]

        options = []
        for r in users[:25]:
            pref = r[8]
            pref_text = "Single Room" if pref == "single" else ("Double Room" if pref == "double" else "Shared OK")
            options.append(discord.SelectOption(label=r[1][:100], description=pref_text, value=str(r[0]), emoji="👤"))

        if not options:
            options = [discord.SelectOption(label="Everyone assigned", value="0")]

        max_val = min(len(options), 25) if options[0].value != "0" else 1
        super().__init__(placeholder="Step 1: Select player(s)...", min_values=1, max_values=max_val, options=options, custom_id=f"rm_add_{uuid.uuid4().hex[:8]}")

    async def callback(self, i: discord.Interaction):
        if self.values[0] == "0":
            await i.response.send_message("❌ Nobody unassigned.", ephemeral=True)
            return
        v = ui.View()
        v.add_item(HotelSelect(self.guild_id, self.tourn_id, self.values, self.event_title, self.event_ort, self.main_msg))
        await i.response.send_message(f"**{len(self.values)} player(s) selected.**", view=v, ephemeral=True)


class UserRemoveSelect(ui.Select):
    def __init__(self, guild_id, tourn_id, event_title, main_msg=None):
        self.guild_id = guild_id
        self.tourn_id = tourn_id
        self.main_msg = main_msg
        data = data_manager.get_travel_planning_data(guild_id, tourn_id)
        hotels_map = {h[0]: h[2] for h in data_manager.get_hotels(guild_id)}
        users = [r for r in data if r[11] is not None]
        self.user_room_titles = {}

        options = []
        for r in users[:25]:
            uid_str = str(r[0])
            h_name = hotels_map.get(r[11], "Hotel")
            r_name = r[12] or ""
            self.user_room_titles[uid_str] = f"{h_name} – {r_name}"
            options.append(discord.SelectOption(
                label=r[1][:100],
                description=f"{h_name} | Room: {r_name}"[:100],
                value=uid_str,
                emoji="🗑️"
            ))

        if not options:
            options = [discord.SelectOption(label="No rooms assigned", value="0")]
        max_val = min(len(options), 25) if options[0].value != "0" else 1
        super().__init__(placeholder="Remove room assignment...", min_values=1, max_values=max_val, options=options, custom_id=f"rm_rem_{uuid.uuid4().hex[:8]}")

    async def callback(self, i: discord.Interaction):
        if self.values[0] == "0":
            await i.response.send_message("❌ No room assignments.", ephemeral=True)
            return

        await i.response.defer(ephemeral=True)
        for uid in self.values:
            data_manager.remove_hotel_room(self.guild_id, self.tourn_id, uid)
            exp_title = self.user_room_titles.get(str(uid))
            if exp_title:
                data_manager.remove_user_from_room_expense(self.guild_id, self.tourn_id, exp_title, uid)

        target_msg = self.main_msg
        if target_msg is None and i.guild:
            target_msg = await resolve_tournament_message(i.guild, self.tourn_id)
        if target_msg:
            try:
                from commands.tournaments import TournamentView
                await TournamentView(i18n.get_guild_lang(self.guild_id)).update_embed(target_msg)
            except Exception:
                pass

        await i.followup.send("✅ Room assignment(s) (and linked room expense shares) removed! *(Click 🔄 Refresh)*", ephemeral=True)


# --- AUTOS ---
class CarDirectionSelect(ui.Select):
    def __init__(self, guild_id, tourn_id, user_ids, event_title, car_name):
        self.guild_id = guild_id
        self.tourn_id = tourn_id
        self.user_ids = user_ids
        self.car_name = car_name
        options = [
            discord.SelectOption(label="Outbound & Return", value="both", emoji="🔁"),
            discord.SelectOption(label="Outbound only", value="out", emoji="➡️"),
            discord.SelectOption(label="Return only", value="ret", emoji="⬅️")
        ]
        super().__init__(placeholder="Select route...", min_values=1, max_values=1, options=options, custom_id=f"car_dir_{uuid.uuid4().hex[:8]}")

    async def callback(self, i: discord.Interaction):
        data = data_manager.get_travel_planning_data(self.guild_id, self.tourn_id)
        success = True
        for uid in self.user_ids:
            u_row = next((r for r in data if str(r[0]) == str(uid)), None)
            is_drv = bool(u_row[7]) if u_row else False
            if not data_manager.assign_carpool(self.guild_id, self.tourn_id, uid, self.car_name, is_drv, self.values[0]):
                success = False
        if success:
            await i.response.send_message(f"✅ Assigned to **{self.car_name}**! *(Click Refresh)*", ephemeral=True)
        else:
            await i.response.send_message(i18n.t(i, "db_error"), ephemeral=True)


class CarNameModal(ui.Modal, title="Create New Car"):
    car_name = ui.TextInput(label="Car Name / Number (e.g. Van 1, Car 2)", required=True, max_length=50)

    def __init__(self, guild_id, tourn_id, user_ids, event_title):
        super().__init__()
        self.guild_id = guild_id
        self.tourn_id = tourn_id
        self.user_ids = user_ids
        self.event_title = event_title

    async def on_submit(self, i: discord.Interaction):
        v = ui.View()
        v.add_item(CarDirectionSelect(self.guild_id, self.tourn_id, self.user_ids, self.event_title, self.car_name.value.strip()))
        await i.response.send_message("Step 3: Select route:", view=v, ephemeral=True)


class CarSelect(ui.Select):
    def __init__(self, guild_id, tourn_id, user_ids, event_title):
        self.guild_id = guild_id
        self.tourn_id = tourn_id
        self.user_ids = user_ids
        self.event_title = event_title

        data = data_manager.get_travel_planning_data(guild_id, tourn_id)
        existing_cars = sorted(list({r[13] for r in data if r[13]} | {r[15] for r in data if r[15]}))

        options = [discord.SelectOption(label=c, value=c, emoji="🚗") for c in existing_cars[:24]]
        options.append(discord.SelectOption(label="Create new car...", value="NEW_CAR", emoji="➕"))
        super().__init__(placeholder="Step 2: Select car...", options=options, custom_id=f"car_sel_{uuid.uuid4().hex[:8]}")

    async def callback(self, i: discord.Interaction):
        if self.values[0] == "NEW_CAR":
            await i.response.send_modal(CarNameModal(self.guild_id, self.tourn_id, self.user_ids, self.event_title))
        else:
            v = ui.View()
            v.add_item(CarDirectionSelect(self.guild_id, self.tourn_id, self.user_ids, self.event_title, self.values[0]))
            await i.response.send_message("Step 3: Select route:", view=v, ephemeral=True)


class UserAssignCarSelect(ui.Select):
    def __init__(self, guild_id, tourn_id, event_title):
        self.guild_id = guild_id
        self.tourn_id = tourn_id
        self.event_title = event_title

        data = data_manager.get_travel_planning_data(guild_id, tourn_id)
        users = [r for r in data if not r[13] or not r[15]]

        options = []
        for r in users[:25]:
            car_info = "Offering car" if r[4] else ("Has license" if r[7] else "Passenger")
            options.append(discord.SelectOption(label=r[1][:100], description=car_info, value=str(r[0]), emoji="👤"))
        if not options:
            options = [discord.SelectOption(label="Everyone assigned to cars", value="0")]

        max_val = min(len(options), 25) if options[0].value != "0" else 1
        super().__init__(placeholder="Step 1: Select player(s)...", min_values=1, max_values=max_val, options=options, custom_id=f"car_add_{uuid.uuid4().hex[:8]}")

    async def callback(self, i: discord.Interaction):
        if self.values[0] == "0":
            await i.response.send_message("❌ Nobody available.", ephemeral=True)
            return
        v = ui.View()
        v.add_item(CarSelect(self.guild_id, self.tourn_id, self.values, self.event_title))
        await i.response.send_message(f"**{len(self.values)} player(s) selected.**", view=v, ephemeral=True)


class UserRemoveCarSelect(ui.Select):
    def __init__(self, guild_id, tourn_id, event_title):
        self.guild_id = guild_id
        self.tourn_id = tourn_id
        data = data_manager.get_travel_planning_data(guild_id, tourn_id)
        users = [r for r in data if r[13] is not None or r[15] is not None]

        options = []
        for r in users[:25]:
            desc = f"{'Out: ' + r[13] + ' ' if r[13] else ''}{'Ret: ' + r[15] if r[15] else ''}".strip()
            options.append(discord.SelectOption(label=r[1][:100], description=desc[:100], value=str(r[0]), emoji="🚪"))
        if not options:
            options = [discord.SelectOption(label="No car assignments", value="0")]

        max_val = min(len(options), 25) if options[0].value != "0" else 1
        super().__init__(placeholder="Remove player(s) from car...", min_values=1, max_values=max_val, options=options, custom_id=f"car_rem_{uuid.uuid4().hex[:8]}")

    async def callback(self, i: discord.Interaction):
        if self.values[0] == "0":
            await i.response.send_message("❌ No assignments.", ephemeral=True)
            return
        for uid in self.values:
            data_manager.remove_carpool(self.guild_id, self.tourn_id, uid, "both")
        await i.response.send_message("✅ Removed from carpool! *(Click Refresh)*", ephemeral=True)


class CarDeleteSelect(ui.Select):
    def __init__(self, guild_id, tourn_id, event_title):
        self.guild_id = guild_id
        self.tourn_id = tourn_id
        data = data_manager.get_travel_planning_data(guild_id, tourn_id)
        existing_cars = sorted(list({r[13] for r in data if r[13]} | {r[15] for r in data if r[15]}))

        options = [discord.SelectOption(label=c, value=c, emoji="💥") for c in existing_cars[:25]]
        if not options:
            options = [discord.SelectOption(label="No cars exist", value="0")]
        super().__init__(placeholder="Dissolve entire car...", options=options, custom_id=f"car_del_{uuid.uuid4().hex[:8]}")

    async def callback(self, i: discord.Interaction):
        if self.values[0] == "0":
            await i.response.send_message("❌ No cars exist.", ephemeral=True)
            return
        data_manager.delete_carpool(self.guild_id, self.tourn_id, self.values[0], "both")
        await i.response.send_message(f"✅ Car **{self.values[0]}** dissolved! *(Click Refresh)*", ephemeral=True)


# --- DASHBOARD ---
def generate_dashboard_embed(guild_id, tourn_id, event_title, event_ort=""):
    lang = i18n.get_guild_lang(guild_id)
    data = data_manager.get_travel_planning_data(guild_id, tourn_id)
    hotels = {h[0]: (h[2], h[3]) for h in data_manager.get_hotels(guild_id)}
    expenses, _settlements = data_manager.get_tournament_expenses_full(guild_id, tourn_id)

    room_cost_labels = {}
    try:
        from commands.expenses import fmt_money
        for e in expenses:
            if e["category"] == "hotel":
                mode_tag = i18n.t(lang, "exp_eph_onsite_short") if e["payment_mode"] == "onsite" else e["payer_name"]
                room_cost_labels[e["title"]] = f" — `{fmt_money(guild_id, e['total_cents'])}` *({mode_tag})*"
    except Exception:
        pass

    embed = discord.Embed(
        title=i18n.t(lang, "orga_title", title=event_title),
        description=i18n.t(lang, "orga_desc"),
        color=discord.Color.teal()
    )
    embed.set_footer(text=f"ID: {tourn_id}")

    needs_room, alt_acc, potential_drivers = [], [], []
    rooms, cars_out, cars_ret = {}, {}, {}
    zusagen_ids = [r[0] for r in data]

    for row in data:
        uid, name, n_hotel, alt, h_car, arr, dep, lic, pref, partner_id, def_pass, h_id, r_name, c_out, drv_out, c_ret, drv_ret = row
        safe_arr = arr[:3] if arr else "?"
        safe_dep = dep[:3] if dep else "?"

        pref_text = "Shared"
        if pref == 'single':
            pref_text = "Single"
        elif pref == 'double':
            if partner_id and partner_id in zusagen_ids:
                partner_name = next((r[1] for r in data if r[0] == partner_id), "Partner")
                pref_text = f"Double w/ {partner_name}"
            else:
                pref_text = "Single (Partner absent)"

        info = f"({safe_arr}–{safe_dep}, {pref_text})"

        if h_id and r_name:
            rooms.setdefault(h_id, {}).setdefault(r_name, []).append(f"• {name} {info}")
        elif alt:
            alt_acc.append(f"• {name} ({alt})")
        else:
            needs_room.append(f"• {name} {info}")

        if c_out:
            cars_out.setdefault(c_out, []).append({"name": name, "is_owner": bool(h_car), "can_drive": bool(lic)})
        if c_ret:
            cars_ret.setdefault(c_ret, []).append({"name": name, "is_owner": bool(h_car), "can_drive": bool(lic)})
        if h_car:
            potential_drivers.append(name)

    embed.add_field(
        name=i18n.t(lang, "orga_need_room"),
        value="\n".join(needs_room) if needs_room else i18n.t(lang, "orga_all_housed"),
        inline=False
    )

    for h_id, r_dict in rooms.items():
        h_name, h_link = hotels.get(h_id, ("Unknown Hotel", ""))
        val = f"🔗 [Booking Link]({h_link})\n\n" if h_link else ""
        for r_name, users in r_dict.items():
            cost_suffix = room_cost_labels.get(f"{h_name} – {r_name}", "")
            val += f"**{r_name}**{cost_suffix}\n" + "\n".join(users) + "\n\n"
        embed.add_field(name=f"🏨 {h_name}", value=val.strip()[:1024], inline=False)

    if alt_acc:
        embed.add_field(name=i18n.t(lang, "tourn_fld_alt"), value="\n".join(alt_acc)[:1024], inline=False)
    if potential_drivers:
        embed.add_field(name=i18n.t(lang, "orga_offer_car"), value=", ".join(potential_drivers)[:1024], inline=False)

    def build_car_text(car_dict):
        text = ""
        for c_id, u_list in car_dict.items():
            u_list.sort(key=lambda x: (not x["is_owner"], not x["can_drive"]))
            prefix = "" if c_id.lower().startswith(("auto", "car", "bus", "kfz", "van")) else "Car "
            text += f"**{prefix}{c_id}:**\n"
            for u in u_list:
                marker = " 🚗" if u["is_owner"] else (" 🛞" if u["can_drive"] else "")
                text += f"  └ {u['name']}{marker}\n"
            text += "\n"
        return text.strip()

    out_text = build_car_text(cars_out)
    ret_text = build_car_text(cars_ret)
    if out_text:
        embed.add_field(name=i18n.t(lang, "tourn_fld_car_out"), value=out_text[:1024], inline=True)
    if ret_text:
        embed.add_field(name=i18n.t(lang, "tourn_fld_car_ret"), value=ret_text[:1024], inline=True)

    try:
        from commands.expenses import build_public_expense_fields
        exp_fields = build_public_expense_fields(guild_id, tourn_id)
        for f_name, f_val, f_inline in exp_fields:
            embed.add_field(name=f_name, value=f_val, inline=f_inline)
    except Exception as e:
        print(f"Orga Dashboard Expense Render Error: {e}")

    return embed


class DashboardView(ui.View):
    def __init__(self, guild_id, tourn_id, event_title, event_ort, main_msg: discord.Message = None):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.tourn_id = tourn_id
        self.event_title = event_title
        self.event_ort = event_ort
        self.main_msg = main_msg

    @ui.button(label="Refresh", style=discord.ButtonStyle.secondary, emoji="🔄", row=0)
    async def btn_refresh(self, i: discord.Interaction, b: ui.Button):
        emb = generate_dashboard_embed(self.guild_id, self.tourn_id, self.event_title, self.event_ort)
        await i.response.edit_message(embed=emb)

    @ui.button(label="Auto-Generate Cars", style=discord.ButtonStyle.primary, emoji="🤖", row=0)
    async def btn_auto_car(self, i: discord.Interaction, b: ui.Button):
        data_manager.auto_assign_cars(self.guild_id, self.tourn_id)
        emb = generate_dashboard_embed(self.guild_id, self.tourn_id, self.event_title, self.event_ort)
        await i.response.edit_message(embed=emb)
        if self.main_msg is None and i.guild:
            self.main_msg = await resolve_tournament_message(i.guild, self.tourn_id)
        if self.main_msg:
            try:
                from commands.tournaments import TournamentView
                await TournamentView(i18n.get_guild_lang(self.guild_id)).update_embed(self.main_msg)
            except Exception:
                pass
        await i.followup.send(i18n.t(self.guild_id, "orga_cars_generated"), ephemeral=True)

    @ui.button(label="Expenses & Split", style=discord.ButtonStyle.success, emoji="💰", row=0)
    async def btn_expenses(self, i: discord.Interaction, b: ui.Button):
        from commands.expenses import build_ephemeral_expense_embed, ExpenseDashboardView
        await i.response.defer(ephemeral=True)
        if self.main_msg is None and i.guild:
            self.main_msg = await resolve_tournament_message(i.guild, self.tourn_id)
        u_lang = i18n.get_interaction_lang(i, prefer_guild=False)
        exp_emb = build_ephemeral_expense_embed(self.guild_id, self.tourn_id, self.event_title, str(i.user.id), u_lang)
        exp_view = ExpenseDashboardView(self.guild_id, self.tourn_id, self.event_title, self.main_msg, u_lang)
        await i.followup.send(embed=exp_emb, view=exp_view, ephemeral=True)

    @ui.button(label="Assign Room", style=discord.ButtonStyle.success, emoji="🛏️", row=1)
    async def btn_assign_room(self, i: discord.Interaction, b: ui.Button):
        if self.main_msg is None and i.guild:
            self.main_msg = await resolve_tournament_message(i.guild, self.tourn_id)
        v = ui.View()
        v.add_item(UserAssignSelect(self.guild_id, self.tourn_id, self.event_title, self.event_ort, self.main_msg))
        await i.response.send_message("Step 1: Select player(s):", view=v, ephemeral=True)

    @ui.button(label="Remove Room", style=discord.ButtonStyle.danger, emoji="🗑️", row=1)
    async def btn_remove_room(self, i: discord.Interaction, b: ui.Button):
        if self.main_msg is None and i.guild:
            self.main_msg = await resolve_tournament_message(i.guild, self.tourn_id)
        v = ui.View()
        v.add_item(UserRemoveSelect(self.guild_id, self.tourn_id, self.event_title, self.main_msg))
        await i.response.send_message("Select player(s):", view=v, ephemeral=True)

    @ui.button(label="Assign Car", style=discord.ButtonStyle.success, emoji="🚗", row=2)
    async def btn_assign_car(self, i: discord.Interaction, b: ui.Button):
        v = ui.View()
        v.add_item(UserAssignCarSelect(self.guild_id, self.tourn_id, self.event_title))
        await i.response.send_message("Step 1: Select player(s):", view=v, ephemeral=True)

    @ui.button(label="Remove from Car", style=discord.ButtonStyle.danger, emoji="🚪", row=2)
    async def btn_remove_car(self, i: discord.Interaction, b: ui.Button):
        v = ui.View()
        v.add_item(UserRemoveCarSelect(self.guild_id, self.tourn_id, self.event_title))
        await i.response.send_message("Select player(s):", view=v, ephemeral=True)

    @ui.button(label="Delete Car", style=discord.ButtonStyle.danger, emoji="💥", row=2)
    async def btn_delete_car(self, i: discord.Interaction, b: ui.Button):
        v = ui.View()
        v.add_item(CarDeleteSelect(self.guild_id, self.tourn_id, self.event_title))
        await i.response.send_message("Select car to dissolve:", view=v, ephemeral=True)


class Orgateam(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def tournament_autocomplete(self, interaction: discord.Interaction, current: str):
        if not interaction.guild_id:
            return []
        conn = data_manager.get_main_db_connection(); c = conn.cursor()
        c.execute("SELECT custom_id, event_title FROM tournament_events WHERE guild_id=%s", (str(interaction.guild_id),))
        rows = c.fetchall()
        c.close(); conn.close()

        def extract_id(item):
            return [int(p) if p.isdigit() else 0 for p in str(item[0]).split('-')]

        sorted_rows = sorted(rows, key=extract_id, reverse=True)
        choices = []
        for cid, title in sorted_rows:
            clean_t = (title or "").replace('\u200b', '')
            label = f"{clean_t[:80]} ({cid})"
            if current.lower() in label.lower():
                choices.append(app_commands.Choice(name=label, value=cid))
            if len(choices) >= 25:
                break
        return choices

    @app_commands.command(name="orga_dashboard", description="Opens the hotel, carpool & expense planning dashboard for a tournament")
    @app_commands.describe(tournament_id="Select tournament")
    @app_commands.autocomplete(tournament_id=tournament_autocomplete)
    @app_commands.check(is_authorized_orgateam)
    async def orga_dashboard(self, interaction: discord.Interaction, tournament_id: str):
        if not interaction.guild_id:
            await interaction.response.send_message(i18n.t("en", "server_only"), ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        evt = data_manager.get_tournament_event_by_custom_id(interaction.guild_id, tournament_id)
        if not evt:
            await interaction.followup.send("❌ Tournament not found on this server.", ephemeral=True)
            return

        event_title = evt[4]
        target_msg = await resolve_tournament_message(interaction.guild, tournament_id)
        emb = generate_dashboard_embed(interaction.guild_id, tournament_id, event_title, "")
        await interaction.followup.send(
            embed=emb,
            view=DashboardView(interaction.guild_id, tournament_id, event_title, "", main_msg=target_msg),
            ephemeral=True
        )

    @app_commands.command(name="hotel_add", description="Adds a hotel to this server's hotel catalog")
    @app_commands.describe(city="City (e.g. Prague, Munich)", name="Hotel name", link="Booking URL")
    @app_commands.check(is_authorized_orgateam)
    async def hotel_add(self, interaction: discord.Interaction, city: str, name: str, link: str):
        if not interaction.guild_id:
            await interaction.response.send_message(i18n.t("en", "server_only"), ephemeral=True)
            return
        if data_manager.add_hotel(interaction.guild_id, city, name, link):
            await interaction.response.send_message(f"✅ Hotel **{name}** ({city.capitalize()}) added to server catalog.", ephemeral=True)
        else:
            await interaction.response.send_message(i18n.t(interaction, "db_error"), ephemeral=True)

    @app_commands.command(name="hotel_list", description="Lists all saved hotels for this server")
    @app_commands.check(is_authorized_orgateam)
    async def hotel_list(self, interaction: discord.Interaction):
        if not interaction.guild_id:
            return
        hotels = data_manager.get_hotels(interaction.guild_id)
        if not hotels:
            await interaction.response.send_message("No hotels saved on this server yet (`/hotel_add`).", ephemeral=True)
            return
        desc = "\n".join([f"**ID {h_id}** | {loc.capitalize()}: [{name}]({link})" for h_id, loc, name, link in hotels])
        embed = discord.Embed(title=f"🏨 Hotel Catalog — {interaction.guild.name}", description=desc[:4000], color=discord.Color.teal())
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="hotel_remove", description="Deletes a hotel from this server's catalog")
    @app_commands.describe(hotel_id="Hotel ID from /hotel_list")
    @app_commands.check(is_authorized_orgateam)
    async def hotel_remove(self, interaction: discord.Interaction, hotel_id: int):
        if not interaction.guild_id:
            return
        if data_manager.delete_hotel(interaction.guild_id, hotel_id):
            await interaction.response.send_message(f"✅ Hotel ID `{hotel_id}` removed.", ephemeral=True)
        else:
            await interaction.response.send_message("❌ Hotel ID not found on this server.", ephemeral=True)

    @orga_dashboard.error
    @hotel_add.error
    @hotel_list.error
    @hotel_remove.error
    async def error(self, interaction: discord.Interaction, error):
        if isinstance(error, app_commands.CheckFailure):
            await interaction.response.send_message(i18n.t(interaction, "no_permission"), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Orgateam(bot))
