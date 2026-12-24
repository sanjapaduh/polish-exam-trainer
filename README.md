# polish-exam-trainer

A Telegram bot that helps foreigners living in Poland prepare for the state **B1 Polish language exam**,
needed for EU long-term residence and citizenship.

- **Free:** a 35-question quiz "Would you pass the Polish citizenship test?" with a shareable result card.
- **Paid (Telegram Stars):** a B1 trainer with exam-style grammar and reading tasks, explanations,
  and AI feedback on written tasks.

Interface languages: Russian and Ukrainian. B1 tasks are always in Polish.

> Status: early development (stage 1 of 7, project skeleton). The bot is not public yet.

## Quick start

Requirements: Docker with Docker Compose, and a bot token from [@BotFather](https://t.me/BotFather).

```bash
cp .env.example .env      # then put your token into BOT_TOKEN
docker compose up --build
```

This starts PostgreSQL, Redis and the bot. Database migrations run automatically on start.
Open your bot in Telegram and send `/start`.

## Development

Requirements: [uv](https://docs.astral.sh/uv/). It installs the right Python version itself.

```bash
uv sync                    # install dependencies
uv run pytest              # tests (SQLite in memory, no Docker needed)
uv run ruff check .        # lint
uv run ruff format .       # format
uv run mypy src            # type check
```

CI runs the same checks and a Docker build on every pull request.

## Architecture

```text
Telegram ──> bot/ (aiogram handlers, keyboards) ──> services/ (use cases) ──> db/ (models, repositories) ──> PostgreSQL
                │                                       │
                └── locales/ (ru, uk texts)             └── domain/ (pure rules: payload parsing, scoring)
Redis: dialog state (FSM)
```

- `domain/` has no Telegram or database code, so the business rules are easy to test.
- `services/` holds the scenarios (onboarding, quiz, payments) and decides when to commit.
- `bot/` is a thin layer that turns Telegram updates into service calls.

## Decisions

See [docs/decisions.md](docs/decisions.md).

## Roadmap

1. Skeleton: Docker, CI, `/start`, two languages
2. Citizenship quiz: 35 questions, timer, per-section scoring
3. Virality: result card, sharing, referrals, traffic sources
4. Payments with Telegram Stars, refunds
5. Launch: deployment, backups, error tracking, `/stats`
6. B1 trainer: grammar and reading
7. B1 writing with AI feedback and limits
