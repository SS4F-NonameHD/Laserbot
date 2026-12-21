import sys
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import asyncio
from datetime import datetime, timedelta
import discord
from discord.ext import commands
from dotenv import load_dotenv
import data_manager
from command_translator import LaserbotCommandTranslator

load_dotenv(os.path.join(BASE_DIR, '.env'))

BOT_NAME = os.getenv('BOT_NAME', 'Laserbot')
ALL_VALID_LOG_LEVELS = ('none', 'bot', 'commands', 'interactions', 'error', 'server', 'full', 'console', 'trace')

class Laserbot(commands.Bot):
    def __init__(self):
        super().__init__(
            command_prefix="!",
            intents=discord.Intents.all(),
            help_command=None
        )
        self._console_task = None

    async def setup_hook(self):
        await self.tree.set_translator(LaserbotCommandTranslator())

        commands_dir = os.path.join(BASE_DIR, 'commands')
        if os.path.exists(commands_dir):
            for filename in sorted(os.listdir(commands_dir)):
                if filename.endswith('.py') and not filename.startswith('_'):
                    await self.load_extension(f'commands.{filename[:-3]}')
                    print(f'Loaded extension: {filename}')

        await self.tree.sync()
        print("Slash commands & localizations synchronized.")

        if self._console_task is None:
            self._console_task = asyncio.create_task(self.console_listener())

    async def on_ready(self):
        activity_name = os.getenv('BOT_ACTIVITY', 'Lasertag | /help')
        await self.change_presence(activity=discord.Game(name=activity_name))
        print(f'Logged in as {self.user} ({BOT_NAME})! (Type "help" in console for Developer commands)')

    async def console_listener(self):
        """Liest Developer-Befehle direkt aus der Apollo/Pterodactyl-Konsole (sys.stdin)."""
        await self.wait_until_ready()
        loop = asyncio.get_running_loop()

        while not self.is_closed():
            try:
                line = await loop.run_in_executor(None, sys.stdin.readline)
            except Exception as e:
                print(f"[Console] Stdin listener stopped: {e}")
                break

            if not line:
                await asyncio.sleep(5)
                continue

            raw_cmd = line.strip()
            if not raw_cmd:
                continue

            logging_cog = self.get_cog("Logging")
            if logging_cog and hasattr(logging_cog, "enqueue_console_input"):
                logging_cog.enqueue_console_input(raw_cmd)

            await self.handle_console_command(raw_cmd)

    async def handle_console_command(self, raw_cmd: str):
        parts = raw_cmd.split()
        cmd = parts[0].lower().lstrip("/!")

        if cmd == "help":
            print(
                f"=== {BOT_NAME} Console Developer Commands ===\n"
                "  servers                                               -> List all connected servers & active log levels\n"
                "  log_level <server_id> <level>                         -> Set/disable any log level (incl. server, full, console, trace, none)\n"
                "  dev_ban list                                          -> List globally banned users\n"
                "  dev_ban ban <user_id> [hours|0] [reason]              -> Globally ban user (0 = permanent)\n"
                "  dev_ban unban <user_id>                               -> Remove global ban\n"
                "  dev_gdpr export <user_id>                             -> Save cross-server GDPR export to ./gdpr_exports/\n"
                "  dev_gdpr erase <user_id>                              -> Erase all personal user data (Art. 17 GDPR)\n"
                "  tournament_update_old [server_id]                     -> Refresh tournament embeds (all servers or specific server_id)\n"
                "============================================="
            )

        elif cmd == "servers":
            if not self.guilds:
                print("[servers] Bot is currently not in any servers.")
                return
            print(f"[servers] Connected servers ({len(self.guilds)}):")
            for g in sorted(self.guilds, key=lambda x: x.name.lower()):
                log_cfg = data_manager.get_log_settings(g.id)
                lvl_str = f"{log_cfg[1]} (ch: {log_cfg[0]})" if log_cfg else "none"
                s_cfg = data_manager.get_server_settings(g.id)
                print(f"  - {g.id} | {g.name} | Members: {g.member_count} | Lang: {s_cfg['language']} | Log: {lvl_str}")

        elif cmd == "log_level":
            if len(parts) < 3 or not parts[1].isdigit():
                print(f"[log_level] Usage: log_level <server_id> <{'|'.join(ALL_VALID_LOG_LEVELS)}>")
                return
            gid, lvl = parts[1], parts[2].lower()
            if lvl not in ALL_VALID_LOG_LEVELS:
                print(f"[log_level] Invalid level '{lvl}'. Allowed: {', '.join(ALL_VALID_LOG_LEVELS)}")
                return
            ok, info = data_manager.update_log_level_only(gid, lvl)
            if ok:
                g_obj = self.get_guild(int(gid))
                g_name = g_obj.name if g_obj else gid
                print(f"[log_level] ✅ Server '{g_name}' ({gid}) log level set to '{lvl}' (Channel ID: {info}).")
            else:
                print(f"[log_level] ❌ Failed for {gid}: {info}")

        elif cmd == "dev_ban":
            if len(parts) < 2:
                print("[dev_ban] Usage: dev_ban <list|ban|unban> [user_id] [hours|0] [reason]")
                return
            sub = parts[1].lower()
            if sub == "list":
                rows = data_manager.get_all_global_blacklisted()
                if not rows:
                    print("[dev_ban] Global blacklist is empty.")
                else:
                    print(f"[dev_ban] Globally banned users ({len(rows)}):")
                    for uid, utime, rsn in rows:
                        exp = utime.strftime("%d.%m.%Y %H:%M") if utime else "Permanent"
                        print(f"  - {uid} | Until: {exp} | Reason: {rsn}")
                return

            if len(parts) < 3 or not parts[2].isdigit():
                print("[dev_ban] Error: Valid numeric user_id required.")
                return
            uid = parts[2]
            if int(uid) in data_manager.DEVELOPER_IDS:
                print("[dev_ban] ❌ Cannot ban a Developer ID.")
                return

            if sub == "ban":
                hours = int(parts[3]) if (len(parts) >= 4 and parts[3].isdigit()) else 0
                reason = " ".join(parts[4:]) if len(parts) > 4 else "Terms of Service violation"
                unban_dt = (datetime.now() + timedelta(hours=hours)) if hours > 0 else None
                if data_manager.blacklist_global_user(uid, unban_dt, reason):
                    dur = f"{hours}h" if hours > 0 else "Permanent"
                    print(f"[dev_ban] ✅ User {uid} globally banned ({dur} | Reason: {reason}).")
                else:
                    print("[dev_ban] ❌ Database error.")
            elif sub == "unban":
                if data_manager.unblacklist_global_user(uid):
                    print(f"[dev_ban] ✅ Global ban removed for {uid}.")
                else:
                    print("[dev_ban] ❌ Database error.")
            else:
                print("[dev_ban] Unknown action. Use list, ban, or unban.")

        elif cmd == "dev_gdpr":
            if len(parts) < 3 or not parts[2].isdigit():
                print("[dev_gdpr] Usage: dev_gdpr <export|erase> <user_id>")
                return
            sub, uid = parts[1].lower(), parts[2]
            if sub == "export":
                from commands.setup import format_gdpr_report
                raw = data_manager.get_dsgvo_data(uid)
                txt = format_gdpr_report(uid, raw)
                export_dir = os.path.join(BASE_DIR, "gdpr_exports")
                os.makedirs(export_dir, exist_ok=True)
                fpath = os.path.join(export_dir, f"GDPR_Export_{uid}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
                with open(fpath, "w", encoding="utf-8") as f:
                    f.write(txt)
                print(f"[dev_gdpr] ✅ GDPR export saved to: {fpath}")
            elif sub == "erase":
                if data_manager.delete_all_user_data(uid):
                    print(f"[dev_gdpr] ✅ All personal data erased for User ID {uid}.")
                else:
                    print(f"[dev_gdpr] ❌ Database error while erasing {uid}.")
            else:
                print("[dev_gdpr] Unknown action. Use export or erase.")

        elif cmd in ("tournament_update_old", "update_old"):
            target_guild_id = parts[1] if (len(parts) >= 2 and parts[1].isdigit()) else None
            tourn_cog = self.get_cog("Tournaments")
            if not tourn_cog or not hasattr(tourn_cog, "run_update_old_console"):
                print("[tournament_update_old] ❌ Tournaments cog (or console runner) not ready yet.")
                return
            asyncio.create_task(tourn_cog.run_update_old_console(target_guild_id))

        else:
            print(f"[Console] Unknown command: '{raw_cmd}'. Type 'help' for available commands.")


bot = Laserbot()

token = os.getenv('DISCORD_TOKEN')
if token:
    bot.run(token)
else:
    print("Please check DISCORD_TOKEN in .env!")
