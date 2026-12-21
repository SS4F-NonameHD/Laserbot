import discord
from discord import app_commands, ui
from discord.ext import commands, tasks
import os
import aiohttp
import time
import datetime
import data_manager
import i18n

_REPORT_COOLDOWNS = {}
COOLDOWN_SECONDS = 60


def get_github_config() -> tuple[str, str]:
    token = os.environ.get("GITHUB_TOKEN", "").replace('"', '').replace("'", "").strip()
    repo = os.environ.get("GITHUB_REPO", "").replace('"', '').replace("'", "").strip().strip("/")
    if repo.startswith("https://github.com/"):
        repo = repo.replace("https://github.com/", "").strip("/")
    if repo.endswith(".git"):
        repo = repo[:-4]
    return token, repo


def _github_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": f"{data_manager.BOT_NAME}-Discord-Bot"
    }


async def github_create_issue(title: str, body: str, labels: list[str] = None) -> tuple[bool, dict | str]:
    token, repo = get_github_config()
    if not token or not repo or "/" not in repo:
        return False, "Missing GITHUB_TOKEN or GITHUB_REPO in .env."

    url = f"https://api.github.com/repos/{repo}/issues"
    payload = {
        "title": title,
        "body": body,
        "labels": labels if labels is not None else ["bug"]
    }

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.post(url, headers=_github_headers(token), json=payload) as resp:
                if resp.status == 201:
                    return True, await resp.json()
                err_text = await resp.text()
                return False, f"GitHub API HTTP {resp.status}: {err_text[:300]}"
    except Exception as e:
        return False, f"GitHub API network error: {e}"


async def github_fetch_open_issues() -> tuple[bool, list | str]:
    token, repo = get_github_config()
    if not token or not repo or "/" not in repo:
        return False, "Missing GITHUB_TOKEN or GITHUB_REPO in .env."

    url = f"https://api.github.com/repos/{repo}/issues?state=open&per_page=100&sort=created&direction=desc"
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.get(url, headers=_github_headers(token)) as resp:
                if resp.status == 200:
                    raw_items = await resp.json()
                    issues = [item for item in raw_items if "pull_request" not in item]
                    return True, issues
                err_text = await resp.text()
                return False, f"GitHub API HTTP {resp.status}: {err_text[:300]}"
    except Exception as e:
        return False, f"GitHub API network error: {e}"


async def github_fetch_single_issue(session: aiohttp.ClientSession, issue_number: int) -> dict | None:
    token, repo = get_github_config()
    if not token or not repo or "/" not in repo:
        return None
    url = f"https://api.github.com/repos/{repo}/issues/{int(issue_number)}"
    try:
        async with session.get(url, headers=_github_headers(token)) as resp:
            if resp.status == 200:
                return await resp.json()
    except Exception:
        pass
    return None


