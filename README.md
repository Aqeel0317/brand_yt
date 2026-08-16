# YouTube Growth Copilot — Backend

FastAPI backend for the YouTube channel growth tool. Users sign up, take a
short onboarding quiz, get AI-suggested YouTube niches based on their
strengths/weaknesses/interests, link their YouTube channel for analysis,
and generate weekly content roadmaps (video ideas, thumbnail prompts,
captions, hashtags, and posting times) grounded in live trending-topic
search.

- **DB:** SQLite by default (zero setup for local dev). Set `DB_HOST` /
  `DB_USER` / `DB_PASSWORD` / `DB_NAME` env vars to switch to **Azure
  Database for PostgreSQL** with no code changes — same pattern as the
  main BrandsElevate backend.
- **AI:** GPT-4.1-mini via **Azure OpenAI** (Azure AI Foundry endpoint),
  same client pattern as the main app (`AZURE_OPENAI_ENDPOINT` /
  `AZURE_OPENAI_API_KEY` / `AZURE_OPENAI_DEPLOYMENT`).
- **Trending topics:** DuckDuckGo search (`ddgs` package) — no API key
  required.
- **Channel analysis:** uses the official YouTube Data API when
  `YOUTUBE_API_KEY` is set (accurate channel + per-video stats) and
  falls back to the legacy About-page/RSS scrape if you prefer a
  keyless setup.

## Quick start (local, SQLite)

```bash
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env and add your AZURE_OPENAI_ENDPOINT / AZURE_OPENAI_API_KEY + YOUTUBE_API_KEY
uvicorn app.main:app --reload
```

API docs at `http://localhost:8000/docs`.

## Switching to Azure PostgreSQL in production

Set these environment variables (e.g. in Azure App Service → Configuration):

```
DB_HOST=yourserver.postgres.database.azure.com
DB_USER=your_db_user
DB_PASSWORD=your_db_password
DB_NAME=youtube_tool
DB_PORT=5432
DB_SSLMODE=require
```

No code or migration changes needed — `Base.metadata.create_all()` runs on
startup and creates all tables in Postgres the same way it does in SQLite.

## API overview

| Area | Endpoint | Notes |
|---|---|---|
| Auth | `POST /api/auth/register` | name, email, password → JWT |
| Auth | `POST /api/auth/login` | email, password → JWT |
| Auth | `GET /api/auth/me` | current user |
| Onboarding | `GET /api/onboarding/questions` | static quiz definition |
| Onboarding | `POST /api/onboarding/submit` | answers → strengths/weaknesses/interests + 3 AI niche suggestions |
| Onboarding | `GET /api/onboarding/result` | fetch previously saved result |
| Channels | `POST /api/channels` | `{channel_url}` → scrapes + AI-classifies niche |
| Channels | `GET /api/channels` / `GET /api/channels/{id}` | list / fetch |
| Channels | `DELETE /api/channels/{id}` | remove |
| Roadmaps | `POST /api/roadmaps/generate` | `{channel_id}` → 7-day plan (DDG trends + GPT-4.1-mini) |
| Roadmaps | `GET /api/roadmaps/channel/{channel_id}` | history for a channel |
| Roadmaps | `GET /api/roadmaps/{id}` | single roadmap with all 7 video ideas |
| Roadmaps | `POST /api/roadmaps/{roadmap_id}/ideas/{idea_id}/upload` | `{is_uploaded}` → mark/unmark a day as uploaded, clears the "missed day" flag |
| Roadmaps | `POST /api/roadmaps/{roadmap_id}/ideas/{idea_id}/justify` | `{reason}` → records why a day was missed and regenerates the roadmap around it |
| Lessons | `GET /api/channels/{channel_id}/lessons` | per-channel warm-up lesson completion state |
| Lessons | `POST /api/channels/{channel_id}/lessons` | `{lesson_id, completed}` → mark a warm-up lesson done/undone |

