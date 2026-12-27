# polish-exam-trainer

A Telegram bot that helps foreigners living in Poland prepare for the state **B1 Polish language exam**,
needed for EU long-term residence and citizenship.

- **Free:** a 35-question quiz "Would you pass the Polish citizenship test?" with a shareable result card.
- **Paid (Telegram Stars):** a B1 trainer with grammar and reading tasks, explanations and
  repetition of mistakes. Writing, listening and speaking are not included.

Interface languages: Russian and Ukrainian. B1 tasks are always in Polish.

> Status: stage 6 of 7 (a minimal B1 trainer), selling is switched off. The bot is not public yet.

## Screenshots

| Quiz | Result card | Commands |
|---|---|---|
| <img src="docs/screenshots/quiz.png" width="260" alt="A quiz question with A-D answer buttons"> | <img src="docs/screenshots/result-card.png" width="260" alt="The shareable result card with a bar per section"> | <img src="docs/screenshots/menu.png" width="260" alt="The list of bot commands shown by /help"> |

Screenshots are from a development build; the full quiz has 35 questions.

## Quick start

Requirements: Docker with Docker Compose, and a bot token from [@BotFather](https://t.me/BotFather).

```bash
cp .env.example .env      # then put your token into BOT_TOKEN
docker compose up --build
```

This starts PostgreSQL, Redis and the bot. On start the bot applies database migrations and loads
questions into the database. Open your bot in Telegram and send `/start`.

The "/" menu is set by the bot at every start from one list (`bot/commands.py`), in Russian and
Ukrainian:

| Shown | Commands |
|---|---|
| always | `/start`, `/quiz`, `/review`, `/language`, `/waitlist`, `/unsubscribe`, `/help`, `/terms`, `/paysupport`, `/delete_me` |
| with `PRIVACY_POLICY_URL` | `/privacy` |
| with `PRESALE_ENABLED=true` | `/buy`, `/transfer` |
| admins (`ADMIN_IDS`) also | `/stats`, `/purchases`, `/refund` |

Every handler works whatever the menu shows; admin handlers check the user ID themselves.
`/language` switches between Russian and Ukrainian at any time without losing progress.
In development mode there are also `/dev_quiz` and `/dev_card [0-35]` (a sample result card with
the share button, to test sharing without questions).

In production the bot takes no new users until `PRIVACY_POLICY_URL` is set: newcomers see
"the bot opens soon" and nothing about them is stored.

Admins (`ADMIN_IDS`) get a message at start and once a day if a reviewed question expires within
14 days or a section has fewer than 2 spare reviewed questions.

### One-time setup in @BotFather

The "Send to a friend" button shares the result card through inline mode. Enable it once:

1. `/setinline`: choose the bot, enter a placeholder such as `result`.
2. `/setinlinefeedback`: choose the bot, set `100%`. Telegram then reports each sent card,
   which is counted as the `result_shared` event.

## Payments (Telegram Stars)

- `/buy` shows the offer, `/terms` the purchase terms (accepted before paying), `/paysupport` help and
  refunds, `/transfer` one free move to the next exam session. Admins: `/refund <charge_id>`, `/purchases`.
- Invoices use currency `XTR` with an empty provider token; access opens only after
  `successful_payment`; the same payment twice creates one purchase.
- Everything is off by default: `PRESALE_ENABLED`, `SALES_ENABLED` (needs `TRAINER_ENABLED`).
- Presale: start `PRESALE_START_DATE`, at most `PRESALE_LIMIT` buyers, refunds on request until 14 days
  after the start, and an automatic refund to everyone if the trainer is not on by the start date.
- Manual check: a separate test bot in ordinary Telegram with `PRICE_STARS=1`, then a refund
  (docs/stars_test_environment.md). Before selling: the production token, `PRICE_STARS=500`,
  a real `SUPPORT_CONTACT` and checked `/terms`.
- Exam sessions live in `EXAM_SCHEDULE` with their source and check date; access lasts until 23:59
  (Warsaw) of the last exam day.

## Sharing and referrals

- After a full quiz the bot sends a 1080x1350 PNG card (no personal data) with the user's
  referral link `t.me/<bot>?start=ref_<code>` in the caption.
- Everyone sees the first 3 mistakes with the correct answer, explanation and source. When an
  invited friend finishes the quiz for the first time, the inviter gets a message and the rest opens:
  `/review`.
- The card uses DejaVu Sans (`src/polish_exam_trainer/assets/fonts`, free license, Cyrillic).

## B1 trainer (reading and grammar)

- `/trainer`: a short training of up to 10 tasks in Polish (multiple choice or one typed word).
  After each answer the bot shows the right answer and an explanation in Russian or Ukrainian.
  A typed word ignores case and spaces; a word without its Polish letters (czapke) is wrong,
  and the bot says that the Polish letters are missing.
- Mistakes come back after 1, 3 and 7 days; due repetitions come first in the next training.
- `/progress`: right answers per section (marked from 50%, the exam threshold) and weak topics.
- A started training is kept in the database and continues after a restart of the bot.
- Access: with `TRAINER_ENABLED=false` (default) only admins and users with access (a purchase,
  or `/grant <telegram_id> [days]` by an admin; `/revoke <telegram_id>`). With `true` everyone
  gets 5 free tasks (`TRAINER_FREE_TASKS`); the rest needs access.
- Menu: `/trainer` and `/progress` for everyone with `TRAINER_ENABLED=true`, always for admins;
  `/grant` and `/revoke` only in the admin menu.
- Tasks: `content/b1/` has 10 own draft samples; the full base is `questions/b1/` (ignored by git).
  Format: the docstring in `src/polish_exam_trainer/services/b1_content.py`. Check files with
  `uv run python -m polish_exam_trainer.check_tasks questions/b1/` (one right answer, explanations
  in both languages, known topics, no repeated tasks). Only a person sets `status: reviewed`,
  after a Polish teacher has checked the task.
- A typed word is compared and forgotten: only "right or wrong" is stored. `/delete_me` removes
  trainings, answers, repetitions and grants.

## Questions

- `content/` holds 10 sample questions. They are drafts and are never shown in the real quiz.
- The full question base lives in `questions/` (ignored by git), or any folder set in `QUESTIONS_DIR`.
  Docker Compose mounts `./questions` read-only.
- File format: see the docstring in `src/polish_exam_trainer/services/content.py`.
- Only a person sets `status: reviewed`, after checking the facts and the source. The quiz uses
  only reviewed questions; if there are not enough for 25/5/5, it does not start.

Check files before starting the bot:

```bash
uv run python -m polish_exam_trainer.check_questions questions/
```

## Development mode

`ENVIRONMENT=development` (set in `.env.example`) enables `/dev_quiz`: a short quiz (4/1/1)
from draft questions, marked as a draft and excluded from analytics. The default is `production`,
where the command does not exist and the service refuses to start such a quiz.

`DEV_DRAFTS_IN_QUIZ=true` (development only, refused in production) lets the full quiz (`/quiz`,
the menu button) take draft questions too, each marked as a draft: results, the card and invitations
can be tried before questions are reviewed. Unlike `/dev_quiz`, these attempts count in `/stats` and
invitations of the development database. With `TRAINER_ENABLED=true` the trainer also shows
draft tasks in development.

## Production

A separate production bot runs from `docker-compose.prod.yml` (amd64 and arm64) with daily database
backups, each checked by a test restore and encrypted with the owner's `age` key; a Windows Task
Scheduler job downloads them daily and warns after 3 days without a fresh copy. Guides: launch on
Oracle Cloud Always Free [docs/deploy.md](docs/deploy.md), moving servers [docs/migrate.md](docs/migrate.md),
server options [docs/servers.md](docs/servers.md).

**Backups guard sales, not the bot.** New sales (presale or regular) are open only while there is a
copy from the last 3 days both on the owner's computer and in external storage. Without them the
bot keeps running: the quiz, buyers' access, refunds, `/paysupport` and `/delete_me` work; only the
buy buttons disappear and payments are declined, and admins get a message. Sales reopen by
themselves when fresh copies arrive.

The bot refuses to start in production
without `ADMIN_IDS` or with the default database password. Admins get a message at every start, on
handler errors (no user text) and when a backup fails; `/stats` shows the funnel by traffic source.
Each user is limited to 20 actions per 10 seconds (payments are never limited).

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
7. B1 writing with AI feedback and limits (postponed until feedback on the free quiz)