class BugReportModal(ui.Modal):
    def __init__(self, lang: str, screenshot_url: str = None):
        super().__init__(title=i18n.t(lang, "bug_modal_title")[:45])
        self.lang = lang
        self.screenshot_url = screenshot_url

        self.bug_title = ui.TextInput(
            label=i18n.t(lang, "bug_lbl_title")[:45],
            placeholder=i18n.t(lang, "bug_ph_title")[:100],
            required=True,
            max_length=100
        )
        self.bug_area = ui.TextInput(
            label=i18n.t(lang, "bug_lbl_area")[:45],
            placeholder=i18n.t(lang, "bug_ph_area")[:100],
            required=True,
            max_length=60
        )
        self.bug_desc = ui.TextInput(
            label=i18n.t(lang, "bug_lbl_desc")[:45],
            style=discord.TextStyle.paragraph,
            placeholder=i18n.t(lang, "bug_ph_desc")[:100],
            required=True,
            max_length=1500
        )
        self.add_item(self.bug_title)
        self.add_item(self.bug_area)
        self.add_item(self.bug_desc)

    async def on_submit(self, interaction: discord.Interaction):
        if isinstance(interaction.user, discord.Member) and data_manager.is_member_observer(interaction.user):
            await interaction.response.send_message(i18n.t(self.lang, "observer_blocked"), ephemeral=True)
            return

        now_ts = time.time()
        last_ts = _REPORT_COOLDOWNS.get(interaction.user.id, 0)
        if interaction.user.id not in data_manager.DEVELOPER_IDS and (now_ts - last_ts) < COOLDOWN_SECONDS:
            rem = int(COOLDOWN_SECONDS - (now_ts - last_ts))
            await interaction.response.send_message(i18n.t(self.lang, "bug_cooldown", sec=rem), ephemeral=True)
            return

        await interaction.response.defer(thinking=True, ephemeral=True)

        clean_title = self.bug_title.value.strip()
        clean_area = self.bug_area.value.strip()
        clean_desc = self.bug_desc.value.strip()

        guild_name = interaction.guild.name if interaction.guild else "Direct Message"
        guild_id_str = str(interaction.guild_id) if interaction.guild_id else "0"
        channel_name = f"#{interaction.channel.name}" if hasattr(interaction.channel, "name") else "DM"
        timestamp_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

        issue_title = f"[{clean_area}] {clean_title}"
        issue_body = (
            f"### 🐛 Bug Report via {data_manager.BOT_NAME}\n"
            f"- **Reported by:** {interaction.user.display_name} (`{interaction.user.name}` / ID: `{interaction.user.id}`)\n"
            f"- **Server / Channel:** {guild_name} (`{guild_id_str}` / `{channel_name}`)\n"
            f"- **Command / Area:** `{clean_area}`\n"
            f"- **Locale:** `{self.lang}`\n"
            f"- **Timestamp:** {timestamp_str}\n\n"
            f"---\n\n"
            f"### 📝 Description\n"
            f"{clean_desc}\n"
        )

        if self.screenshot_url:
            issue_body += f"\n---\n### 🖼️ Attached Screenshot\n![Screenshot]({self.screenshot_url})\n{self.screenshot_url}\n"

        success, result = await github_create_issue(issue_title, issue_body, labels=["bug"])

        if not success:
            logging_cog = interaction.client.get_cog("Logging")
            if logging_cog and interaction.guild:
                await logging_cog.log_error(interaction.guild, "Bug-Tracker (/bugs -> GitHub Create)", str(result))
            await interaction.followup.send(i18n.t(self.lang, "bug_err_submit"), ephemeral=True)
            return

        _REPORT_COOLDOWNS[interaction.user.id] = now_ts
        issue_number = result.get("number")

        if issue_number:
            data_manager.save_tracked_bug(
                issue_number=issue_number,
                guild_id=guild_id_str,
                user_id=str(interaction.user.id),
                title=clean_title,
                area=clean_area,
                user_lang=self.lang
            )

        confirm_embed = discord.Embed(
            title=i18n.t(self.lang, "bug_confirm_title", num=issue_number),
            description=i18n.t(self.lang, "bug_confirm_desc", title=clean_title, area=clean_area),
            color=discord.Color.green(),
            timestamp=datetime.datetime.now()
        )
        if self.screenshot_url:
            confirm_embed.set_thumbnail(url=self.screenshot_url)
        confirm_embed.set_footer(text=i18n.t(self.lang, "bug_confirm_footer", num=issue_number))
        await interaction.followup.send(embed=confirm_embed, ephemeral=True)


