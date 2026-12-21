import discord
from discord import app_commands
from discord.ext import commands
import os
import data_manager
import i18n


class HelpSelect(discord.ui.Select):
    def __init__(self, lang: str):
        self.lang = lang
        options = [
            discord.SelectOption(label=i18n.t(lang, "help_cat_general"), value="general", emoji="ℹ️"),
            discord.SelectOption(label=i18n.t(lang, "help_cat_training"), value="training", emoji="🏃"),
            discord.SelectOption(label=i18n.t(lang, "help_cat_bonus"), value="bonus", emoji="🏅"),
            discord.SelectOption(label=i18n.t(lang, "help_cat_tournament"), value="tournament", emoji="🏆"),
            discord.SelectOption(label=i18n.t(lang, "help_cat_voting"), value="voting", emoji="🗳️"),
            discord.SelectOption(label=i18n.t(lang, "help_cat_tools"), value="tools", emoji="🛠️"),
            discord.SelectOption(label=i18n.t(lang, "help_cat_admin"), value="admin", emoji="⚙️"),
        ]
        super().__init__(placeholder=i18n.t(lang, "help_ph"), min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        contact = os.getenv("LEGAL_CONTACT", "@_nonamehd_")
        bot_name = data_manager.BOT_NAME
        cat = self.values[0]

        embed = discord.Embed(
            title=i18n.t(lang, f"help_sec_{cat}_t", bot_name=bot_name),
            description=i18n.t(lang, f"help_sec_{cat}_d", bot_name=bot_name, contact=contact),
            color=discord.Color.blue()
        )
        embed.set_footer(text=f"{bot_name} • /bugs | /privacy")
        await interaction.response.edit_message(embed=embed, view=HelpView(lang))


class HelpView(discord.ui.View):
    def __init__(self, lang: str):
        super().__init__(timeout=300)
        self.add_item(HelpSelect(lang))


class Help(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="help", description="Displays an overview of all commands, features & permissions")
    async def help_cmd(self, interaction: discord.Interaction):
        lang = i18n.get_interaction_lang(interaction, prefer_guild=False)
        contact = os.getenv("LEGAL_CONTACT", "@_nonamehd_")
        embed = discord.Embed(
            title=i18n.t(lang, "help_title", bot_name=data_manager.BOT_NAME),
            description=i18n.t(lang, "help_desc", contact=contact),
            color=discord.Color.blue()
        )
        await interaction.response.send_message(embed=embed, view=HelpView(lang), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Help(bot))
