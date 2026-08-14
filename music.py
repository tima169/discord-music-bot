import asyncio
import datetime
import traceback
import re
from functools import partial

import disnake
from disnake.ext import commands
from yt_dlp import YoutubeDL

URL_REG = re.compile(r'https?://(?:www\.)?.+')
YOUTUBE_VIDEO_REG = re.compile(r"(https?://)?(www\.)?youtube\.(com|nl)/watch\?v=([-\w]+)")
EMBED_COLOR = disnake.Colour.from_rgb(44, 45, 49)

YDL_OPTIONS = {
    'noplaylist': True,
    'nocheckcertificate': True,
    'ignoreerrors': False,
    'logtostderr': False,
    'quiet': True,
    'no_warnings': True,
    'retries': 5,
    'extract_flat': 'in_playlist',
    'cachedir': False,
    'extractor_args': {
        'youtube': {
            'skip': ['hls', 'dash'],
            'player_skip': ['js', 'configs', 'webpage'],
        },
        'youtubetab': ['webpage'],
    },
}

FFMPEG_OPTIONS = {
    'before_options': '-nostdin -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5',
    'options': '-vn',
}

ytdl = YoutubeDL(YDL_OPTIONS)


def fix_characters(text: str) -> str:
    """Discord-embeds vertragen sich schlecht mit gewissen Zeichen aus YouTube-Titeln."""
    replaces = [
        ('&quot;', '"'), ('&amp;', '&'),
        ('(', '\u0028'), (')', '\u0029'),
        ('[', '【'), (']', '】'),
        ("  ", " "), ("*", '"'), ("_", ' '),
        ("{", "\u0028"), ("}", "\u0029"),
    ]
    for old, new in replaces:
        text = text.replace(old, new)
    return text


class YTDLSource(disnake.PCMVolumeTransformer):
    """Wrapper, der eine URL in eine abspielbare ffmpeg-Audioquelle verwandelt."""

    def __init__(self, source):
        super().__init__(source)

    @classmethod
    async def source(cls, url, *, ffmpeg_opts):
        return cls(disnake.FFmpegPCMAudio(url, **ffmpeg_opts))


class MusicPlayer:
    """Warteschlange + Zustand für EINEN Discord-Server (Guild)."""

    def __init__(self, inter: commands.Context):
        self.inter = inter
        self.bot = inter.bot
        self.queue = []
        self.current = None
        self.event = asyncio.Event()
        self.timeout_task = None
        self.channel: disnake.VoiceChannel = None
        self.exiting = False
        self.locked = False

    async def player_timeout(self):
        # Bot verlässt den Kanal, wenn 60s lang nichts Neues in der Queue ist.
        await asyncio.sleep(60)
        self.exiting = True
        self.bot.loop.create_task(self.inter.cog.destroy_player(self.inter))

    async def process_next(self):
        """Prüft die Queue und entscheidet: nächsten Song starten oder Timeout setzen."""
        self.event.clear()

        if self.locked or self.exiting:
            return
        try:
            self.timeout_task.cancel()
        except Exception:
            pass

        if not self.queue:
            self.timeout_task = self.bot.loop.create_task(self.player_timeout())
            embed = disnake.Embed(
                description="Очередь пуста...\nБот отключится через минуту, если не будет новых песен.",
                color=EMBED_COLOR,
            )
            await self.inter.channel.send(embed=embed)
            return

        await self.start_play()

    async def renew_url(self):
        """Holt die abspielbaren Formate für den nächsten Song in der Queue."""
        info = self.queue.pop(0)
        self.current = info

        try:
            if info['formats']:
                return info
        except KeyError:
            pass

        url = info.get('webpage_url', info.get('url'))
        to_run = partial(ytdl.extract_info, url=url, download=False)
        return await self.bot.loop.run_in_executor(None, to_run)

    def ffmpeg_after(self, error):
        """Callback von ffmpeg (läuft in eigenem Thread) -> signalisiert dem Event-Loop: fertig."""
        if error:
            print(f"ffmpeg error: {error}")
        self.event.set()

    async def start_play(self):
        await self.bot.wait_until_ready()

        if self.exiting:
            return
        self.event.clear()

        try:
            info = await self.renew_url()
        except Exception as e:
            traceback.print_exc()
            try:
                await self.inter.channel.send(embed=disnake.Embed(
                    description=f"**Ошибка при воспроизведении:\n[{self.current['title']}]"
                                f"({self.current['webpage_url']})**```css\n{e}\n```",
                    color=EMBED_COLOR))
            except Exception:
                pass
            self.locked = True
            await asyncio.sleep(6)
            self.locked = False
            await self.process_next()
            return

        url = ""
        for fmt in info['formats']:
            if fmt['ext'] == 'm4a':
                url = fmt['url']
                break
        if not url:
            url = info['formats'][0]['url']

        try:
            if self.channel != self.inter.me.voice.channel:
                self.channel = self.inter.me.voice.channel
                await self.inter.guild.voice_client.move_to(self.channel)
        except AttributeError:
            return

        source = await YTDLSource.source(url, ffmpeg_opts=FFMPEG_OPTIONS)
        self.inter.guild.voice_client.play(source, after=self.ffmpeg_after)

        try:
            embed = disnake.Embed(
                description=(
                    f"**Сейчас играет:**\n[**{info['title']}**]({info['webpage_url']})\n\n"
                    f"**Продолжительность:** `{datetime.timedelta(seconds=info['duration'])}`"
                ),
                color=EMBED_COLOR,
            )
            if thumb := info.get('thumbnail'):
                embed.set_thumbnail(url=thumb)
            await self.inter.channel.send(embed=embed)
        except Exception:
            traceback.print_exc()

        await self.event.wait()
        source.cleanup()
        self.current = None
        await self.process_next()


