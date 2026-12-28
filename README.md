# Daily News Bot

A \$0/month, scalable daily news digest bot hosted on **GitHub Actions**, summarized with the **Google Gemini API (free tier)**, delivered to **Discord** as rich embeds, and published automatically to an editorial **GitHub Pages Web Reader**.

## Features

- **Editorial Web Reader (`site/`)**: Automatically published to GitHub Pages every morning with **Paper / Sepia / Night** reading themes, font-size controls, corner tabs, search, read-progress tracking, saved reading list, and 90-day edition archive. Every Discord message links directly to the web edition.
- **Corner-Based Architecture**: Configured declaratively in [`config/corners.yaml`](config/corners.yaml) with per-corner language overrides.
  - **Enabled out of the box**:
    - 🌐 **全球重點新聞 (Global Big News)** (`global`, 繁體中文) — BBC World, NPR World, The Guardian World, Google News World
    - 🤖 **Tech, AI & Software Engineering** (`tech_ai`, English) — Hacker News, TechCrunch AI, Ars Technica, The Verge, GitHub Blog, Simon Willison, Lobsters
    - 🎵 **日本音樂精選 (Japan Music)** (`music`, 繁體中文) — Spincoaster, BARKS, 音楽ナタリー, Billboard Japan / Rockin'On, Vocaloid & Utaite, plus HK/Asia Japan live show announcements
  - **Pre-configured & ready to flip on** (`enabled: false` -> `true`):
    - 📈 **Stocks & Markets** (`stocks`)
    - 🏛️ **Politics & Policy** (`politics`)
    - 🎤 **Live Shows & Concerts** (`live_shows`)
    - 🍽️ **Restaurants & Dining** (`restaurants`)
- **Free Gemini Summarization**: Uses the official `google-genai` SDK with structured JSON output, URL grounding, and automatic fallback across free-tier models (`gemini-helium` → `gemini-3.8-flash` → `gemini-3.5-flash-lite`).
- **Rich Discord Delivery**: Color-coded embeds per corner, TL;DR + bullet takeaways + *"Why it matters"* + clickable links, automatic batching within Discord's embed/character limits, and optional per-corner channel routing.
- **Cross-Day Deduplication**: Caches delivered story URLs for 7 days via GitHub Actions cache so the same story isn't repeated tomorrow.
- **Extensible by Design**: Pluggable source adapters (`rss`, `hackernews`, `google_news`, `reddit`), summarizer interface, and notifier interface (easy to add Telegram, Slack, or Email later).

---

## Quick Setup (5 Minutes, \$0 Cost)

### 1. Get a Free Gemini API Key
1. Go to [Google AI Studio API Keys](https://aistudio.google.com/apikey).
2. Click **Create API key** (no credit card required for the free tier).
3. Copy the key.

### 2. Create a Discord Webhook
1. In your Discord server, open the target channel's **Edit Channel (gear icon)** → **Integrations** → **Webhooks** → **New Webhook**.
2. Name it (e.g., `Daily News Bot`) and click **Copy Webhook URL**.

### 3. Add GitHub Repository Secrets
In this GitHub repository, open **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret Name | Value |
| :--- | :--- |
| `GEMINI_API_KEY` | Your Google AI Studio API key |
| `DISCORD_WEBHOOK_URL` | Your Discord channel webhook URL |

*(Optional)* Under the **Variables** tab, you can set `GEMINI_MODEL` if you want to pin a specific Gemini model ID.

### 4. Test It Immediately
1. Go to the **Actions** tab → **Daily News Digest** → **Run workflow**.
2. Leave `dry_run` unchecked to post straight to Discord (or check `dry_run` first to preview in logs).
3. After that, the bot automatically runs every day at **08:00 HKT (`00:00 UTC`)**.

---

## Scaling: Adding More Corners & Channels

### Enable a Pre-Built Corner
Open [`config/corners.yaml`](config/corners.yaml) and flip `enabled: false` to `enabled: true` on `stocks`, `politics`, `music`, `live_shows`, or `restaurants`.

### Add a Brand-New Corner
Add a new block under `corners:` in `config/corners.yaml` using any combination of `rss`, `hackernews`, `google_news`, or `reddit` sources:

```yaml
  - id: "japan_travel"
    name: "Japan Travel & Deals"
    emoji: "✈️"
    color: "#0EA5E9"
    enabled: true
    max_items: 4
    lookback_hours: 48
    focus_instructions: "Highlight flight deals, seasonal events, and travel updates for Japan."
    sources:
      - type: "google_news"
        name: "Japan Travel"
        query: "\"Japan travel\" OR \"Tokyo\" new opening"
        max_items: 10
```

### Route a Corner to Its Own Discord Channel
1. Add `discord_webhook_env: "DISCORD_WEBHOOK_STOCKS"` under that corner in `config/corners.yaml`.
2. Add `DISCORD_WEBHOOK_STOCKS` as a GitHub Secret and uncomment it in `.github/workflows/daily-digest.yml`.

### Change Schedule or Language
- **Schedule**: Edit the `cron:` expression in `.github/workflows/daily-digest.yml` (times are in UTC).
- **Language**: Change `bot.language` in `config/corners.yaml` (e.g., `"Traditional Chinese"`, `"English"`, or `"Bilingual English and Traditional Chinese"`).

---

## Local Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env
# Fill in GEMINI_API_KEY and DISCORD_WEBHOOK_URL in .env

# Preview without posting to Discord (or add --no-llm to test feeds without an API key)
news-bot --dry-run

# Run specific corners only
news-bot --corners global,tech_ai --dry-run

# Run unit tests
pytest -v
```
