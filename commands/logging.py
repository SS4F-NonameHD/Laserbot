import discord
from discord import app_commands
from discord.ext import commands, tasks
import datetime
import traceback
import sys
import re
from collections import deque
import data_manager
import i18n

ANSI_ESCAPE_RE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')


class ConsoleStreamMirror:
    """Spiegelt print()- und stderr-Ausgaben normal ins Panel und puffert sie für aktive 'console'/'trace'-Ziele."""
    def __init__(self, original_stream, callback, is_stderr=False):
        self._original = original_stream
        self._callback = callback
        self._is_stderr = is_stderr
        self._buffer = ""
        self._in_hook = False

    def write(self, data):
        res = self._original.write(data)
        if not self._in_hook and data:
            try:
                self._in_hook = True
                self._buffer += str(data)
                while "\n" in self._buffer:
                    line, self._buffer = self._buffer.split("\n", 1)
                    clean = ANSI_ESCAPE_RE.sub("", line).rstrip("\r")
                    if clean.strip():
                        self._callback(clean, self._is_stderr)
            except Exception:
                pass
            finally:
                self._in_hook = False
        return res

    def flush(self):
        return self._original.flush()

    def __getattr__(self, name):
        return getattr(self._original, name)


class Logging(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._console_queue = deque(maxlen=300)
        self._orig_stdout = None
        self._orig_stderr = None
        self._sending_console = False

    async def cog_load(self):
        if not isinstance(sys.stdout, ConsoleStreamMirror):
            self._orig_stdout = sys.stdout
            sys.stdout = ConsoleStreamMirror(self._orig_stdout, self._on_console_line, is_stderr=False)
        if not isinstance(sys.stderr, ConsoleStreamMirror):
            self._orig_stderr = sys.stderr
            sys.stderr = ConsoleStreamMirror(self._orig_stderr, self._on_console_line, is_stderr=True)

        if not self.console_flush_loop.is_running():
            self.console_flush_loop.start()

    async def cog_unload(self):
        self.console_flush_loop.cancel()
        if self._orig_stdout is not None:
            sys.stdout = self._orig_stdout
            self._orig_stdout = None
        if self._orig_stderr is not None:
            sys.stderr = self._orig_stderr
            self._orig_stderr = None

    def _write_raw_console(self, text: str):
        target = self._orig_stdout or sys.__stdout__
        try:
            target.write(text + "\n")
            target.flush()
        except Exception:
            pass

    def _on_console_line(self, line: str, is_stderr: bool):
        if self._sending_console:
            return
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        prefix = "[ERR]" if is_stderr else "[OUT]"
        self._console_queue.append(f"[{ts}] {prefix} {line}")

    def enqueue_console_input(self, cmd_line: str):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self._console_queue.append(f"[{ts}] [CMD] > {cmd_line}")

    @tasks.loop(seconds=2.0)
    async def console_flush_loop(self):
        if not self._console_queue:
            return

        targets = data_manager.get_console_log_targets()
        if not targets:
            self._console_queue.clear()
            return

        chunks = []
        current_lines = []
        current_len = 0

        while self._console_queue:
            line = self._console_queue.popleft()
            if len(line) > 1500:
                line = line[:1497] + "..."
            if current_len + len(line) + 1 > 3800 and current_lines:
                chunks.append("\n".join(current_lines))
                current_lines = [line]
                current_len = len(line)
            else:
                current_lines.append(line)
                current_len += len(line) + 1

        if current_lines:
            chunks.append("\n".join(current_lines))

        self._sending_console = True
        try:
            for chunk in chunks:
                has_err = "[ERR]" in chunk or "Traceback" in chunk or "❌" in chunk
                emb_color = discord.Color.red() if has_err else discord.Color.dark_theme()
                embed = discord.Embed(
                    title="🖥️ Console",
                    description=f"```txt\n{chunk}\n```",
                    color=emb_color,
                    timestamp=datetime.datetime.now()
                )
                embed.set_footer(text="Log-Type: CONSOLE")

                for guild_id, channel_id, _lvl in targets:
                    guild = self.bot.get_guild(int(guild_id)) if str(guild_id).isdigit() else None
                    if not guild:
                        continue
                    channel = guild.get_channel(int(channel_id)) if str(channel_id).isdigit() else None
                    if not channel:
                        continue
                    try:
                        await channel.send(embed=embed)
                    except Exception as e:
                        self._write_raw_console(f"Console-Log Send Failed ({guild_id}): {e}")
        finally:
            self._sending_console = False

    @console_flush_loop.before_loop
    async def before_console_flush(self):
        await self.bot.wait_until_ready()

    async def log_to_guild(self, guild, log_type, title, description, color=discord.Color.light_grey(), fields=None):
        if not guild:
            return
        settings = data_manager.get_log_settings(guild.id)
        if not settings:
            return

        channel_id, level = settings
        level = level.lower()
        if level == 'none':
            return

        should_log = False
        if level == 'trace':
            should_log = True
        elif level == 'full' and log_type in ('commands', 'server', 'interactions', 'error'):
            should_log = True
        elif level == 'bot' and log_type in ('commands', 'interactions'):
            should_log = True
        elif level == 'console' and log_type == 'console':
            should_log = True
        elif level == log_type:
            should_log = True

        if not should_log:
            return
        try:
            channel = guild.get_channel(int(channel_id))
            if not channel:
                return
            embed = discord.Embed(title=title, description=description, color=color, timestamp=datetime.datetime.now())
            embed.set_footer(text=f"Log-Type: {log_type.upper()}")
            if fields:
                for n, v in fields:
                    embed.add_field(name=n, value=v, inline=False)
            await channel.send(embed=embed)
        except Exception as e:
            self._write_raw_console(f"Logging Failed: {e}")

    async def log_error(self, guild: discord.Guild, source: str, error_message: str):
        safe_error = str(error_message)[:4000]
        description = f"**Source:** {source}\n\n**Error:**\n```py\n{safe_error}\n```"
        await self.log_to_guild(guild, "error", "🚨 SYSTEM ERROR", description, discord.Color.brand_red(), None)

    @app_commands.command(name="log", description="Sets the channel for bot & command logs")
    async def log_setup(self, i: discord.Interaction, channel: discord.TextChannel):
        if not i.guild:
            await i.response.send_message(i18n.t("en", "server_only"), ephemeral=True)
            return
        if not (i.user.guild_permissions.administrator or i.user.id in data_manager.DEVELOPER_IDS):
            await i.response.send_message(i18n.t(i, "no_permission"), ephemeral=True)
            return
        curr = data_manager.get_log_settings(i.guild.id)
        lvl = curr[1] if curr else "none"
        data_manager.set_log_settings(i.guild.id, channel.id, lvl)
        await i.response.send_message(f"✅ Log channel set to {channel.mention} (Current level: `{lvl}`).", ephemeral=True)

    # Öffentliche Choices: Nur noch leichte Bot-Level!
    # Datenintensive & Dev-exklusive Level (server, full, console, trace) sind komplett versteckt (nur via Konsole / Dev-Dot aktivierbar).
    @app_commands.command(name="log_level", description="Configures the detail level for the server log channel")
    @app_commands.choices(level=[
        app_commands.Choice(name="❌ None (Off)", value="none"),
        app_commands.Choice(name="🤖 Bot (Commands + Interactions)", value="bot"),
        app_commands.Choice(name="▶️ Commands only", value="commands"),
        app_commands.Choice(name="🖱️ Interactions only", value="interactions"),
        app_commands.Choice(name="🚨 Errors only", value="error"),
    ])
    async def log_level(self, i: discord.Interaction, level: app_commands.Choice[str]):
        if not i.guild:
            await i.response.send_message(i18n.t("en", "server_only"), ephemeral=True)
            return
        if not (i.user.guild_permissions.administrator or i.user.id in data_manager.DEVELOPER_IDS):
            await i.response.send_message(i18n.t(i, "no_permission"), ephemeral=True)
            return

        curr = data_manager.get_log_settings(i.guild.id)
        if not curr:
            await i.response.send_message("⚠️ Please configure a log channel via `/log` first.", ephemeral=True)
            return

        data_manager.set_log_settings(i.guild.id, curr[0], level.value)
        await i.response.send_message(f"✅ Log level set to: **{level.name}**", ephemeral=True)

    @commands.Cog.listener()
    async def on_app_command_completion(self, i: discord.Interaction, cmd):
        if not i.guild:
            return
        ch_mention = i.channel.mention if hasattr(i.channel, "mention") else "Channel"
        txt = f"User: {i.user.mention}\nChannel: {ch_mention}"
        p = []
        try:
            for k, v in i.namespace.__dict__.items():
                p.append(f"{k}: {v}")
        except:
            pass
        await self.log_to_guild(i.guild, "commands", f"▶️ /{cmd.name}", txt, discord.Color.blue(), [("Params", "\n".join(p) if p else "-")])

    @commands.Cog.listener()
    async def on_interaction(self, i: discord.Interaction):
        if not i.guild or i.type == discord.InteractionType.application_command:
            return
        settings = data_manager.get_log_settings(i.guild.id)
        if settings and settings[1] == 'trace':
            await self.log_to_guild(i.guild, "trace", "🔍 Trace", f"Type: {i.type}\nID: {i.data.get('custom_id', '?')}", discord.Color.dark_grey())
            return
        if i.type == discord.InteractionType.component:
            await self.log_to_guild(i.guild, "interactions", "🖱️ Interaction", f"User: {i.user.mention}\nID: `{i.data.get('custom_id', '?')}`", discord.Color.orange())

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, e: discord.AuditLogEntry):
        # Spart unnötige Arbeit, wenn der Server gar kein 'server'/'full'/'trace'-Logging per Konsole aktiviert hat
        settings = data_manager.get_log_settings(e.guild.id)
        if not settings or settings[1].lower() not in ('server', 'full', 'trace'):
            return

        f = []
        if hasattr(e, 'changes'):
            c_str = ""
            try:
                for c in e.changes:
                    c_str += f"{c.attribute}: {c.before} -> {c.after}\n"
            except:
                pass
            if c_str:
                f.append(("Changes", c_str[:1000]))

        try:
            target_info = str(e.target)
        except Exception:
            target_info = "Unknown (None)"

        user_m = e.user.mention if e.user else "Unknown"
        await self.log_to_guild(e.guild, "server", "🛡️ Server Audit", f"User: {user_m}\nAction: {e.action.name}\nTarget: {target_info}", discord.Color.purple(), f)

    @commands.Cog.listener()
    async def on_app_command_error(self, i: discord.Interaction, e):
        if not i.guild:
            return
        tb = "".join(traceback.format_exception(type(e), e, e.__traceback__))[:1000]
        await self.log_to_guild(i.guild, "console", "⚠️ Unhandled Error", f"Cmd: {i.command.name if i.command else '?'}\nErr: {e}", discord.Color.red(), [("Trace", f"```py\n{tb}```")])


async def setup(bot):
    await bot.add_cog(Logging(bot))
