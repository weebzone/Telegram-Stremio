<p align="center">
  <img src="assets/brand/banner.png" alt="Telegram Stremio — Media Server" width="720"/>
</p>

<p align="center">
  A powerful, self-hosted <b>Telegram Stremio Media Server</b> built with <b>FastAPI</b>, <b>MongoDB</b>, and <b>PyroFork</b> — turn your Telegram channels into a private streaming library you watch in <b>Stremio</b> / <b>Nuvio</b>.
</p>

<p align="center">
  <a href="https://donate.weebzonex.workers.dev"><img src="https://img.shields.io/badge/❤️%20Donate-Support%20the%20developer-e11d48" alt="Donate" /></a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/UV%20Package%20Manager-2B7A77?logo=uv&logoColor=white" alt="UV Package Manager" />
  <img src="https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/MongoDB-47A248?logo=mongodb&logoColor=white" alt="MongoDB" />
  <img src="https://img.shields.io/badge/PyroFork-EE3A3A?logo=python&logoColor=white" alt="PyroFork" />
  <img src="https://img.shields.io/badge/Stremio-8D3DAF?logo=stremio&logoColor=white" alt="Stremio" />
  <img src="https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white" alt="Docker" />
</p>

---

## 🧭 Contents

* [🚀 What is this?](#-what-is-this)
* [🖥️ The web panel](#️-the-web-panel)
* [✨ Key Features](#-key-features)
* [🗂️ Organizing Your Channels](#️-organizing-your-channels-recommended)
* [📤 Adding Files by Forwarding (filename rules)](#-adding-files-by-forwarding-filename-rules)
  * [🎥 Movies](#-movies)
  * [📺 TV Shows](#-tv-shows)
  * [🧩 Split Files (`.001`, `.002` …)](#-split-files-001-002-)
  * [🎞️ Combined / Season-Pack Files](#️-combined--season-pack-files)
* [🖐️ Adding Files Manually (Goa trip, lectures, One Piece)](#️-adding-files-manually-goa-trip-lectures-one-piece)
* [💬 Subtitles (filename rules & manual add)](#-subtitles-filename-rules--manual-add)
  * [🔤 Supported subtitle filenames](#-supported-subtitle-filenames)
  * [🌍 Language name & code support](#-language-name--code-support)
  * [🖐️ Adding a subtitle manually](#️-adding-a-subtitle-manually)
* [📚 Catalogs Explained](#-catalogs-explained)
  * [🤖 Auto Catalogs](#-auto-catalogs)
  * [🎯 Custom Catalogs](#-custom-catalogs)
  * [🔒 Private, Exclusive & Searchable](#-private-exclusive--searchable)
* [📡 Special Channels](#-special-channels)
  * [🌀 Anime Channel](#-anime-channel)
  * [🔍 Global Search](#-global-search)
  * [📢 Announcement Channel](#-announcement-channel)
  * [🚑 Skip Channel](#-skip-channel)
* [🏷️ Fixing Wrong Metadata](#️-fixing-wrong-metadata)
* [🛠️ Managing Your Server (logs, restart, update)](#️-managing-your-server-logs-restart-update)
* [💳 Subscriptions & Access](#-subscriptions--access)
* [🔧 First-Time Setup (config.env)](#-first-time-setup-configenv)
* [🎛️ Web Settings Page (every option explained)](#️-web-settings-page-every-option-explained)
* [🚀 Deployment](#-deployment)
  * [🐙 Heroku](#-heroku-guide)
  * [🐳 VPS (recommended)](#-vps-guide-recommended)
  * [🆓 Koyeb / Render / orkestr (free)](#-free-hosting-koyeb-render-orkestr)
  * [☁️ Cloudflare streaming (optional)](#️-cloudflare-streaming-optional)
  * [🤖 Users' own bots & per-user Cloudflare](#-users-own-bots--per-user-cloudflare)
* [📺 Watch in Nuvio / Stremio](#-watch-in-nuvio--stremio)
* [🏅 Contributors](#-contributors)

---

# 🚀 What is this?

This is a **self-hosted media server** that streams your **Telegram files** straight into **Stremio** (or **Nuvio**). You forward a movie/episode to your channel, and it instantly becomes a permanent, no-expiry streaming link — with posters, descriptions, seasons and episodes, just like a real streaming app.

Everything is managed from a friendly **web panel** — no coding, and almost no bot commands.

---

# 🖥️ The web panel

Manage everything from a web panel built on the TeleStremio app design: three themes (**Paper**, **Ink**, **Night**), a phone layout with a bottom dock, and keyboard shortcuts (<kbd>Ctrl</kbd>/<kbd>⌘</kbd> + <kbd>K</kbd>).

<p align="center">
  <a href="https://weebzone.github.io/Telegram-Stremio/"><img src="https://img.shields.io/badge/Website-E9A23B?style=for-the-badge&logo=googlechrome&logoColor=white" alt="Website" /></a>
  <a href="https://weebzone.github.io/Telegram-Stremio/setup.html"><img src="https://img.shields.io/badge/Step--by--step%20setup%20guide-1F2937?style=for-the-badge&logo=readthedocs&logoColor=white" alt="Setup guide" /></a>
</p>

<p align="center">
  <a href="https://weebzone.github.io/Telegram-Stremio/video/demo.mp4"><img src="docs/video/demo.gif" width="100%" alt="60-second tour of the web panel" /></a>
  <br /><sub>60-second tour of the web panel. <a href="https://weebzone.github.io/Telegram-Stremio/video/demo.mp4">Watch it as a video</a>.</sub>
</p>

<p align="center">
  <img src="docs/shots/ink-home.webp" width="49%" alt="Home" />
  <img src="docs/shots/paper-media.webp" width="49%" alt="Media library" />
</p>
<p align="center">
  <img src="docs/shots/ink-title.webp" width="49%" alt="Title editor" />
  <img src="docs/shots/paper-episodes.webp" width="49%" alt="Episodes" />
</p>
<p align="center">
  <img src="docs/shots/night-catalogs.webp" width="49%" alt="Catalogs" />
  <img src="docs/shots/ink-palette.webp" width="49%" alt="Command palette" />
</p>

<table>
  <tr>
    <td><img src="docs/shots/ink-phone-home.webp" width="150" alt="Home on a phone" /></td>
    <td><img src="docs/shots/paper-phone-media.webp" width="150" alt="Media on a phone" /></td>
    <td><img src="docs/shots/ink-phone-title.webp" width="150" alt="Episodes on a phone" /></td>
    <td><img src="docs/shots/night-phone-movie.webp" width="150" alt="Movie on a phone" /></td>
    <td><img src="docs/shots/paper-phone-catalogs.webp" width="150" alt="Catalogs on a phone" /></td>
  </tr>
</table>

<sub>Screenshots from a live server. Names, IDs, keys and links are blurred.</sub>

---

<a name="-dont-have-a-server-use-the-telestremio-android-app"></a>

## 📱 Don't have a server? Use the TeleStremio app

No VPS, no Docker, no MongoDB — **TeleStremio** runs this whole idea **on your phone or computer**. It logs into your Telegram, indexes the movies and series in your channels, hosts a local Stremio / Nuvio addon and streams straight from Telegram, starting while the file is still downloading.

<p align="center">
  <a href="https://github.com/weebzone/Telegram-Stremio/releases/latest">
    <img src="https://img.shields.io/badge/Android-F59E0B?style=for-the-badge&logo=android&logoColor=white" alt="Download for Android" />
  </a>
  <a href="https://github.com/weebzone/Telegram-Stremio/releases/latest">
    <img src="https://img.shields.io/badge/Windows%20·%20macOS%20·%20Linux-1F2937?style=for-the-badge&logo=github&logoColor=white" alt="Download for desktop" />
  </a>
  <a href="https://weebzone.github.io/TeleStremio/">
    <img src="https://img.shields.io/badge/Website%20%26%20setup%20guide-E9A23B?style=for-the-badge&logo=googlechrome&logoColor=white" alt="Website" />
  </a>
</p>

<p align="center">
  <img src="https://weebzone.github.io/TeleStremio/shots/ink-home.webp" width="760" alt="TeleStremio on the desktop" />
</p>

<table>
  <tr>
    <td><img src="https://weebzone.github.io/TeleStremio/shots/ink-phone-home.webp" width="150" alt="Home" /></td>
    <td><img src="https://weebzone.github.io/TeleStremio/shots/ink-phone-library.webp" width="150" alt="Library" /></td>
    <td><img src="https://weebzone.github.io/TeleStremio/shots/ink-phone-title.webp" width="150" alt="Title" /></td>
    <td><img src="https://weebzone.github.io/TeleStremio/shots/ink-phone-channels.webp" width="150" alt="Channels" /></td>
    <td><img src="https://weebzone.github.io/TeleStremio/shots/ink-phone-settings.webp" width="150" alt="Settings" /></td>
  </tr>
</table>

**Get started:** install the app → sign in with your phone number or QR → add your channels (@username, t.me link, invite link or chat id) → scan → paste the addon URL into Stremio or Nuvio. Outside your home Wi-Fi? Use [Tailscale](https://tailscale.com/download). One-line installers and the full guide are on the [website](https://weebzone.github.io/TeleStremio/).

**Already running this server?** Open **Settings → Backup → Library for TeleStremio** here, then in the app **Settings → Backup → Import file**. Movies, series and channels come across and play right away; new posts are picked up from where the server stopped.

### ⚖️ App vs. the full self-hosted server

The app is made for personal, single-user use, so it's lighter than the full server in this repo:

| | 📱 TeleStremio App | 🖥️ Self-hosted server |
|---|---|---|
| **Hosting** | Android phone / TV, Windows, macOS, Linux, headless server | VPS / Docker + MongoDB |
| **Users** | Single user (you) | Multi-user with access tokens |
| **Library** | Indexed from your channels, kept up to date | Full indexed database |
| **Catalogs** | Trending, Latest Releases, auto + custom catalogs, Nuvio collections | Auto + custom catalogs, requests |
| **Access control** | — | Subscriptions, tokens, admin panel |
| **Extras** | Backups to Telegram, import from this server, metadata in 46 languages | Analytics, backups, announcements, MediaFlow proxy, RPDB / Fanart |
| **Uptime** | While the device is on (24/7 in headless mode) | 24/7 |
| **Remote access** | Via Tailscale | Public URL out of the box |

**In short:** use the **app** if you just want to watch your own Telegram files without hosting anything; use the **full server** for multi-user sharing, subscriptions and always-on reliability.

---

## ✨ Key Features

- ⚡ **Ultra-fast, permanent streaming links** (no expiry)
- 🎬 **Automatic posters & details** from IMDb / TMDb
- 📚 **Auto & custom catalogs** (organize by language, platform, or your own lists)
- 🔐 **Private / exclusive catalogs** for premium content
- 💳 **Subscriptions & access control** built in
- 🧩 **Split-file & multi-part playback** as one stream (incl. `.zip.001` split archives)
- 🌀 **Anime-aware** metadata for anime channels
- 🔍 **Global Search** across extra channels (now streams split & `.zip` archives too)
- 🔐 **In-app Telegram login** — connect your user session from the Settings page (phone → code → 2FA), no manual session string needed
- 🎚️ **Per-user addon settings** — each token can pick quality sort order, filter qualities, and hide/reorder catalogs
- 📊 **User activity dashboard** — see who's online, what's now-playing, plus location, ISP, device/app & VPN
- 📢 **New-content announcements** with one-tap **Stremio / Nuvio deep-link** buttons that open the exact title
- 🔎 **Search by name, IMDb or TMDB id/link** everywhere (manual add, rescan & upload sessions)
- 🏷️ **Auto-stamps the IMDb/TMDb link** into indexed captions, so forwarding a file again matches instantly
- 🚑 **Skip Channel** — files that fail to index are set aside with a "what to fix" note
- 🖥️ **Full web configuration panel** — no restarts for most changes
- 🗄️ **Multiple databases & bot tokens** for scale and speed

---

## 📱 Nuvio Integration & Collections Setup

`Telegram-Stremio` seamlessly supports **Nuvio** alongside Stremio! To ensure collections load without errors, follow this step-by-step setup order.

---

### ⚠️ Crucial Order of Setup (Avoid Addon Errors)

> [!IMPORTANT]
> **Always install the Addon Manifest FIRST before importing Collections!**  
> Nuvio collections link directly to your server's catalog IDs (`telegram.media.<token>`). If you import a collection without installing the addon manifest first, Nuvio will show blank rows or "Addon not found" errors.

```
Step 1: Install Addon Manifest  ──►  Step 2: Import Collection URL  ──►  Step 3: Enjoy Streaming
```

---

### Step 1: Install Addon Manifest (Stremio & Nuvio)
* **URL:** `https://<YOUR_DOMAIN>/stremio/<TOKEN>/manifest.json`
* **In Nuvio:** Go to **Addons (🧩)** → click **Add Addon (+)** → paste your Manifest URL → click **Install**.
* This registers your personal media catalogs with Nuvio's playback engine.

---

### Step 2: Import Nuvio Collections & Logo Buttons
After installing the addon manifest, import your preferred collection layout:

* **Master 4-in-1 Collection URL (Recommended):**  
  `https://<YOUR_DOMAIN>/stremio/<TOKEN>/nuvio-collection.json`  
  *(Includes Discover, Streaming Platforms, Franchises & Universes, and Regional & Spotlight all in one)*

* **Modular Collection URLs (For Separate Tabs):**
  * **Discover:** `https://<YOUR_DOMAIN>/stremio/<TOKEN>/nuvio-discover-collection.json`
  * **Streaming Platforms:** `https://<YOUR_DOMAIN>/stremio/<TOKEN>/nuvio-ott-collection.json`
  * **Franchises & Universes:** `https://<YOUR_DOMAIN>/stremio/<TOKEN>/nuvio-franchises-collection.json`
  * **Regional & Spotlight:** `https://<YOUR_DOMAIN>/stremio/<TOKEN>/nuvio-spotlight-collection.json`

**How to Import in Nuvio:**
1. Open Nuvio and tap **Settings (⚙️)**.
2. Select **Collections** → tap **Import (+)**.
3. Choose **Import from URL**, paste your collection link, and tap **Save**.
4. Return to the Nuvio Home Screen to see your horizontal landscape cards (*Discover, Netflix, Prime Video, JioHotstar, Apple TV+, HBO Max, Sagas, Bollywood, Anime, K-Drama, Seasonal Specials*).

---

### Step 3: Server Host Prerequisites & Troubleshooting

> [!TIP]
> **Why are my OTT or Regional rows empty or showing default movies?**
> 1. Log in to your **Web Admin Dashboard → Catalogs**.
> 2. Ensure the built-in **Auto Catalogs** (**Netflix, Prime Video, JioHotstar, Apple TV, Bollywood, Anime, etc.**) are enabled.
> 3. Click **Sync Catalogs** to index content from your media channels into these collection categories.
>
> **Encountered an "Addon Error" or "Join Required" card?**
> * **Join Required:** You must join your admin's Telegram subscription channel/group. Wait 2 minutes after joining for verification.
> * **Plan Expired:** Your subscription period has ended. Open the Telegram bot and renew your plan.
> * **Limit Reached:** Your daily or monthly streaming bandwidth limit was reached. Contact the server admin to upgrade your tier.

---

# 🗂️ Organizing Your Channels (recommended)

You *can* dump everything into one AUTH channel — but keeping content in **separate channels** makes your library far easier to manage, back up, and share with helpers. Each of these is added the same way (as an AUTH channel in Settings), and your bot must be an **admin** in every one.

A clean layout many people use:

| Channel | What goes in it | Note |
| :--- | :--- | :--- |
| 🎬 **Movies** | Single movies | — |
| 📺 **TV Shows** | Regular series episodes | — |
| 🌀 **Anime** | Anime episodes & movies | ✅ tick the **Anime** box on this channel |
| 🇰🇷 **K-Drama** | Korean dramas | — |
| 🎞️ **Combined TV** | Season-pack / multi-episode files (e.g. `S01 E01-E13`) | — |
| 🎞️ **Combined Anime** | Anime batches (e.g. `E01-E24`) | ✅ tick **Anime** |
| 🧩 **Split Movies** | Big movies split into `.001/.002` parts | — |
| 🧩 **Split TV** | Big episodes split into parts | — |
| 📁 **Manual** | Personal / hand-added files | set as your **Manual** channel (not Auth) |
| 📢 **Announcements** | Auto "new content" posts | set as your **Announcement** channel |
| 🚑 **Skip** | Files that failed to index (for review/fixing) | set as your **Skip** channel |

> 💡 This is just an organizing habit — the app reads each **file's name** to sort it into the right catalog no matter which channel it came from. Separate channels simply keep *your* side tidy. Remember: a channel should have only **one role** (Auth / Manual / Announcement / Global Search / Skip); marking an Auth channel as **Anime** is just a checkbox.

---

# 📤 Adding Files by Forwarding (filename rules)

The easiest way to add content: **forward the file to your AUTH channel** (the channel you set in Settings, where your bot is an admin). The server reads the **file name or caption** to figure out the title, year, season/episode, and quality — then fetches the poster and details automatically.

> 👉 The better your filename/caption, the better the match. Below is exactly what's supported, with real examples.

## 🎥 Movies

A movie name should contain the **title**, **year**, and **quality**.

**✅ Good examples**
```
Ghosted 2023 720p WEBRip Hindi x265 HEVC.mkv
Oppenheimer.2023.1080p.BluRay.x264.mkv
3 Idiots (2009) 2160p 4K HEVC.mkv
```

| Part | Example | Needed? |
| :--- | :--- | :---: |
| Title | `Ghosted` | ✅ |
| Year | `2023` | ✅ |
| Quality | `720p` / `1080p` / `2160p` | ✅ |
| Extra (codec, audio, source) | `WEBRip`, `x265`, `Hindi` | optional |

## 📺 TV Shows

A TV file should contain the **title**, **season + episode** (`S01E04` style), and **quality**.

**✅ Good examples**
```
Harikatha Sambhavami Yuge Yuge S01E04 1080p WEB-DL.mkv
Loki.S02E03.720p.HEVC.mkv
Panchayat S03E05 Hindi 1080p.mkv
```

| Part | Example | Needed? |
| :--- | :--- | :---: |
| Title | `Loki` | ✅ |
| Season | `S02` | ✅ |
| Episode | `E03` | ✅ |
| Quality | `720p` | ✅ |

> 💡 Files that only have an **episode number and no season** (e.g. anime like `One Piece - 1142 (1080p).mkv`) can't be auto-forwarded — use the **[Manual Upload Session](#️-adding-files-manually-goa-trip-lectures-one-piece)** with a fallback season.

## 🧩 Split Files (`.001`, `.002` …)

Big files that were split into numbered volumes are supported and are **joined back into a single stream** automatically.

**✅ Supported format:** `filename.ext.NN`
```
Avatar.2009.2160p.BluRay.mkv.001
Avatar.2009.2160p.BluRay.mkv.002
Avatar.2009.2160p.BluRay.mkv.003
```
Forward **all parts** to the channel — they play as one file, in order.

**📦 Split ZIP archives (`.zip.001`, `.zip.002` …) are supported too.** Large titles packed as a multi-volume zip (e.g. `Movie 2160p REMUX.zip.001/.002/…`) are joined and streamed as their inner video — with full seeking — both when forwarded to an AUTH channel and via Global Search. The Scan Manager (Tools page) also indexes them.
> ⚠️ Only **stored (uncompressed)** zip volumes are seek-streamable — that's how large media zips are almost always packed. A *compressed* zip will index but won't seek properly. All volumes must share the same base name.

**❓ Why only the `.001 / .002` style?**
Those numbered volumes are **true byte-splits of one single video** (like what `split`, 7-Zip, or WinRAR create). They *must* be re-joined to play, so the server treats them as one stream.
Files named like `... Part 01.mkv`, `... CD01.mkv`, `... Disc02.mkv` are **skipped from joining** on purpose — those are usually **separate, standalone videos**, not pieces of one file, so merging them would break playback.

## 🎞️ Combined / Season-Pack Files

One file that contains **multiple episodes** (or a whole season) is detected too, and filed neatly under a **"Season N Combined"** entry.

**✅ Supported examples**
```
One Piece S01 E01-E13 1080p.mkv        →  Season 1, Episodes 1–13
Naruto.S02.E14-26.Combined.720p.mkv    →  Season 2, combined batch
Friends S03 1080p.mkv                  →  whole Season 3 (no episode number)
```
Recognized range separators: `-`, `–`, `~`, `+`, `&`, `,`, `to` (e.g. `E01-E04`, `E01 to E04`).

---

# 🖐️ Adding Files Manually (Goa trip, lectures, One Piece)

Use manual adding for **personal videos** (that TMDb doesn't know) or for **special cases** like anime with no season number. There are two tools:

- **Add Content** → on the **Media Management** page → to *create* a title + add its first file.
- **Manual Upload Session** → on the **Tools** page → to *bulk-add* many files to a title (just forward the files, they attach automatically).

> 🔎 **Search anywhere:** the search boxes in **Add Content**, **Rescan Metadata** and the **Manual Upload Session** all accept a **title** (with or without a year), an **IMDb** id/link, or a **TMDB** id/link. A name is matched on Cinemeta first and falls back to TMDb; an IMDb link forces Cinemeta and a TMDB link forces TMDb.

> ✨ **Not in your library yet?** The Manual Upload Session can now pick a title straight from **IMDb / TMDB** search results — no need to add it first. Start the session, forward the files, and the title is created automatically. Files added via a session (or a channel scan) also get their **IMDb/TMDb link stamped into the caption**, so forwarding the same file again later matches instantly.

> ⚙️ First make sure a **Manual Channel** is set in **Settings** and your bot is admin there. Personal files must be forwarded **only** to the Manual Channel.

### 🏖️ Case A — A Goa trip video (personal)

**Single clip → add as a Movie**
1. **Media Management → Add Content** → Type = **Movie**.
2. Skip the search box. Enter **Title** (e.g. `Goa Trip 2024`). Everything else is optional.
3. Paste the Telegram link → **Resolve** → pick **Quality** → **Add Content**. ✅

**Many clips (Day 1, Day 2…) → add as a TV Show**, then bulk-add the rest with a session (see Case B).

### 🧪 Case B — Biochemistry lectures (personal series, many files)

**Step 1 — Create the show once:**
1. **Add Content** → Type = **TV Show**, Title = `Biochemistry Lectures`, Season = `1`, Episode = `1`.
2. Paste lecture 1's link → **Resolve** → **Add Content**.

**Step 2 — Bulk-add the rest:**
1. **Tools → Manual Upload Session** → search `Biochemistry Lectures` → select it.
2. It's **personal + TV**, so set **Season = 1**, leave **Episode empty** (each file becomes the next episode: E2, E3, E4…). Quality is optional.
3. **Start session** → forward all the lecture videos to your **Manual Channel** → **End session**. ✅

> 💡 Want multiple *qualities* of the same lecture? Set **Episode = 5** so every file attaches to Episode 5 instead of creating new episodes.

### 🏴‍☠️ Case C — One Piece with no season (`One Piece - 1142 (1080p).mkv`)

One Piece **is** a real TMDb show, but the file has an episode number and **no season**.
1. Make sure One Piece exists in your library (add it once via **Add Content**, using the search box to auto-fill its details).
2. **Tools → Manual Upload Session** → search `One Piece` → select it.
3. Because it's a real title, set the **Fallback season = 1**. *(The episode `1142` is read from the filename; the fallback fills the missing season → stored as S01E1142.)*
4. **Start session** → forward all the `One Piece - #### (1080p).mkv` files (to your **auth or manual** channel) → **End session**. ✅

### Quick reference

| Content | How to add | Season/Episode | Channel |
| :--- | :--- | :--- | :--- |
| Goa trip (single) | Add Content → Movie | not needed | Manual only |
| Lectures / trip (many) | Session (personal TV) | Season required, Episode optional | Manual only |
| One Piece (no season) | Session (real TV) | **Fallback season** only | Auth or Manual |
| Normal `S01E05` files | just forward | auto-detected | Auth |

---

# 💬 Subtitles (filename rules & manual add)

You can attach subtitle files (`.srt`, `.vtt`, `.ass`, `.ssa`, `.sub`) to any movie or episode. They then show up as selectable subtitle tracks in Stremio / Nuvio. A title can have **multiple subtitles** (different languages, or several tracks) — they all appear in the player's subtitle picker.

There are **two ways** to add them: **auto-match by filename** (forward to a scanned channel) or **add by hand** from the web panel (most reliable).

## 🔤 Supported subtitle filenames

For **auto-matching**, the subtitle filename needs two things: something that identifies the **title/episode**, and a **language** at the end.

**✅ Movies** — title + year (or an IMDb id), then the language:
```
Wanted 2008 english.srt
Wanted 2008 ar.srt
tt3326054 arabic.srt
tt3326054 eng.srt
```

**✅ TV episodes** — title (or IMDb id) + `S01E01`, then the language:
```
Sniffer S01E01 hindi.srt
The.Sniffer.S01E01.arabic.srt
tt3326054 S01E01 eng.srt
tt3326054 S01E01 ar.srt
```

| Part | Example | Needed? |
| :--- | :--- | :---: |
| Title **or** IMDb id | `Sniffer` / `tt3326054` | ✅ |
| Season + Episode (TV only) | `S01E01` | ✅ (TV) |
| Year (movies, helps matching) | `2008` | optional |
| Language | `english` / `eng` / `en` | ✅ (for the track label) |

> 💡 The language is read from the **end** of the filename. If it's missing or unrecognized, the subtitle is still stored but labelled **Unknown**.

## 🌍 Language name & code support

The language is detected from these forms (Arabic shown as an example):

| Form | Examples | Supported? |
| :--- | :--- | :---: |
| Full name | `arabic`, `english`, `hindi` | ✅ |
| 3-letter code (ISO 639-2) | `ara`, `eng`, `hin` | ✅ |
| 2-letter code (ISO 639-1) | `ar`, `en`, `hi` | ✅ *(only as the last part of the name)* |
| Anything else | `xx`, junk, or nothing | ❌ → stored as **Unknown** |

Extra tags like `forced`, `sdh`, `cc`, `dubbed` at the end are ignored, so `Movie 2008 english forced.srt` still detects **English**. The 2-letter form is only matched when it's the final part of the name, so release tags like `WEB-DL` or `HD` are never mistaken for a language.

## 🖐️ Adding a subtitle manually

The most reliable way — no filename guessing, and you can attach several at once. This is ideal for messy release names that don't auto-match.

**One-time setup (recommended):**
1. Make a dedicated **Subtitles** channel and add your **bot as admin** there.
2. In **Settings → Manual Add Channels**, add that channel's `-100…` ID. (A Manual channel isn't auto-indexed, so subtitles there won't be mismatched — and deleting a subtitle message later auto-removes it from the library.)

**Add the subtitle:**
1. Forward/post the subtitle file to that channel, then **copy its message link** (`t.me/c/…`).
2. Open the title in **Media Management → Edit**.
3. Scroll to the **Subtitles** panel → click **➕ Add Subtitle**.
4. Paste the message link. Use **➕ Add another** to add multiple subtitles in one go.
5. The **language is auto-detected** from the filename — change it from the dropdown if needed (or set it for `Unknown` files).
6. For a **series**, enter the **Season** and **Episode** the subtitle belongs to.
7. Click **Add Subtitle**. It appears in the list, and you can **Delete** any entry anytime.

> ⚠️ The file must stay in a channel your bot can read — it's re-fetched from Telegram on demand (never stored on the server), just like your videos. Don't delete the message unless you also want the subtitle gone.

---

# 📚 Catalogs Explained

A **catalog** is a shelf of titles that appears in Stremio. There are two kinds: **Auto** (the app builds them) and **Custom** (you build them). Manage both on the **Catalogs** page (`/catalogs`).

## 🤖 Auto Catalogs

The server can automatically sort your whole library into ready-made shelves — **you just tick which ones you want**. It decides where each title belongs using its TMDb details (original language + streaming platform).

Available auto catalogs:

| Group | Catalogs |
| :--- | :--- |
| **Language** | Bollywood, Hollywood, Anime, K-Drama, Bengali, South Indian, Tamil, Telugu, Malayalam, Kannada, Japanese, Korean |
| **OTT Platform** | Netflix, Prime Video, Hotstar, Apple TV, Hulu, HBO, JioCinema, ZEE5, SonyLIV, MX Player, Crunchyroll |
| **Smart** | Top Rated, Recently Added |

- Enable/disable them on the **Catalogs** page.
- They **update automatically** as you add new content; you can also press **Sync** to rebuild them.

## 🎯 Custom Catalogs

Your own hand-picked shelves — e.g. `My Exclusives`, `Hindi Dubbed`, `Kids`.

**Create one:**
1. Go to **Catalogs** → **Create Catalog**.
2. Give it a **name** and choose **who can see it** (visibility — see below).

**Put titles in it (any of these):**
- On the **Catalogs** page → open the catalog → **search** a title → add it.
- On a title's **Edit** page (Media Management → Edit) → *Custom Catalog* → choose the catalog → **Add to Catalog**.
- While using **Add Content** (Manual Add), tick the catalog in the *Add to Custom Catalog* list.

## 🔒 Private, Exclusive & Searchable

When you create or edit a custom catalog you get three controls:

**1) Who can see it (Visibility)**

| Option | Meaning |
| :--- | :--- |
| **Everyone (Public)** | Shows in Stremio for all users. |
| **Specific users** | Only the users/tokens you pick can see it. |
| **Owner only (Private / Hidden)** | Hidden from the public catalog — only you manage it. This is how you make a catalog **private**. |

**2) Exclusive** 🔐
Turning **Exclusive** on **locks** its titles to *this catalog only* — they're removed from every other catalog (auto and custom) and won't reappear elsewhere. Perfect for premium/members-only content you don't want leaking into public shelves.
> Exclusive is only available when visibility is **Specific users** or **Owner only** (it wouldn't make sense on a public shelf).

**3) Searchable** 🔎
For an **exclusive** catalog you can decide whether its titles show up in **Stremio search**:
- **Off** → truly hidden: the title can only be reached through this catalog.
- **On** → discoverable: allowed users can also find it via search.

> **How to make a catalog private + exclusive:** create/edit it → set visibility to **Owner only** (or **Specific users**) → toggle **Exclusive** on → optionally turn **Searchable** on. Save.

---

# 📡 Special Channels

All of these are configured on the **Settings** page. Your bot must be an **admin** in every channel you use. ⚠️ A channel should have **only one role** — don't use the same channel as Auth, Manual, Global Search, Announcement *and* Skip at once. (Marking an Auth channel as **Anime** is just a checkbox on that same channel, so that's perfectly fine.)

## 🌀 Anime Channel

Anime often needs special handling (correct titles, posters and episode numbers). The server can treat one of your channels as an **anime channel** and use **anime-aware matching** for files posted there.

**How to use:**
1. Add the channel to **AUTH_CHANNELS** in Settings (so its files get indexed).
2. Right next to that channel there's an **Anime** checkbox — just **tick it**. ✅ That's the whole setup.
3. Forward your anime files there as usual — they'll now be matched using anime metadata.

> ℹ️ The **Anime** tick simply flags an existing auth channel as anime — you don't add it to any separate field.

## 🔍 Global Search

Normally Stremio only searches titles already in your library. **Global Search** lets it also search **live inside extra Telegram channels** that you haven't indexed — great for pulling in results on demand.

**Requirements:** a connected **Telegram user session**. The easy way is to log in right from the web panel — no `config.env` edit or restart needed.

**How to use:**
1. Go to **Settings → Telegram User Session** and **log in** with your phone number (enter the code Telegram sends, plus your 2FA password if you have one). The session is encrypted and stored automatically.
2. In **Settings**, enable the **Global Search** toggle.
3. Add the **channel IDs** you want it to search.
4. Now when a user searches in Stremio and the title isn't in your local catalog, matching results from those channels appear — tagged **🌐 GLOBAL**. Split and `.zip` split files in those channels stream as one file too.

## 📢 Announcement Channel

Automatically post a message whenever **new content is added**, so your members/subscribers always know what's fresh.

**How to use:**
1. In **Settings**, turn on **Announce New Content**.
2. Set the **Announcement Channel** (ID or `@username`) and add your bot as admin there.
3. From then on, every newly indexed movie/episode gets announced to that channel — each post includes one-tap **▶️ Stremio** and **📱 Nuvio** buttons that deep-link straight to that exact title (plus a **Get Addon** button). *(Deep-link buttons require your **Base URL** to be set.)*

## 🚑 Skip Channel

Sometimes a forwarded file can't be indexed — the caption has **no title** or **no quality**, or the title just isn't found on Cinemeta/TMDb. Instead of the file silently vanishing, the server can set it aside in a **Skip Channel** so you can fix it.

**How to use:**
1. In **Settings → Skip Channel**, set **one** channel (ID or `@username`) and make your bot an **admin** there. Files sent to this channel are **never** indexed.
2. When a file forwarded to an auth channel fails to index, the bot **copies it here** and replies with a short note explaining **what's missing or wrong** (e.g. add a quality like `1080p`, add a clearer title, or add an IMDb/TMDB link/id).
3. Fix the caption and forward it to your main channel again, or add it manually — your choice.

> 🗑️ **Optional:** the **Delete original on metadata fail** toggle (it appears once a Skip Channel is set) removes the file from the main channel after it's copied into the Skip Channel.

---

# 🏷️ Fixing Wrong Metadata

If a title gets matched incorrectly (wrong poster/name) or has no details, fix it in seconds:

**Method 1 — Paste the correct link in the caption**
1. Copy the correct **IMDb** or **TMDb** link of the title.
2. **Edit the file's caption** in your AUTH channel and paste the link anywhere in it.
3. The server re-matches it automatically using that link.

**Method 2 — Fix it from the web panel**
1. Open the title in **Media Management** → **Edit**.
2. Click **Scan / Rescan Metadata**, search the correct title — by **name**, or by pasting an **IMDb**/**TMDB** id or link — pick the right result, and apply.

✅ The catalog and posters refresh instantly.

---

# 🛠️ Managing Your Server (logs, restart, update)

Everything here is on the **Settings** page (`/admin/settings`) — no terminal needed.

### 📜 Get the logs
- **Settings → Logs** → click **Refresh** to view the latest log lines in the browser.
- Click **Download** to save the full `log.txt` (handy when reporting an issue).

### 🔄 Restart the server
- **Settings → Restart App** → click the **Restart** button.
- The panel goes offline for a few seconds and **reconnects automatically** when it's back.

### 🆙 Update to the latest code
- The **same Restart button also updates**: it pulls the newest code from the **Upstream Repo / Branch** you set in Settings, then restarts.
- So to update: make sure *Upstream Repo* = `https://github.com/weebzone/Telegram-Stremio` (and branch, e.g. `master`) in Settings → click **Restart**. Done. 🎉

### ⚙️ Everything else
All other options — TMDB key, Base URL, channels, subscriptions, proxy, extra databases, multi-token bots, replace mode, hide catalog, etc. — live on the **Settings** page and apply **instantly, without a restart**. That includes the **Telegram user session** for Global Search (**Settings → Telegram User Session**).

---

# 💳 Subscriptions & Access

This is how you control **who can watch** your library. Two simple ideas power everything:

- 🔑 **Token** = a *key*. It's the secret inside every install link (`.../stremio/{token}/manifest.json`). One token = one person's Stremio install. Anyone holding a working key can watch.
- 🗓️ **Subscription** = an optional *rent timer* on a key (a plan with an expiry date, usually paid through your bot).

You can run your server in one of **two modes** — pick the one that fits you.

| | 🆓 **Subscription OFF** (private / free) | 💰 **Subscription ON** (paid) |
| :--- | :--- | :--- |
| Who makes keys? | **You** hand them out from the web panel | Your **bot** issues them automatically when a user pays |
| Do keys expire? | Only if *you* set an expiry (optional) | Yes — a key works while the plan is active |
| Best for | Family, friends, a private group | Selling access to members |

Everything lives on **two web pages** (in the top menu):

- 🔑 **Tokens** (`Admin → Tokens`) — the one place to create keys, set data limits, set expiry, link users, and manage access.
- 🗓️ **Plans** (`Admin → Plans`) — your subscription plans and the list of paying members.

> 💡 The **owner** (you) always has full access — your key never expires and you're never blocked.

---

## 🆓 Mode 1 — Subscription OFF (you hand out keys)

Use this for a private/free server. Turn the **Subscription** toggle **off** in Settings. Now you create and give out keys yourself.

**Create a key:**
1. Go to **Admin → Tokens** → click **New Token**.
2. Give it a **name** (e.g. `Living Room TV`, or a friend's name).
3. *(Optional)* set a **Daily** or **Monthly** data limit in GB — leave `0` for unlimited.
4. Leave **"Never expires"** ticked for a permanent key (untick only if you plan to set an expiry).
5. Click **Create** → a new install link is ready to copy and share.

**Manage a key** (buttons on each row):

| Button | What it does |
| :--- | :--- |
| 📋 **Copy Install Link** | Copies that key's Stremio link to share |
| 📊 **Limits** | Set/change daily & monthly GB caps (`0` = unlimited) |
| ⏳ **Set Expiry** | Give the key an expiry date. Type days (e.g. `30`), or **leave blank / `0`** for *never expires*. You can also **link a Telegram User ID** here in the same step |
| ➕ **Extend** / ➖ **Reduce** | Add or remove days from the key's expiry |
| 🔗 **Link User** | Attach a Telegram user ID to the key (pulls their real name, and keeps it **one key per user**) |
| 🗑️ **Delete** | Remove the key — that person loses access immediately |

> ✅ **Expiry is real here too:** if you give a key a date, it stops working after that date. A key with **no** date simply works forever.

---

## 💰 Mode 2 — Subscription ON (users pay via your bot)

Use this to sell access. Turn the **Subscription** toggle **on** in Settings and fill in the **Subscription Group ID**, **Payment Instructions** (your UPI / bank / PayPal text), an optional **Payment QR image**, and the **Approver IDs** (who can approve payments).

**Step 1 — Make your plans:** go to **Admin → Plans** → **Add Plan** (set the days + price, e.g. `30 days – ₹99`). Add as many as you like.

**Step 2 — Let users buy (all inside your bot):**
```
User presses /start  →  picks a plan  →  sends a payment screenshot
      →  an Approver gets it in the bot  →  taps ✅ Approve (or ❌ Reject)
      →  On Approve: their plan is saved, a key is created automatically,
         and they instantly get their install link + a private group invite
```

**Step 3 — Manage members** from **Tokens** or **Plans**:

| Button | What it does |
| :--- | :--- |
| 📅 **Assign** | Give someone a plan / set their days by hand (pulls their real Telegram name) |
| ➕ **Extend** / ➖ **Reduce** | Add or remove days |
| 🚫 **Revoke** | Cancel their subscription — access stops right away |
| 🗑️ **Remove** | Delete their record from the list entirely (also revokes their key) |
| 🔄 **Sync Names** | (Plans page) fix any `User 12345` rows by fetching their real Telegram names |

> 🛡️ You and your **approvers** are never kicked from the private group, and never lose access.

---

## 🔎 How the server decides "can this person watch?"

In plain English, a key is checked in this order:

1. 👑 **Owner / approver key?** → always allowed.
2. ♾️ **"Never expires" key?** → always allowed.
3. ⏳ **Key has its own expiry date?** → allowed until that date (works in *both* modes).
4. 💰 **Subscription mode ON, and none of the above?** → allowed only while their plan is active *and* they're still in the group.
5. 📊 **Data limit hit?** → streams pause until the daily/monthly limit resets.

If a key isn't allowed, the person sees a friendly notice in Stremio (e.g. *"Plan Expired — renew from the bot"* or *"Join Required"*) instead of the videos.

---

## 🔗 The personal install link

Every key has its own link:
```
https://your-domain.com/stremio/{token}/manifest.json
```
- In paid mode the addon's **description** shows the expiry date.
- There's also a **Configure page** (`/stremio/{token}/configure`) users can open to re-install after you extend their plan.

> 📌 **One person = one key.** Linking a Telegram ID that already belongs to another key is blocked, so a user can never end up with two keys. When that user presses `/start`, the bot reuses their existing key instead of making a new one.

---

# 🔧 First-Time Setup (config.env)

You only fill in a few values **once** in `config.env`. Everything else is configured later from the **web Settings page**.

```bash
cp sample_config.env config.env
nano config.env
```

| Variable | Required | What it is |
| :--- | :---: | :--- |
| `API_ID` | ✅ | Telegram API ID (from my.telegram.org) |
| `API_HASH` | ✅ | Telegram API Hash (from my.telegram.org) |
| `BOT_TOKEN` | ✅ | Your bot token (from @BotFather) |
| `OWNER_ID` | ✅ | Your numeric Telegram user ID (from @userinfobot) |
| `DATABASE` | ✅ | **Two** MongoDB URIs, separated by a comma |
| `PORT` | ✅ | Web server port (keep `8000`) |

**Example:**
```env
API_ID="1234567"
API_HASH="abc123def456ghi789jkl012mno345pq"
BOT_TOKEN="1234567890:AAEabcdEFGhijkLMnOPqrsTUVwxyz12345"
OWNER_ID="987654321"
DATABASE="mongodb+srv://user:pass@cluster0.xxxx.mongodb.net/tracking,mongodb+srv://user:pass@cluster0.xxxx.mongodb.net/storage1"
PORT="8000"
```

### Where to get each value
- **API_ID / API_HASH** — [my.telegram.org](https://my.telegram.org) → *API development tools* → create an app.
- **BOT_TOKEN** — [@BotFather](https://t.me/BotFather) → `/newbot`. Then add this bot as **admin** in every media channel.
- **OWNER_ID** — [@userinfobot](https://t.me/userinfobot) replies with your numeric ID.
- **DATABASE** — two free MongoDB databases from [MongoDB Atlas](https://www.mongodb.com/atlas). Create a cluster, add a DB user, allow network access `0.0.0.0/0`, copy the connection string, and append a name to each (`/tracking` and `/storage1`). You can reuse one cluster with two different DB names.
- **PORT** — leave `8000` unless it's busy.

### Then finish in the web panel
Open your server → log in with default **`admin` / `admin`** → go to **Settings**. **Change the admin password first**, then fill in the rest below. Everything on this page is saved to the database and applied **instantly — no restart** — including connecting your **Telegram user session** for Global Search right from **Settings → Telegram User Session** (phone number → verification code → 2FA).

---

# 🎛️ Web Settings Page (every option explained)

Open **Settings** (`/admin/settings`) after logging in. Here's what each card does and where to get the values.

### ⚙️ General
| Option | What it does |
| :--- | :--- |
| **Replace Mode** | When a new file has the same quality (`720p`, `1080p`…) as an existing one, it replaces the old entry so you never get duplicates. Recommended **ON**. |
| **Hide Catalog** | Hides the public Stremio catalog (direct stream links still work). |

### 🛡️ Admin Authentication
| Field | What to enter |
| :--- | :--- |
| **Admin Username / Password** | Your web panel login. Leave the password blank to keep the current one. **Change the defaults right away.** |
| **AUTH_CHANNELS** | The channel(s) the bot indexes and streams from. Add each by `@username` or `-100…` ID, and make sure your bot is an **admin** in each. Tick the **Anime** box on a channel to treat it as an anime channel. |

#### 🔑 Forgot the admin password?
The password is stored **hashed**, so it can't be recovered — only reset. Use the free recovery tool:

**👉 [telegram-stremio-reset.vercel.app](https://telegram-stremio-reset.vercel.app/)**

1. Paste your **tracking database URI** — this is the **first** MongoDB URI in your `DATABASE` env var (the one ending in `/tracking`). *Not* the storage URI.
2. Click **Reset password**. On success it shows your username and confirms the password is reset to `admin`.
3. **Restart the app** (full process restart, e.g. `docker restart <container>` — a page reload is not enough; login uses settings cached in memory until restart).
4. Log in with your username and password **`admin`**, then set a new password in **Settings**.

The tool is **stateless** — it uses your URI once for that request and discards it. Nothing is stored or logged. If the default DB name isn't `dbFyvio`, set it under **advanced**.

### 🎬 Media & Content
| Field | What to enter / where to get it |
| :--- | :--- |
| **TMDB API Key** | A free TMDB **v3** key from [themoviedb.org](https://www.themoviedb.org) → *Settings → API*. Powers automatic poster & metadata matching. |
| **Base URL** | Your public address, e.g. `https://your-domain.com`. **Important:** Stremio uses this to reach your streams, so it must be correct. |
| **Upstream Repo / Branch** | Used by the **Restart/Update** button to auto-update. Set repo to `https://github.com/weebzone/Telegram-Stremio` and branch to `master`. |

### 💳 Subscription (optional)
Turn this on to monetise access. Set the **Subscription Group ID**, **Payment Instructions** (your UPI / bank / PayPal text), an optional **Payment QR image URL**, and the **Approver IDs** (who can approve payments). Renewal and "join the channel" prompts in Stremio point users back to **your bot automatically** — no URL to configure. Full flow in [Subscriptions & Access](#-subscriptions--access).

### 🔐 Telegram User Session (optional)
Log in with your **phone number** (verification code + 2FA password if set) to generate a user session **in-app** — no manual session string, no `config.env` edit, no restart. It's encrypted and stored, powers **Global Search**, and shows your Telegram name, username, phone, ID and connection status, with **Disconnect / Reconnect / Remove** controls. Only one active session is kept.

### 🌐 Global Search (optional)
Connect a **Telegram User Session** (card above), then enable the toggle and add the **channel IDs** to search live. Results not in your local catalog are tagged **🌐 GLOBAL** in Stremio. See [Global Search](#-global-search).

### 🎬 Addon Configuration (per install/token)
Each install link has a **Configure page** (`/stremio/{token}/configure`) where the user can set their **stream quality sort order**, **filter which qualities** appear, and **hide or reorder catalogs** for their own token — all without affecting anyone else.

### 📢 Announcements (optional)
Turn on **Announce New Content** and set an **Announcement Channel** to auto-post whenever new media is indexed. See [Announcement Channel](#-announcement-channel).

### 📁 Manual Channel
Set the channel used for **hand-added / personal files** (these are *not* auto-indexed). Used by the [Manual Upload Session](#️-adding-files-manually-goa-trip-lectures-one-piece).

### 🚑 Skip Channel
Set **one** channel where files that fail to index are copied, each with a note describing what to fix. Files here are never indexed. Optionally enable **Delete original on metadata fail** (shown once a Skip Channel is set) to remove the failed file from the main channel after it's copied. See [Skip Channel](#-skip-channel).

### 🌐 Proxy (optional)
Set an **HTTP Proxy URL** for outbound metadata/API requests, and optionally **show both** proxied and direct stream links.

### 🗄️ Extra Storage Databases
Your first two databases (from `config.env`) are **locked** as *Tracking* and *Storage 1*. Add more MongoDB URIs here to expand capacity — 🟢 means connected. Remove entries only from the **end** of the list, since existing media reference databases by position.

### 📨 Multi-Token Clients
Add extra **bot tokens** for faster parallel streaming under heavy load. Create more bots with [@BotFather](https://t.me/BotFather), add them as **admins** in all your AUTH channels, then paste their tokens here. Applies immediately.

### 🤖 Helper Bots
Bots that copy files into users' own channels when they stream with **their own bots**. Add them as
**admins** in all your AUTH channels, then paste their tokens here. Users can add their own bots only
while at least one helper bot is set. See [Users' own bots](#-users-own-bots--per-user-cloudflare).

> ✅ Click **Save Settings** when done — you're live!

---

# 🚀 Deployment

> 📘 Prefer a guided walkthrough with screenshots? Follow the **[step-by-step setup guide](https://weebzone.github.io/Telegram-Stremio/setup.html)**.

This guide helps you deploy on **Heroku**, a **VPS with Docker**, or a free host: **Koyeb**, **Render** or **orkestr**.

## ✅ Prerequisites

Before you begin, make sure you have:

1. ✅ A **VPS** with a public IP (Ubuntu on DigitalOcean, AWS, Vultr, etc.) — for the VPS route
2. ✅ A **domain name** — recommended so Stremio can reach you over HTTPS

## 🐙 Heroku Guide

Follow the ready-made Google Colab tool to deploy on Heroku:

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/weebzone/Colab-Tools/blob/main/telegram%20stremio.ipynb)

## 🐳 VPS Guide (recommended)

Deploy on a VPS using **Docker Compose (recommended)** or **plain Docker**.

### 1️⃣ Step 1: Clone & Configure

```bash
git clone https://github.com/weebzone/Telegram-Stremio
cd Telegram-Stremio
cp sample_config.env config.env
nano config.env
```
Fill in all required variables, then save with `Ctrl + O`, `Enter`, `Ctrl + X`.

### 2️⃣ Step 2: Choose a Deployment Method

#### 🟢 Option 1 — Docker Compose (recommended)

Easier and more maintainable, with config mounting and restart policies.

```bash
docker compose up -d
```
Your server runs at ➡️ `http://<your-vps-ip>:8000`

**Updating `config.env` later:**
1. Edit it: `nano config.env`
2. Save: `Ctrl + O`, `Enter`, `Ctrl + X`
3. Apply: `docker compose restart`

⚡ The config file is mounted, so you **don't need to rebuild** — changes apply on restart.

#### 🔵 Option 2 — Plain Docker (manual)

```bash
docker build -t telegram-stremio .
docker run -d -p 8000:8000 telegram-stremio
```
Your server runs at ➡️ `http://<your-vps-ip>:8000`

### 3️⃣ Step 3: Add a Domain (recommended)

**A. DNS record** — at your domain registrar, add an **A record** to your VPS IP:

| Type | Name | Value |
| ---- | ---- | ----- |
| A | @ | `195.xxx.xxx.xxx` |

**B. Install Caddy** (automatic HTTPS + reverse proxy):

```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
chmod o+r /usr/share/keyrings/caddy-stable-archive-keyring.gpg
chmod o+r /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install caddy
```

**C. Configure Caddy:**

1. Edit the Caddyfile: `sudo nano /etc/caddy/Caddyfile`
2. Replace its contents with (change the domain, and the port if you changed it):
   ```caddy
   your-domain.com {
       reverse_proxy localhost:8000
   }
   ```
3. Reload: `sudo systemctl reload caddy`

✅ Your server is now live at ➡️ `https://your-domain.com`

## 🆓 Free hosting (Koyeb, Render, orkestr)

No VPS needed. All three build this repo's `Dockerfile` for you. You fill in the same values as
`config.env`:

| Variable | Value |
|---|---|
| `API_ID`, `API_HASH` | from [my.telegram.org](https://my.telegram.org) |
| `BOT_TOKEN` | from [@BotFather](https://t.me/BotFather) |
| `OWNER_ID` | your Telegram user ID |
| `DATABASE` | 2 MongoDB URIs, comma-separated (tracking, storage) |

> ⚡ **Free servers are slow at streaming and go to sleep when idle.** For fast, smooth playback,
> [get Cloudflare streaming](https://proxy.weebzonex.workers.dev): video then streams from Cloudflare while this app
> only serves your catalogs. See [Cloudflare streaming](#️-cloudflare-streaming-optional).

### Koyeb

[![Deploy to Koyeb](https://www.koyeb.com/static/images/deploy/button.svg)](https://app.koyeb.com/deploy?type=git&repository=github.com/weebzone/Telegram-Stremio&branch=master&name=telegram-stremio&builder=dockerfile&instance_type=free&ports=8000%3Bhttp%3B/&env%5BPORT%5D=8000&env%5BAPI_ID%5D=&env%5BAPI_HASH%5D=&env%5BBOT_TOKEN%5D=&env%5BOWNER_ID%5D=&env%5BDATABASE%5D=)

1. Tap the button and sign in to Koyeb.
2. Fill in the empty environment variables above (leave `PORT` as `8000`).
3. Tap **Deploy**. When it's running, copy the service's public URL (`https://….koyeb.app`).
4. Open `https://….koyeb.app/login` and set **Settings → Base URL** to that URL.

### Render

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/weebzone/Telegram-Stremio)

1. Tap the button and sign in to Render.
2. Fill in the environment variables it asks for, then tap **Apply**.
3. When the service is live, copy its URL (`https://….onrender.com`).
4. Open `https://….onrender.com/login` and set **Settings → Base URL** to that URL.

> ℹ️ Render's free plan sleeps after 15 minutes without visitors, and the first request after that
> takes about a minute to wake it.

### orkestr

orkestr (EU-hosted, free Starter plan) has no one-click button yet, so connect the repo yourself:

1. **Fork** this repo on GitHub.
2. Sign up at [console.orkestr.eu](https://console.orkestr.eu/register) and create a project from
   your fork (branch `master`). orkestr uses the included `Dockerfile`.
3. In the project's **environment variables**, add the variables above, plus `PORT` = `8000`.
4. Deploy, copy the project's public URL, open `<url>/login` and set **Settings → Base URL** to it.

> ℹ️ orkestr's free plan also sleeps when idle and includes 100 GB of bandwidth a month.

## ☁️ Cloudflare streaming (optional)

Streaming video is what makes a server expensive. With a Cloudflare streaming Worker, the video
bytes go through Cloudflare instead, while this app keeps catalogs, tokens and limits. A small
free host (Koyeb, Render, orkestr) is then enough for the app, and playback is fast.

**[Get Cloudflare streaming](https://proxy.weebzonex.workers.dev)**. After paying you receive a Worker URL and a
secret on Telegram. Then open **Settings → Cloudflare Streaming**:

* **Worker URL**: the Worker's address, for example `https://telestream-you.workers.dev`
* **Shared Secret**: the secret that came with it
* **Stremio Links**: **Both** while you test (Stremio lists an extra "(Cloudflare)" stream),
  then **Cloudflare only**

Save. Your bots must be in your channels, as they already are. The Worker loads your bot tokens
from the app, so you don't enter them twice. Usage per token is reported back every 30 seconds,
so daily and monthly limits keep working.

## 🤖 Users' own bots & per-user Cloudflare

A user can stream through **their own bots** instead of yours. Telegram's limits then fall on their
bots, not on your pool. You can also give that user **their own Cloudflare Worker**.

**1. Owner: turn it on.** Create 1–3 helper bots with [@BotFather](https://t.me/BotFather), add them as
**admins** in all your AUTH channels, and paste their tokens in **Settings → Helper Bots**. Save.

**2. User: add their bots.** The user opens their install link's **Configure page**
(`/stremio/{token}/configure`). The **Your own bots** card appears only while helper bots are set.

1. Create a **private channel** in Telegram.
2. Add their own bots (up to 10) to it as **admins**.
3. Add every helper bot shown on the card as an **admin** with **Post messages** and
   **Delete messages** rights.
4. Paste the **channel ID** (`-100…`) and their **bot tokens**, then tap **Save & verify**.

Verify checks each bot token, every admin right, and posts a test message that each bot must read.
The bots are saved only when every check passes. Each failed check shows why. Bots can be added or
removed later the same way, and **Turn off own bots** stops using them.

When the user plays something, a helper bot copies the file into their channel, and their bots
stream it. The copy is deleted a day after it was last watched. If their bots fail, the stream falls
back to your bots.

**3. Owner: see who uses it.** In **Access**, users with their own bots show an **own bots** badge and
the bot usernames.

**4. Owner (optional): per-user Cloudflare Worker.** Deploy one more copy of the streaming Worker for
that user, with its `ORIGIN_URL` set to **your** app. In **Access**, tap the user's **☁ Cloudflare**
button (shown only for users with their own bots) and enter the Worker URL and its secret. That
Worker streams only with that user's bots. Leave both fields empty to turn it off.

**5. User: pick the route.** Once a Worker is set, the Configure page shows **Cloudflare proxy
enabled** with **My bots / Cloudflare / Both**. The user picks one, saves and re-installs the addon.

---

# 📺 Watch in Nuvio / Stremio

Your server is a standard **Stremio-style addon**, so it works in any compatible player. For the smoothest experience across devices we recommend **[Nuvio](https://play.google.com/store/apps/details?id=com.nuvio.app)** — a free, open-source media hub for Android, Android TV, Fire TV, iOS, Windows and TV that supports addon manifest URLs. *(Content was rephrased for compliance with licensing restrictions.)*

1. Get your **manifest URL** — open your bot and send `/start`.
2. Install a player:

   | Platform | Source |
   | :--- | :--- |
   | Android / Android TV / Fire TV | [Google Play](https://play.google.com/store/apps/details?id=com.nuvio.app) |
   | All platforms / latest builds | [GitHub — tapframe/NuvioStreaming](https://github.com/tapframe/NuvioStreaming) |

3. Open the app → **Addons** → paste your **manifest URL** → install.
4. Done! 🎉 Your Telegram library appears in the catalog and streams directly.

> 💡 Prefer **Stremio**? It works too — just install the same manifest URL.

---

## ❤️ Support the project

If Telegram-Stremio is useful to you, you can support its development here:
**[donate.weebzonex.workers.dev](https://donate.weebzonex.workers.dev)**

---

## 🏅 Contributors

Everyone who has contributed code, updated automatically:

<a href="https://github.com/weebzone/Telegram-Stremio/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=weebzone/Telegram-Stremio" alt="Contributors" />
</a>


<div align="center">

<a href="https://github.com/weebzone"><img src="https://avatars.githubusercontent.com/u/113664541?s=192" width="96" alt="Karan" /></a>

**[Karan](https://github.com/weebzone)**<br />
<sub>Author &amp; maintainer</sub>

<br />

<table>
  <tr>
    <td align="center" width="170">
      <a href="https://github.com/Stremio"><img src="https://avatars.githubusercontent.com/u/13152917?s=128" width="64" alt="Stremio" /><br /><b>Stremio</b></a><br />
      <sub>Addon SDK</sub>
    </td>
    <td align="center" width="170">
      <a href="https://github.com/openai"><img src="https://avatars.githubusercontent.com/u/14957082?s=128" width="64" alt="ChatGPT" /><br /><b>ChatGPT</b></a><br />
      <sub>Refactoring</sub>
    </td>
  </tr>
</table>

<sub>Want to help? Open an issue or a pull request.</sub>

</div>
