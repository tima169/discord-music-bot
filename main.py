import os

import disnake
from disnake.ext import commands
from dotenv import load_dotenv

load_dotenv()

intents = disnake.Intents.default()
intents.message_content = True
intents.voice_states = True

bot = commands.InteractionBot(intents=intents)
bot.load_extension("music")


@bot.event
async def on_ready():
    print(f"Eingeloggt als {bot.user} (ID: {bot.user.id})")


if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError("DISCORD_TOKEN fehlt. Siehe .env.example")
    bot.run(token)
