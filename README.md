# Telegram E-Learning Bot

A modular Python Telegram bot for recorded lessons, sequential module unlocking, end-of-module quizzes, instant scoring, teacher analytics, and CSV export. Videos are never downloaded to the application server. Each teacher upload is copied into a private Telegram channel, and the database stores only the resulting Telegram `file_id` plus the archived channel message ID.

The implementation uses `python-telegram-bot` 22.x, Supabase Postgres, and a webhook or polling entry point. The current `ConversationHandler` documentation warns that conversations depend on updates being processed one at a time; the application therefore explicitly disables concurrent update processing.[1] The Supabase adapter uses the official `create_client`, `select`, `insert`, `upsert`, filters, and paginated range patterns.[2] [3]

> **Important operational distinction:** this repository is production-oriented code, but a provider's free tier may sleep, restrict background processes, or provide no uptime guarantee. Render's own free-tier documentation says free instances have important limitations and should not be used for production applications.[4] Use the included Render path for a zero-cost hobby or pilot deployment, and use an always-on paid process or another provider when dependable 24/7 availability is required.

## Repository layout

| File | Responsibility |
| --- | --- |
| `bot.py` | Application startup, environment validation, command registration, webhook/polling mode, and global error handling. |
| `config.py` | Immutable settings loaded from environment variables. |
| `database.py` | Supabase repository for modules, lessons, quizzes, students, attempts, progress, summaries, and CSV rows. |
| `admin_handlers.py` | Teacher authentication and `ConversationHandler` flows for module creation, video registration, quiz authoring, summaries, and exports. |
| `student_handlers.py` | Student menu, module navigation, Telegram video delivery, quiz callbacks, scoring, and progression. |
| `quiz_engine.py` | Quiz validation, deterministic scoring, and answer-review formatting. |
| `schema.sql` | Supabase/Postgres tables, indexes, constraints, and row-level-security defaults. |
| `.env.example` | Configuration template. Copy it to `.env` locally; never commit the real file. |
| `render.yaml` | Optional Render Blueprint for a Python web service. |
| `requirements.txt` | Runtime dependencies. |

## Architecture

The bot has four persistent concepts. A **module** is a published course section ordered by `position`. A **lesson** points to a Telegram-channel-archived media object through `telegram_file_id`; the database never stores a raw video. A **quiz** belongs to one module and contains ordered questions with JSON options and a zero-based correct-option index. A **module progress** record links a Telegram user to a module and stores unlock time, completion time, best score, and attempt count.

The first published module is automatically unlocked when a student first starts the bot. After a passing attempt, the current module is marked completed and the next published module is unlocked. A failed quiz remains retryable, and every attempt is retained for reporting. Answers are kept in temporary Telegram `context.user_data` only until submission; the submitted answer map is stored with the attempt for auditability.

The administrator is authenticated by the immutable numeric Telegram user ID in `ADMIN_TELEGRAM_ID`. A username is not used as an authorization credential because usernames can change. The private storage channel must contain the bot as an administrator with permission to post messages. On every `/add_video` flow, the bot copies the teacher's video or video document into that channel and stores the archived message's `file_id`. Students receive that archived file ID directly from Telegram.

## 1. Create the Telegram bot

