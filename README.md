# Discord Music Bot

A small Discord bot built with [disnake](https://disnake.dev/) that plays audio
from YouTube in a voice channel, with a per-server queue.

## How it works

- **`yt-dlp`** resolves a search query or link into a direct, streamable
  audio URL (it does not download or play anything itself).
- **`ffmpeg`** takes that URL and streams the decoded audio into the Discord
  voice channel (via `disnake.FFmpegPCMAudio`).
- **`MusicPlayer`** (one instance per server) holds the queue and drives the
  playback loop: `start_play` plays the current track and waits on an
  `asyncio.Event`; `ffmpeg_after` sets that event when ffmpeg finishes;
  `process_next` then checks the queue and either plays the next track or
  starts a 60-second idle timer that disconnects the bot.

## Commands

| Command | Description |
|---|---|
| `/music play <query>` | Search YouTube (or paste a link) and queue it. Joins your voice channel if not already connected. |
| `/music stop` | Stop playback and leave the voice channel. |

## Setup

```bash
pip install -r requirements.txt
```

You also need **ffmpeg** installed and available on your system `PATH`
(this is a separate binary, not a Python package):

- Windows: download from ffmpeg.org and add it to PATH
- macOS: `brew install ffmpeg`
- Linux: `sudo apt install ffmpeg`

Copy `.env.example` to `.env` and add your bot token:

```bash
cp .env.example .env
```

Run it:

```bash
python main.py
```

## Project structure

```
main.py     - entry point, loads the cog
music.py    - the actual music cog (queue, playback, commands)
```