class Music(commands.Cog):
    """Minimaler Musik-Bot: /music play, /music stop."""

    def __init__(self, bot):
        if not hasattr(bot, 'players'):
            bot.players = {}
        self.bot = bot

    def get_player(self, inter) -> MusicPlayer:
        player = self.bot.players.get(inter.guild.id)
        if not player:
            player = MusicPlayer(inter)
            self.bot.players[inter.guild.id] = player
        return player

    async def destroy_player(self, inter):
        player = self.bot.players.get(inter.guild.id)
        if not player:
            return
        player.exiting = True
        try:
            player.timeout_task.cancel()
        except Exception:
            pass
        del self.bot.players[inter.guild.id]

        if inter.guild.voice_client:
            await inter.guild.voice_client.disconnect()

    async def search_yt(self, item: str):
        """Nimmt einen Suchbegriff ODER Link entgegen, gibt eine Liste abspielbarer Tracks zurück."""
        if (yt_url := YOUTUBE_VIDEO_REG.match(item)):
            item = yt_url.group()
        elif not URL_REG.match(item):
            item = f"ytsearch:{item}"

        to_run = partial(ytdl.extract_info, url=item, download=False)
        info = await self.bot.loop.run_in_executor(None, to_run)

        entries = info.get("entries", [info])
        if info.get("extractor_key") == "YoutubeSearch":
            entries = entries[:1]

        tracks = []
        for t in entries:
            duration = t.get('duration')
            if not duration:
                continue
            url = t.get('webpage_url') or t['url']
            if not URL_REG.match(url):
                url = f"https://www.youtube.com/watch?v={url}"
            tracks.append({
                'url': url,
                'title': fix_characters(t['title']),
                'uploader': t['uploader'],
                'duration': duration,
            })
        return tracks

    @commands.slash_command()
    async def music(self, inter: disnake.ApplicationCommandInteraction):
        pass

    @music.sub_command(name="play", description="включить музыку с ютуба.")
    async def play(
        self,
        inter: disnake.ApplicationCommandInteraction,
        query: str = commands.Param(description="Имя или ссылка на музыку."),
    ):
        if not inter.author.voice:
            await inter.send(embed=disnake.Embed(
                description="Чтобы слушать музыку, сначала подключитесь к голосовому каналу.",
                color=EMBED_COLOR))
            return

        await inter.response.defer(ephemeral=False)
        try:
            songs = await self.search_yt(query.strip("<>"))
        except Exception:
            songs = []

        if not songs:
            await inter.edit_original_message(embed=disnake.Embed(
                description="Ничего не найдено.", color=EMBED_COLOR))
            return

        player = self.get_player(inter)
        for song in songs:
            song['requester'] = inter.author
            player.queue.append(song)

        label = songs[0]['title'] if len(songs) == 1 else f"{len(songs)} треков"
        await inter.edit_original_message(embed=disnake.Embed(
            description=f"`{label}` добавлено в очередь.", color=EMBED_COLOR))

        vc = inter.guild.voice_client
        if not vc or not vc.is_connected():
            player.channel = inter.author.voice.channel
            await player.channel.connect(timeout=None, reconnect=False)

        if not vc or (not vc.is_playing() and not vc.is_paused()):
            await player.process_next()

    @music.sub_command(name="stop", description="остановить плеер и отключиться от канала.")
    async def stop(self, inter: disnake.ApplicationCommandInteraction):
        player = self.bot.players.get(inter.guild.id)
        if not player:
            await inter.send(embed=disnake.Embed(description="Бот неактивен.", color=EMBED_COLOR))
            return

        await self.destroy_player(inter)
        await inter.send(embed=disnake.Embed(description="Плеер остановлен.", color=EMBED_COLOR))


def setup(bot):
    bot.add_cog(Music(bot))