Open Telegram and start a conversation with [@BotFather](https://t.me/BotFather). Run `/newbot`, choose a display name, and then choose a unique username ending in `bot`. BotFather returns a token that resembles `123456789:AA...`. Treat this token as a password. Do not put it in Git, screenshots, public issue reports, or client-side code.

Start the new bot once and send `/whoami`. The bot replies with your numeric Telegram user ID. Put that number in `ADMIN_TELEGRAM_ID`. You can also use [@userinfobot](https://t.me/userinfobot), but `/whoami` avoids relying on a third-party bot.

## 2. Create the private Telegram storage channel

Create a private channel in Telegram, for example `Course Video Archive`. Add the bot as an administrator and grant it permission to post messages. Do not publish the channel invite link to students; students do not need channel membership because the bot sends the archived media into their private chat.

The channel ID is usually a negative number beginning with `-100`. To discover it, temporarily stop the running bot, forward a channel post to the bot, send one update, and inspect the update JSON returned by the Telegram Bot API. The forwarded message contains a `forward_origin.chat.id` value for the source channel. Set that value as `STORAGE_CHANNEL_ID`. Alternatively, use a trusted Telegram update-inspection utility and verify that the ID is the private channel you created.

The bot's archive copy is intentional. It makes the private channel the canonical Telegram CDN/archive and ensures that an accidental upload from a teacher's private chat is still stored in the intended channel. If the bot cannot post to the channel, `/add_video` stops before registering the lesson and tells the teacher to fix the channel permissions.

## 3. Create the Supabase database

Create a project at [Supabase](https://supabase.com/), open **SQL Editor**, paste the complete contents of `schema.sql`, and run it. The script creates the tables, indexes, constraints, and RLS settings. Supabase's documentation notes that the Python client uses the Data API and that table access must be exposed and granted appropriately.[2] This bot uses the server-side `service_role` key, so the schema intentionally creates no anonymous or authenticated policies; the backend remains the only database client.

In Supabase project settings, copy the project URL into `SUPABASE_URL` and copy the server-side `service_role` key into `SUPABASE_KEY`. Never expose this key in a frontend, Telegram message, Git repository, or public deployment log. If your Supabase project has Data API exposure controls, expose the tables created by `schema.sql` for the server-side integration. The official Supabase Python reference shows initialization with `create_client(url, key)` and CRUD operations through `supabase.table(...).select(...).execute()`.[2] [3]

## 4. Run locally

From the repository root, create a virtual environment and install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` and set the real values for `BOT_TOKEN`, `ADMIN_TELEGRAM_ID`, `STORAGE_CHANNEL_ID`, `SUPABASE_URL`, and `SUPABASE_KEY`. For local development, leave `PUBLIC_URL` and `WEBHOOK_SECRET` blank. The bot then uses long polling.

Start the bot:

```bash
python bot.py
```

Open the bot in Telegram and send `/start`. If the database is configured correctly, the student menu appears. The process must remain running while you test polling mode. Stop it with `Ctrl+C`.

## 5. Teacher workflow

The teacher uses the following sequence:

| Command | Flow |
| --- | --- |
| `/new_module` | Sends the title and description in two messages. The bot assigns the next module position automatically. |
| `/add_video` | Sends a module position, lesson title, and then uploads or forwards a video. The bot copies it to the private channel and stores the archived `file_id`. Repeat for each lesson. |
| `/add_quiz` | Sends a module position, quiz title, each question, one option per line, and the correct option number. `/done` finishes the quiz. |
| `/summary` | Shows registered students, published module count, completed module records, average attempt score, and a per-student score breakdown. |
| `/export_scores` | Sends a UTF-8 CSV document with one row per student/module progress record. |
| `/cancel` | Cancels an active authoring conversation and clears its temporary draft. |

The authoring flows are deliberately serialized with `ConversationHandler`. The official documentation describes entry points, per-state handlers, fallbacks, and `ConversationHandler.END`; the code follows that pattern for every multi-message teacher workflow.[1]

## 6. Student workflow

Students send `/start` and see **My Courses** and **My Progress** inline buttons. Selecting a module displays its description, lesson count, and quiz readiness. A locked module is visible but cannot be started until the previous module has a passing completion record.

Selecting **Start Module** sends each archived Telegram lesson in order. After the final lesson, the bot displays **Take Module Quiz**. Each question is an inline keyboard. The bot accepts one answer per question, rejects stale or tampered callback data, and shows a submit button after the final answer. Submission immediately calculates the percentage, displays correct-answer review, records the attempt, and unlocks the next module when the configured passing score is met.

## 7. Deploy on Render for a zero-cost pilot

Render supports free Python web services, but its official documentation says free instances have significant limitations and should not be used for production applications.[4] The included `render.yaml` creates a free web service. The bot automatically uses webhook mode when both `PUBLIC_URL` and `WEBHOOK_SECRET` are set; otherwise it uses polling.

Push the repository to GitHub. In Render, choose **New → Blueprint** or create a **Web Service** from the repository. Use the following settings if configuring it manually:

| Setting | Value |
| --- | --- |
| Runtime | Python |
| Plan | Free for a pilot, subject to Render's free-tier limitations |
| Build command | `pip install -r requirements.txt` |
| Start command | `python bot.py` |
| Environment variables | All variables from `.env.example`; never commit their values |

Set the secrets and values in Render's environment-variable panel. `PUBLIC_URL` must be the deployed HTTPS service URL, such as `https://your-service.onrender.com`. Generate a webhook secret locally with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

After the first deploy, set `PUBLIC_URL` and `WEBHOOK_SECRET` together and redeploy. The application calls Telegram's webhook setup through `python-telegram-bot` and listens on Render's `PORT` value. Do not run both polling and webhook modes for the same bot token; Telegram must have one active update-delivery method.

Because free services may sleep or be constrained, validate the deployment by sending `/start`, `/whoami`, and a teacher-only command. Inspect Render logs if the bot does not answer. For a dependable production service, use an always-on plan or a host whose free policy explicitly supports the required uptime; the zero-cost Render option is best treated as a pilot.

## 8. PythonAnywhere alternative

PythonAnywhere provides a free Beginner account, but its official pricing page lists always-on tasks among the paid-plan capabilities and gives the free account restricted outbound internet access.[5] Its scheduled-task documentation further states that scheduled tasks work for paid accounts or certain free accounts created before January 2026, with one daily task and a two-hour limit for eligible legacy free accounts.[6] Therefore, a newly created free PythonAnywhere account should not be treated as a dependable always-on host for this bot.

For a paid PythonAnywhere account with an Always-On Task, upload the repository, create a virtual environment, install `requirements.txt`, set the environment variables, and run `/home/yourusername/telegram_elearning_bot/bot.py` as the task command. Leave `PUBLIC_URL` and `WEBHOOK_SECRET` blank to use polling, or adapt the deployment to a PythonAnywhere web-app webhook entry point. For a genuinely zero-cost deployment, Render's free web-service pilot path is simpler for this repository, with the uptime caveat described above.

## Security and reliability checklist

Use the Supabase `service_role` key only in the server environment and rotate it if it is ever exposed. Keep the storage channel private and restrict its administrators. Use a long random `WEBHOOK_SECRET`; do not use the bot token as the webhook secret. Keep `ADMIN_TELEGRAM_ID` numeric and verify it with `/whoami` before deployment.

Do not log bot tokens, Supabase keys, raw Telegram updates, or answer payloads containing personal data. The global error handler logs stack traces server-side but sends a generic message to students. The database layer paginates reads because Supabase documents a default maximum of 1,000 returned rows.[2] For larger courses, add server-side reporting views or RPC functions and archive old attempt data according to your retention policy.

A Telegram `file_id` is scoped to the bot that received or sent the file. This code therefore always uses the same bot to archive and later deliver lessons. If you replace the bot token with a different bot, re-register or migrate the videos so the new bot has valid file IDs.

## Troubleshooting

If `/add_video` says the archive failed, confirm that the bot is an administrator in the private channel and that the configured channel ID is correct. If students see an empty course list, confirm that `schema.sql` ran successfully and that modules are present in Supabase. If a module remains locked, confirm that the preceding quiz attempt reached the configured `PASSING_SCORE_PERCENT` and that `completed_at` exists in `module_progress`.

If the bot does not respond after switching to webhook mode, confirm that `PUBLIC_URL` is the public HTTPS URL without a trailing slash, `WEBHOOK_SECRET` is non-empty, the Render service is running, and there is no second process using the same bot token in polling mode. If database errors mention permissions, confirm that `SUPABASE_KEY` is the server-side service-role key and that the tables are available through the Supabase Data API.

## References

[1]: https://docs.python-telegram-bot.org/en/stable/telegram.ext.conversationhandler.html "python-telegram-bot v22.8 ConversationHandler documentation"
[2]: https://supabase.com/docs/reference/python/initializing "Supabase Python client initialization and Data API guidance"
[3]: https://supabase.com/docs/reference/python/select "Supabase Python select, filters, pagination, and CRUD reference"
[4]: https://render.com/docs/free "Render Deploy for Free documentation"
[5]: https://www.pythonanywhere.com/pricing/ "PythonAnywhere plans and pricing"
[6]: https://help.pythonanywhere.com/pages/ScheduledTasks/ "PythonAnywhere scheduled tasks documentation"