class KnownBugsPaginationView(ui.View):
    def __init__(self, issues: list, lang: str, per_page: int = 8):
        super().__init__(timeout=180)
        self.issues = issues
        self.lang = lang
        self.per_page = per_page
        self.page = 0
        self.max_pages = max(1, (len(issues) + per_page - 1) // per_page)
        self._update_buttons()

    def _update_buttons(self):
        self.prev_btn.disabled = (self.page <= 0)
        self.next_btn.disabled = (self.page >= self.max_pages - 1)
        self.page_info.label = f"{self.page + 1}/{self.max_pages}"

    def build_embed(self) -> discord.Embed:
        if not self.issues:
            return discord.Embed(
                title=i18n.t(self.lang, "bug_list_empty_title"),
                description=i18n.t(self.lang, "bug_list_empty_desc"),
                color=discord.Color.green()
            )

        start = self.page * self.per_page
        chunk = self.issues[start:start + self.per_page]

        lines = []
        for item in chunk:
            num = item.get("number", "?")
            title = item.get("title", "Untitled")
            created_raw = item.get("created_at", "")
            date_short = ""
            if created_raw:
                try:
                    dt = datetime.datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
                    date_short = f" *({dt.strftime('%d.%m.%Y')})*"
                except Exception:
                    pass

            labels = [lbl.get("name", "") for lbl in item.get("labels", []) if lbl.get("name")]
            extra_labels = [f"`{l}`" for l in labels if l.lower() != "bug"]
            label_str = f" {' '.join(extra_labels)}" if extra_labels else ""
            in_progress = " 🔧" if item.get("assignees") else ""

            lines.append(f"• **`#{num}`**{in_progress} **{title}**{label_str}{date_short}")

        embed = discord.Embed(
            title=i18n.t(self.lang, "bug_list_title", count=len(self.issues)),
            description="\n".join(lines),
            color=discord.Color.blurple()
        )
        embed.set_footer(text=i18n.t(self.lang, "bug_list_footer"))
        return embed

    @ui.button(label="◀️", style=discord.ButtonStyle.secondary, row=0)
    async def prev_btn(self, interaction: discord.Interaction, button: ui.Button):
        self.page = max(0, self.page - 1)
        self._update_buttons()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    @ui.button(label="1/1", style=discord.ButtonStyle.secondary, disabled=True, row=0)
    async def page_info(self, interaction: discord.Interaction, button: ui.Button):
        pass

    @ui.button(label="▶️", style=discord.ButtonStyle.secondary, row=0)
    async def next_btn(self, interaction: discord.Interaction, button: ui.Button):
        self.page = min(self.max_pages - 1, self.page + 1)
        self._update_buttons()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)


class BugMainMenuView(ui.View):
    def __init__(self, lang: str, screenshot_url: str = None):
        super().__init__(timeout=300)
        self.lang = lang
        self.screenshot_url = screenshot_url
        self.report_bug_btn.label = i18n.t(lang, "bug_btn_report")
        self.list_bugs_btn.label = i18n.t(lang, "bug_btn_known")

    @ui.button(label="Report a Bug", style=discord.ButtonStyle.danger, emoji="🐛", row=0)
    async def report_bug_btn(self, interaction: discord.Interaction, button: ui.Button):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        await interaction.response.send_modal(BugReportModal(u_lang, self.screenshot_url))

    @ui.button(label="Known Bugs", style=discord.ButtonStyle.primary, emoji="📋", row=0)
    async def list_bugs_btn(self, interaction: discord.Interaction, button: ui.Button):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        await interaction.response.defer(thinking=True, ephemeral=True)
        success, result = await github_fetch_open_issues()

        if not success:
            logging_cog = interaction.client.get_cog("Logging")
            if logging_cog and interaction.guild:
                await logging_cog.log_error(interaction.guild, "Bug-Tracker (/bugs -> GitHub Fetch)", str(result))
            await interaction.followup.send(i18n.t(u_lang, "bug_err_fetch"), ephemeral=True)
            return

        pag_view = KnownBugsPaginationView(result, u_lang)
        if pag_view.max_pages <= 1:
            await interaction.followup.send(embed=pag_view.build_embed(), ephemeral=True)
        else:
            await interaction.followup.send(embed=pag_view.build_embed(), view=pag_view, ephemeral=True)