All routes except `/api/auth/register`, `/api/auth/login`, and
`/api/health` require `Authorization: Bearer <token>`.

## Real channel analytics (YouTube Data API preferred)

`POST /api/channels` and `POST /api/channels/{id}/refresh` call the
official YouTube Data API v3 whenever `YOUTUBE_API_KEY` is set, so the
backend stores **exact subscriber counts and per-video view numbers**
for the latest uploads (pulled from the channel's uploads playlist).
This data is then fed into `app/services/channel_analytics.py`, which
turns those stats into:

- `avg_views` / `median_views`
- `best_performing_video` / `worst_performing_video`
- `view_trend` (rising / declining / stable) with `%` change
- `avg_days_between_uploads` and `upload_cadence` (consistent / inconsistent)
- `days_since_last_upload`
- `avg_engagement_signal` (like-count proxy, relative to the channel's own history)

If you skip the API key, the service automatically falls back to the
existing About-page + RSS scrape. That still returns titles and publish
dates (and legacy feeds that expose views), but YouTube has been phasing
view counts out of the public RSS feed, so setting `YOUTUBE_API_KEY`
is strongly recommended for accurate analytics.

GPT-4.1-mini is then given these real numbers (not just titles) and returns:

- `mistakes_to_avoid` — evidence-based, tied to the actual analytics (e.g.
  "views dropped 35% after switching topics", "uploads are irregular",
  "28 days since your last video")
- `best_content_ideas` — grounded in what's demonstrably working (e.g.
  follow-ups to the best-performing video)
- `strengths_observed`, `opportunities`, `niche`, `content_style`

If Azure OpenAI isn't configured, a rule-based fallback still generates
mistakes/ideas directly from the computed analytics (e.g. flags a
declining trend or inconsistent cadence), so the feature never goes empty.

These same fields (`analytics`, `mistakes_to_avoid`, `best_content_ideas`)
are then fed into `POST /api/roadmaps/generate`, so the weekly roadmap
actively steers away from past mistakes and doubles down on what's working.

## Each generated video idea includes

- `video_type` (short/long form)
- `title`, `description`
- `thumbnail_prompt` — ready to feed into an image generator
- `caption` — ready-to-post video description
- `hashtags`
- `posting_time`
- `trending_topic_used` — which live trend it's based on

## Connecting the `tools.zip` frontend

This backend is plain FastAPI + JSON REST, so it's framework-agnostic on
the frontend. Point the existing tool-runner frontend (from `tools.zip`,
which shares the BrandsElevate theme/design tokens in `full_app.zip`) at
this backend's base URL, store the JWT from `/api/auth/login` or
`/api/auth/register`, and send it as `Authorization: Bearer <token>` on
every subsequent call. Register a new tool entry the same way the other
tools in that project are wired up (see `themeConfig.ts` / `src/tools` in
`tools.zip`), using the endpoints listed above.

## Schema changes in this version

This version adds `is_uploaded` / `uploaded_at` to `video_ideas`, plus two
new tables: `missed_day_justifications` and `lesson_progress`. Since
`Base.metadata.create_all()` only creates **missing** tables/columns and
never `ALTER`s existing ones, if you already have a deployed database:

- **SQLite (local dev):** easiest is to delete the `.db` file and let it
  recreate, or run a quick `ALTER TABLE video_ideas ADD COLUMN
  is_uploaded BOOLEAN DEFAULT 0` / `ADD COLUMN uploaded_at DATETIME`.
- **Postgres (prod):** run the equivalent `ALTER TABLE` statements, or
  switch to Alembic migrations going forward.

## Deploying to Azure App Service

1. `runtime.txt` pins Python 3.12.
2. `startup.sh` runs Gunicorn + Uvicorn workers (`startup.sh` is the App
   Service "Startup Command").
3. Set all the env vars above (DB_*, AZURE_OPENAI_*, JWT_SECRET,
   ALLOWED_ORIGINS) in Configuration → Application settings.
