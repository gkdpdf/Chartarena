# ChartArena: Master the Market Before It Moves

ChartArena is a skill-based, educational chart-prediction game. Players study historical
5-minute candles for NIFTY 50, BANK NIFTY, SENSEX and selected Indian stocks, draw where
they expect price to go over the next 1–3 trading sessions, lock the prediction, and watch
the real candles replay over their drawing. A transparent, deterministic engine scores the
prediction out of 100.

> **Not a trading product.** No real money, betting, prizes or payments are involved.
> Scores measure how closely a drawing matched historical price action. They are not a
> probability of profitable trading and are not investment advice.

> **About the bundled data:** no licensed NSE/BSE intraday history ships with this repo.
> On first start the backend generates **synthetic demo datasets** on the real NSE trading
> calendar. They are stored with `is_synthetic = true` and labelled "Synthetic demo data"
> everywhere in the UI. Import real data through the admin page or the CLI (see below).

---

## Contents

- [Quick start (Docker)](#quick-start-docker)
- [Local development](#local-development)
- [Using the app](#using-the-app)
- [Architecture](#architecture)
- [Anti-cheating and data-leakage design](#anti-cheating-and-data-leakage-design)
- [Scoring engine](#scoring-engine)
- [Historical data engine](#historical-data-engine)
- [Gamification and analytics](#gamification-and-analytics)
- [Strategy Lab: thesis, trade plans, liquidity and backtests](#strategy-lab-thesis-trade-plans-liquidity-and-backtests)
- [API overview](#api-overview)
- [Testing](#testing)
- [Configuration reference](#configuration-reference)
- [Deploy: Vercel + Render + Neon](#deploy-vercel--render--neon)
- [Deployment notes and future work](#deployment-notes-and-future-work)

---

## Quick start (Docker)

Requirements: Docker with Compose v2.

```bash
cp .env.example .env        # then edit the secrets in .env
docker compose up -d --build
open http://localhost:3000
```

On first start the backend:

1. runs the Alembic migrations against PostgreSQL;
2. creates the admin account from `CA_ADMIN_EMAIL` / `CA_ADMIN_PASSWORD`;
3. generates the synthetic demo datasets (7 instruments, Jan 2024–Jun 2025, about 7,600
   challenge windows) if no datasets exist. This takes about 20 seconds.

Services: `db` (PostgreSQL 16, volume `pgdata`), `backend` (FastAPI, Parquet datasets in
volume `datasets`; not exposed publicly), and `frontend` (Next.js on port 3000, which
proxies `/api/*` to the backend). Everything fits on a single small VM; 2 vCPU and 2 GB of
RAM is comfortable.

## Local development

Requirements: Python 3.11+, Node 20+ (tested with Node 24).

```bash
# Backend: SQLite by default, no database server needed
cd backend
python3 -m venv .venv
./.venv/bin/pip install -r requirements-dev.txt
./.venv/bin/alembic upgrade head
./.venv/bin/uvicorn app.main:app --reload --port 8000   # seeds the admin user and demo data on first start

# Frontend (second terminal)
cd frontend
npm install
npm run dev            # http://localhost:3000; /api is proxied to http://127.0.0.1:8000
```

Default local admin login: `admin@example.com` / `admin12345`. Change these with
`CA_ADMIN_EMAIL` / `CA_ADMIN_PASSWORD`.

To develop against PostgreSQL instead, set
`CA_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/chartarena`.

## Using the app

| Page | Path | What it does |
| --- | --- | --- |
| Landing | `/` | Product overview |
| Sign up / Log in | `/signup`, `/login` | Email, username and password accounts (JWT) |
| Game modes | `/play` | Daily Challenge, Quick, Swing, Blind and Market Regime modes; instrument and horizon options |
| Prediction workspace | `/play/:attemptId` | Chart (about 75% of the screen), drawing toolbar, lock, animated reveal |
| Results dashboard | `/results/:attemptId` | Score breakdown, overlay chart, baselines, sessions, explanations |
| Strategy Lab | `/lab` | Which of your recorded parameters work; rule builder and backtests; saved strategies |
| Leaderboard | `/leaderboard` | Daily, weekly, monthly and all-time |
| Profile and analytics | `/profile` | Rank progress, trends, per-regime and per-horizon performance, mistakes, achievements, history |
| Admin | `/admin` | Dataset upload and validation, enable/disable, challenge generation config, daily schedule |

### Workspace controls

| Tool | Key | Behaviour |
| --- | --- | --- |
| Pan and zoom | `V` | Chart navigation: drag to scroll, wheel or pinch to zoom, crosshair |
| Draw prediction | `D` | Freehand with mouse, touch or stylus inside the shaded prediction zone. Redrawing over any part replaces it |
| Edit points | `E` | Drag vertices (time and price); press on the path to insert a point; double-click or double-tap a point to delete it |
| Erase | `X` | Removes prediction points, support/resistance levels and trendlines under the pointer |
| Support/resistance | `H` | Click on the bar where the level starts; above the last price it is resistance, below it support |
| Liquidity point | `Q` | Same, as buy-side liquidity (above) or sell-side liquidity (below); change the type in the Levels tab |
| Trendline | `T` | Drag to draw |
| Undo / redo | `Ctrl+Z` / `Ctrl+Shift+Z` | 100-step history; Reset clears the drawing (and can be undone) |
| Indicators | toolbar | EMA 20/50/200, RSI 14, VWAP and volume (VWAP and volume only when the dataset has valid volume) |
| Focus / fullscreen | toolbar | Re-frames the prediction zone; fullscreen chart |

Drawing and navigation are exclusive modes. While a drawing tool is active the chart's own
scroll and zoom handling is turned off, so a stroke never pans the chart. Every drawing is
stored in chart coordinates (timestamp and price), never in pixels, so drawings stay
aligned through zoom, scroll, resize, fullscreen and theme changes. Unlocked drafts are
saved in `localStorage` so a page refresh doesn't lose work.

## Architecture

```
frontend/  Next.js 16 (App Router) · TypeScript · Tailwind CSS 4 · TradingView Lightweight Charts 5
  src/components/chart/PredictionChart.tsx  chart + canvas drawing layer (prediction, levels, trendlines)
  src/components/chart/prediction.ts        prediction model (slot/price vertices, RDP simplification)
  src/app/...                               pages listed above
backend/   FastAPI · SQLAlchemy 2 · Alembic · Pydantic 2 · pandas · NumPy · PyArrow
  app/data/calendar.py      NSE session grid (09:15–15:30 IST, 75 five-minute bars) and holidays
  app/data/validation.py    CSV/Parquet parsing and validation
  app/data/storage.py       CandleStore interface: LocalParquetStore and S3ParquetStore
  app/data/synthetic.py     clearly-labelled synthetic demo generator
  app/indicators.py         EMA, RSI, ATR, session VWAP
  app/scoring/engine.py     deterministic scoring engine
  app/scoring/configs/*.json  versioned scoring parameters
  app/scoring/explain.py    rule-based explanations and mistake tags
  app/services/             challenges, regimes, game flow, gamification, analytics, seeding
  app/routers/              auth, game, public (meta/leaderboard/profile), admin
  alembic/                  database migrations
sample_data/               small SYNTHETIC CSV showing the import format
docker-compose.yml         db + backend + frontend
```

### Data model

`users`, `organizations` (reserved for future private competitions), `instruments`,
`datasets`, `challenges`, `daily_challenges`, `attempts`, `prediction_points`,
`scoring_results`, `leaderboard_entries`, `achievements`, `user_achievements`,
`app_settings` and `audit_log`. Each scoring result stores the engine `scoring_version`
and the SHA-256 `config_hash` of the parameters used.

## Anti-cheating and data-leakage design

- **Future candles never reach the browser before locking.** `POST /api/game/start` and
  `GET /api/game/attempts/:id` serialise only the visible window. The future time slots
  are derived from the public exchange calendar, not from hidden data. Hidden candles are
  read only during scoring and in `GET …/result`, which returns 403 until the attempt is
  scored. The tests check that no hidden close appears in the start payload.
- **Indicators** (EMA, RSI, VWAP, ATR) are computed on the server from the visible candles
  only.
- **Server-side scoring.** The browser sends only `(time, price)` vertices. The backend
  checks that every time is a valid future 5-minute slot, that times strictly increase,
  that there are 2 to N points, and that prices stay within ±25% of the last close. It
  then scores the prediction.
- **Locks are final.** Attempt status moves from `active` to `scored` in one transaction
  (row lock on PostgreSQL). Re-submission returns 409. Starting another game abandons an
  unlocked attempt, which can then never be locked.
- **No repeats.** Attempts are unique per `(user, challenge)`. Challenge selection also
  excludes windows within ±3 sessions of anything the player has already seen on the same
  dataset, and leaderboard entries are unique per `(user, challenge)`.
- **Blind mode** replaces dates with "Day 1…N" on a fixed fake base date, rebases prices
  so the last close is 10,000, and withholds the symbol. The identity is revealed after
  locking. For the **daily challenge** it stays hidden until the day ends, so finished
  players can't leak the chart to others.
- **Regime labels** depend on the future, so they are stored server-side and revealed only
  in the result.
- **Auth and rate limiting.** PBKDF2-SHA256 password hashing and HS256 JWTs. An in-process
  sliding-window limiter allows 20/min on auth, 60/min on game endpoints and 240/min
  elsewhere, keyed by user, or by IP when anonymous.

## Scoring engine

The engine lives in `backend/app/scoring/engine.py`. It is a pure function of numbers, and
its parameters are in versioned JSON (`app/scoring/configs/1.0.0.json`, also served at
`GET /api/scoring/config`).

1. **Alignment.** User vertices are linearly interpolated onto every hidden 5-minute
   candle, anchored at the last visible close. Bars after the last vertex are held flat
   and penalised through coverage.
2. **Normalisation.** An error made *k* bars ahead is divided by `ATR14(visible) × √k`.
   ATR comes from visible candles only, and √k reflects random-walk growth.
   `gauss(z, tol) = exp(-½(z/tol)²)` maps each normalised error to the range 0–1.

| Component | Weight | Definition |
| --- | --- | --- |
| Trend direction and consistency | 30% | 40% overall direction (up/down/flat with an ATR-scaled flat band) plus 60% direction agreement over 12-, 25- and 75-bar sub-intervals, weighted by the size of the actual move |
| Price path | 30% | 75% mean per-bar proximity plus 25% shape correlation (clipped at 0) |
| Final close | 15% | gauss of the close error / (ATR·√N) |
| Swing high/low and turning points | 15% | 60% level and timing of the predicted vs actual swing high and low; 40% F1 match of significant zig-zag pivots within price and time tolerances (false pivots are penalised) |
| Volatility and range | 10% | Log-ratio of predicted vs actual range (60%) and 30-minute realised volatility (40%) |

**Penalties.** The weighted total is multiplied by `coverage^1.5` for incomplete drawings,
and by an erratic-path factor when the path's 30-minute total variation exceeds twice the
market's.

**Gaming resistance.** A single correct endpoint cannot score well: the tests check that
an endpoint-only prediction on a V-shaped day scores below 75. Wide or zig-zag drawings
lose volatility and path points and trigger the erratic penalty. Drawing more points gives
no advantage, because vertices snap to the slot grid and are interpolated.

**Baselines.** Every result is also scored for a *flat price* line and for *historical
trend continuation* (the linear-regression slope of the last visible session). On the demo
pool the flat line averages about 41, trend continuation about 44, and a smoothed hourly
trace of the true path about 92.

**Reproducibility.** Results store the version and config hash.
`python -m app.cli verify-scores` recomputes every stored result with its recorded version
and reports any mismatch. To change parameters, add a new `configs/X.Y.Z.json` and set
`CA_SCORING_VERSION`; never edit a released file.

**Explanations** (`explain.py`) are fixed rules over the computed metrics, for example
"You correctly identified the bullish trend but underestimated the pullback (…)",
"Your final price prediction was accurate, but you missed the reversal", and
"You predicted the market direction correctly but overestimated volatility". Each rule
also emits a mistake tag that the analytics page aggregates.

## Historical data engine

**Format.** CSV or Parquet with the columns `timestamp, symbol, open, high, low, close,
volume`, one symbol per file. `volume` may be empty; index data usually has none, in which
case volume and VWAP are disabled. Naive timestamps are read as Asia/Kolkata candle *open*
times. Timezone-aware timestamps are converted.

**Validation** (`app/data/validation.py`) reports:

- duplicate timestamps (the first is kept);
- invalid OHLC rows (high < max(open, close), low > min(open, close), non-positive values,
  negative volume), which are dropped or cause rejection;
- candles off the 09:15–15:25 five-minute grid;
- rows on weekends or exchange holidays;
- missing candles, incomplete sessions, and trading sessions missing from the date range;
- a minimum of 8 complete sessions.

Challenge windows only use complete, consecutive trading sessions. No candles are ever
generated for overnight hours, weekends or holidays.

**Calendar.** `app/data/calendar.py` lists the NSE trading holidays for 2023–2025. Verify
them against the official NSE circular before importing other years, and add further
dates with `CA_EXTRA_HOLIDAYS=YYYY-MM-DD,…`.

**Import options:**

- Admin UI → *Upload dataset*: run *Validate only* first, then *Validate & import*.
- CLI: `python -m app.cli import-data path/to/NIFTY50_5m.parquet --kind index --instrument-name "NIFTY 50"`
- Example file: `sample_data/SYNTHETIC_nifty50_jan2024_5m.csv` (synthetic, for the format only).

**Storage.** Datasets are Parquet blobs behind the `CandleStore` interface.
`CA_STORAGE_BACKEND=s3` with `CA_S3_BUCKET` switches to `S3ParquetStore` (install `boto3`).

**Challenge generation.** For each valid anchor session the generator creates windows with
3–5 visible sessions (configurable) for each enabled horizon (1/2/3 sessions), and labels
each window's **regime** from the hidden candles: gap-up, gap-down, false breakout, trend
reversal, breakout, high volatility, bullish trend, bearish trend or sideways. Admins can
change these settings and regenerate challenges.

## Gamification and analytics

- **XP:** 10 base + score/2, +20 for the daily challenge, +15 for a correct regime call,
  +10 for beating both baselines, a streak bonus, and achievement rewards.
- **Streaks:** consecutive IST calendar days with at least one completed game.
- **Ranks:** Beginner → Chart Explorer → Trend Hunter → Market Analyst → Price Action
  Expert → Chart Master. Each rank needs a minimum number of games *and* a skill rating,
  where rating = (sum of the last 25 scores + 40 × 5) / (n + 5). One lucky game can't jump
  ranks.
- **Achievements:** 14 badges, for example *Beat the Bots*, *Regime Reader*,
  *Every Weather* and *Swing Master*.
- **Leaderboards:** the daily leaderboard ranks the shared blind chart, one attempt each,
  with ties going to the earlier lock. Weekly, monthly and all-time boards rank by average
  score, with a minimum of 3, 5 and 10 games respectively to qualify. Each chart counts
  once per player.
- **Analytics:** totals, average, best and worst, directional accuracy, improvement over
  time, performance by market bias (bullish/bearish/sideways), regime, horizon and mode,
  skill-component averages, most common mistakes, rule-based insights, and challenge
  history.

## Strategy Lab: thesis, trade plans, liquidity and backtests

The goal: record *what you are thinking* every time you draw, then let the data show which
of those parameters actually work, and turn the good ones into a testable strategy.

**While predicting**, the workspace sidebar has four tabs. Everything is optional and is
submitted together with the prediction, so it is just as immutable after locking.

| Tab | You record | After the reveal |
| --- | --- | --- |
| Forecast | The drawn path (scored as before) | Score out of 100 |
| Thesis | Bias (bull/bear/sideways), setup (pullback, breakout, liquidity sweep…), the signals you see (EMA stack, RSI, equal highs/lows, FVG, order block…), confidence 1–5, your own tags, notes | Bias checked against the actual move; measurable signals marked ✓/✗ against the data |
| Trade | Long/short entry, stop-loss and target (or "Build from my drawing") | Replayed bar by bar: fill, exit (target / stop / time), R-multiple, best/worst excursion |
| Levels | Support, resistance, buy-side and sell-side liquidity, points of interest — clicked on the chart (`H`, `Q`) | Reached or not; if reached, reversed (≥2 ATR back within an hour — a sweep/grab) or broke (closed ≥1 ATR beyond) |

The server also stores an **automatic market snapshot** for every round, computed from the
visible candles only (RSI, EMA 20/50/200 position and slope, last gap, last-session and
last-hour move, range ratio, position in range, distance to the previous day's high/low,
session streak, VWAP distance when volume exists). It is shown in the Levels tab before you
lock — it never contains future information — and its scale-free values are identical in
blind mode.

**Strategy Lab (`/lab`)** groups your locked rounds by every parameter — bias, setup,
signal, confidence, tag, actual regime, horizon and each snapshot bucket — and shows games,
average score, direction and bias accuracy, trade win rate and average R per group, plus
level/liquidity statistics, a trade-plan equity curve and rule-based insights (e.g. whether
your confidence is calibrated, or how often a signal you tick is really present).

**Rule builder and backtests.** Combine snapshot conditions (e.g. *RSI zone is oversold*
and *EMA trend is bull stack*), pick long/short, horizon and exit (hold to the end, or
stop & target in multiples of the 5-minute ATR) and run it over the challenge pool — one
window per instrument per day. Results include trades, win rate, average return in ATR and
%, profit factor, max drawdown, t-statistic, the edge versus the unfiltered baseline, an
equity curve and breakdowns by instrument and by (hindsight) regime. Rules can be saved
and re-run.

Guardrails: backtests need at least 15 matching windows, return aggregates only (the only
windows listed individually are ones you have already played), skip windows near today's
daily challenge, and are clearly flagged when they include synthetic data. **Patterns found
on the synthetic demo data come from the generator, not from markets — import real history
before drawing conclusions.** No costs or slippage are modelled; this is a study tool, not
trading advice.

## API overview

All endpoints are under `/api`. Interactive docs are at `http://localhost:8000/docs`
when running the backend directly.

| Method | Path | Notes |
| --- | --- | --- |
| POST | `/auth/signup`, `/auth/login` | Returns `{token, user}` |
| GET | `/auth/me` | Current user |
| GET | `/meta`, `/scoring/config`, `/health` | Public |
| POST | `/game/start` | `{mode: quick\|swing\|blind\|daily\|regime, horizon?, symbol?, blind?}` returns the visible window only |
| GET | `/game/attempts/{id}` | Visible window, for resuming |
| POST | `/game/attempts/{id}/lock` | `{points: [{time, price}], regime_guess?, thesis?, levels?, trade?}` scores once; 409 if already locked |
| GET | `/game/attempts/{id}/result` | 403 until locked |
| GET | `/game/daily`, `/game/active` | Status helpers |
| GET | `/strategy/options`, `/strategy/lab` | Checklist vocabularies; your parameter analytics |
| POST | `/strategy/backtest` | `{conditions: [{feature, op, value}], side, horizon, exit, stop_atr, target_atr, symbols}` |
| GET/POST/PUT/DELETE | `/strategy/strategies[/{id}]`; POST `/strategy/backtest/strategies/{id}` | Saved strategies |
| GET | `/leaderboard?period=daily\|weekly\|monthly\|all` | |
| GET | `/profile`, `/profile/history` | Analytics |
| * | `/admin/datasets…`, `/admin/config`, `/admin/stats`, `/admin/daily`, `/admin/challenges` | Admin only |

## Testing

```bash
cd backend && ./.venv/bin/pytest -q          # 57 tests (SQLite)
# Same suite against an empty PostgreSQL database:
CA_TEST_DATABASE_URL=postgresql://user:pass@localhost/chartarena_test ./.venv/bin/pytest -q
```

- `tests/test_scoring.py` covers perfect predictions (single and multi-session), reversed
  trends, sideways markets, missing candles, missing hidden or visible data, invalid input,
  incomplete drawings, endpoint-only predictions, erratic and wide-range gaming, ATR
  normalisation in volatile markets, determinism and versioning, baselines, and zig-zag
  pivots.
- `tests/test_api.py` covers auth, leakage checks on the start payload, the full
  play → lock → result flow, refusal to modify a locked attempt, cross-user access,
  backend coordinate validation, blind identity hiding, daily-challenge fairness, no-repeat
  selection, regime calls, profile and leaderboards, admin upload validation (duplicates,
  invalid OHLC, missing candles, missing columns), configuration, and the rate limiter.
- `tests/test_strategy.py` covers trade replay (targets, stop-first on ambiguous bars,
  gaps through stops, unfilled limits, shorts), level sweep/reversal/break classification,
  thesis validation and immutability, snapshot privacy, Strategy Lab grouping, backtest
  maths and guards, saved-strategy ownership, the database candle store, `postgres://` URL
  normalisation, the production start-up guard and the proxy-aware rate-limit key.

The frontend builds with `npm run build`, which includes the TypeScript type-check.

## Configuration reference

Backend environment variables use the `CA_` prefix (see `backend/app/config.py`):
`CA_DATABASE_URL`, `CA_JWT_SECRET`, `CA_JWT_EXPIRY_MINUTES`, `CA_ADMIN_EMAIL`,
`CA_ADMIN_PASSWORD`, `CA_ADMIN_USERNAME`, `CA_AUTO_SEED_DEMO`, `CA_DATA_DIR`,
`CA_STORAGE_BACKEND`, `CA_S3_BUCKET`, `CA_S3_PREFIX`, `CA_CORS_ORIGINS`,
`CA_RATE_LIMIT_ENABLED`, `CA_RATE_LIMIT_*_PER_MINUTE`, `CA_SCORING_VERSION`,
`CA_EXTRA_HOLIDAYS`, plus for hosted deployments:

| Variable | Default | Purpose |
| --- | --- | --- |
| `CA_ENVIRONMENT` | `development` | `production` refuses to start with the default JWT secret, a weak admin password or SQLite |
| `CA_STORAGE_BACKEND` | `local` | `db` stores candle Parquet files inside Postgres (hosts without a persistent disk) |
| `CA_BOOTSTRAP_IN_BACKGROUND` | `false` | Seed demo data / backfill features in a background thread so the port opens at once |
| `CA_CORS_ORIGINS`, `CA_CORS_ORIGIN_REGEX` | localhost | Allowed browser origins (e.g. your Vercel URL; regex for preview URLs) |
| `CA_PROXY_HOPS` | `1` | Trusted proxies in front of the API, for the rate-limit client IP |

`postgres://` and `postgresql://` URLs are rewritten to the psycopg 3 driver automatically.

The frontend reads either `NEXT_PUBLIC_API_URL` (browser calls the API host directly —
used on Vercel) or `BACKEND_URL` (the target of the `/api/*` rewrite on a self-hosted
`next start` / Docker). Both are read **at build time**.

## Deploy: Vercel + Render + Neon

Free-tier layout: **Neon** (PostgreSQL) ← **Render** (FastAPI, `render.yaml`) ← **Vercel**
(Next.js). No credentials are ever committed; each is typed into its own dashboard.

1. **Neon** — create a project (region: Singapore is closest to India). Copy the
   *direct* connection string (not the `-pooler` one), e.g.
   `postgresql://USER:PASSWORD@ep-xxxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`.
2. **Render** — *New → Blueprint*, pick this GitHub repo. Render reads `render.yaml` and
   asks for the secret values: `CA_DATABASE_URL` (the Neon string), `CA_ADMIN_EMAIL`,
   `CA_ADMIN_PASSWORD` (10+ characters) and `CA_CORS_ORIGINS` (your Vercel URL; you can
   set it after step 3). `CA_JWT_SECRET` is generated for you. The first boot runs the
   migrations and seeds the demo data in the background (a few minutes on the free CPU;
   it resumes if the instance sleeps). Check `https://<service>.onrender.com/api/health`.
3. **Vercel** — import the repo with **Root Directory `frontend`** (or run `npx vercel`
   inside `frontend/`), and add the environment variable
   `NEXT_PUBLIC_API_URL=https://<service>.onrender.com`. Deploy.
4. Put the Vercel URL into Render's `CA_CORS_ORIGINS` (comma-separate several; use
   `CA_CORS_ORIGIN_REGEX` for preview deployments) and let Render redeploy.

Free-tier caveats: the Render instance sleeps after ~15 minutes idle, so the first request
afterwards takes up to about a minute; Neon's free compute also suspends when idle. Both
are fine for personal use; upgrade the plans for a public launch.

## Deployment notes and future work

- Run behind a TLS-terminating reverse proxy (Caddy or nginx) in front of port 3000, and
  set strong `CA_JWT_SECRET`, `CA_ADMIN_PASSWORD` and `POSTGRES_PASSWORD` values.
- The rate limiter is in-process. When scaling to multiple backend workers or hosts, move
  it to Redis.
- **Monetisation readiness:** `users.plan` and `organizations` exist for premium tiers,
  advanced analytics, private competitions and academy or college/corporate leagues.
  Payments, prize pools and real-money features are intentionally **not** implemented.
- Charting uses TradingView Lightweight Charts™ (Apache-2.0). Its attribution logo is
  kept enabled, as the licence requires.