class Bugs(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        if not self.bug_status_loop.is_running():
            self.bug_status_loop.start()

    async def cog_unload(self):
        self.bug_status_loop.cancel()

    @tasks.loop(minutes=5)
    async def bug_status_loop(self):
        token, repo = get_github_config()
        if not token or not repo:
            return

        tracked = data_manager.get_open_tracked_bugs()
        if not tracked:
            return

        ok, open_issues = await github_fetch_open_issues()
        if not ok:
            return
        open_numbers = {int(item.get("number")) for item in open_issues if item.get("number") is not None}

        potentially_closed = [row for row in tracked if int(row[0]) not in open_numbers]
        if not potentially_closed:
            return

        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            for issue_num, _guild_id, reporter_id, user_lang, saved_title, saved_area in potentially_closed:
                issue_data = await github_fetch_single_issue(session, int(issue_num))
                if not issue_data or issue_data.get("state") != "closed":
                    continue

                lang = user_lang if user_lang in i18n.SUPPORTED_LANGUAGES else "en"
                state_reason = (issue_data.get("state_reason") or "completed").lower()
                label_names = [lbl.get("name", "").lower() for lbl in issue_data.get("labels", []) if lbl.get("name")]

                if "wontfix" in label_names or "won't fix" in label_names:
                    status_title = i18n.t(lang, "bug_closed_wontfix_t", num=issue_num)
                    status_text = i18n.t(lang, "bug_closed_wontfix_d")
                    color = discord.Color.light_grey()
                elif "duplicate" in label_names or "duplikat" in label_names:
                    status_title = i18n.t(lang, "bug_closed_dup_t", num=issue_num)
                    status_text = i18n.t(lang, "bug_closed_dup_d")
                    color = discord.Color.gold()
                elif "invalid" in label_names:
                    status_title = i18n.t(lang, "bug_closed_inv_t", num=issue_num)
                    status_text = i18n.t(lang, "bug_closed_inv_d")
                    color = discord.Color.light_grey()
                elif state_reason == "not_planned":
                    status_title = i18n.t(lang, "bug_closed_np_t", num=issue_num)
                    status_text = i18n.t(lang, "bug_closed_np_d")
                    color = discord.Color.light_grey()
                else:
                    status_title = i18n.t(lang, "bug_closed_fixed_t", num=issue_num)
                    status_text = i18n.t(lang, "bug_closed_fixed_d")
                    color = discord.Color.green()

                dm_embed = discord.Embed(
                    title=status_title,
                    description=i18n.t(lang, "bug_closed_body", status_text=status_text, title=saved_title, area=saved_area),
                    color=color,
                    timestamp=datetime.datetime.now()
                )
                dm_embed.set_footer(text=f"Ticket #{issue_num} • {data_manager.BOT_NAME}")

                try:
                    user = self.bot.get_user(int(reporter_id)) or await self.bot.fetch_user(int(reporter_id))
                    if user:
                        await user.send(embed=dm_embed)
                except Exception:
                    pass

                data_manager.mark_tracked_bug_closed(int(issue_num))

    @bug_status_loop.before_loop
    async def before_bug_status_loop(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="bugs", description="Report a bot bug or inspect known open issues")
    @app_commands.describe(screenshot="Optional screenshot of the issue")
    async def bugs(self, interaction: discord.Interaction, screenshot: discord.Attachment = None):
        u_lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        screenshot_url = screenshot.url if screenshot else None

        embed = discord.Embed(
            title=i18n.t(u_lang, "bug_hub_title", bot_name=data_manager.BOT_NAME),
            description=i18n.t(u_lang, "bug_hub_desc"),
            color=discord.Color.blue()
        )
        if screenshot_url:
            embed.set_thumbnail(url=screenshot_url)
            embed.set_footer(text=i18n.t(u_lang, "bug_hub_img_attached"))
        else:
            embed.set_footer(text=i18n.t(u_lang, "bug_hub_img_hint"))

        await interaction.response.send_message(
            embed=embed,
            view=BugMainMenuView(u_lang, screenshot_url),
            ephemeral=True
        )


async def setup(bot):
    await bot.add_cog(Bugs(bot))
