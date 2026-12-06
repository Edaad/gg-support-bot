# Database schema and business logic

This document describes the relational model in [`db/models.py`](../db/models.py), how pieces relate, and how the **bot** and **dashboard API** use them. Schema changes are managed with Alembic; see [Schema migrations (Alembic)](#schema-migrations-alembic).

Typical deployment uses **PostgreSQL** (`DATABASE_URL`). Types below match the SQLAlchemy declarations; exact SQL types may vary slightly by dialect.

---

## High-level relationships

```mermaid
erDiagram
    clubs ||--o{ club_linked_accounts : "backup admins"
    clubs ||--o{ club_payment_methods : "deposit or cashout"
    clubs ||--o{ groups : "telegram groups"
    clubs ||--o{ player_details : "GG player chats"
    clubs ||--o{ custom_commands : "slash commands"
    clubs ||--o{ broadcast_jobs : "mass messages"
    clubs ||--o{ player_activities : "cooldown timeline"
    clubs ||--o{ cooldown_bypasses : "per player"
    club_payment_methods ||--o{ club_payment_sub_options : "e.g. crypto networks"
    club_payment_methods ||--o{ club_payment_tiers : "amount bands"
    club_payment_tiers ||--o{ club_payment_tier_variants : "weighted rotation"
```

---

## Tables

### `clubs`

One row per **club** (poker/gaming room operator). The **primary** Telegram identity is `telegram_user_id` (must be globally unique). Settings drive welcome/list copy, optional **simple** deposit/cashout (skip interactive flow), **cashout cooldown** and **business hours**, and feature toggles.

| Column | Type | Business meaning |
|--------|------|------------------|
| `id` | integer PK | Internal id; referenced everywhere. |
| `name` | string(100) | Display name in dashboard. |
| `telegram_user_id` | bigint, unique | Primary owner’s Telegram user id; `/set` in DM applies to this club. |
| `welcome_*` | type, text, file_id, caption | Message when bot is added to a group (see **Groups**). |
| `list_*` | type, text, file_id, caption | Content for `/list` (group uses linked club; DM uses user’s own club if they are the owner). |
| `allow_multi_cashout` | bool | If true, `/cashout` lets players pick multiple methods then **Done**; if false, one method then submit. |
| `allow_admin_commands` | bool | If false, global `ADMIN_USER_IDS` from [`config.py`](../config.py) cannot use `/deposit` or `/cashout` in this club’s groups (silent ignore). |
| `deposit_simple_mode` + `deposit_simple_*` | bool + content | When on, `/deposit` sends one canned response (text/photo) with no amount/method UI. |
| `cashout_simple_mode` + `cashout_simple_*` | bool + content | Same for `/cashout`; no cooldown UI in-flow (eligibility still checked first). |
| `cashout_cooldown_enabled` | bool | Enforces wait between **cashouts** based on last activity (see **Player activity**). |
| `cashout_cooldown_hours` | int | Hours after last **deposit or cashout** before another cashout is allowed. |
| `cashout_hours_enabled` | bool | When on, outside the daily window the bot shows an **advisory** that payouts are processed during hours (cashout still accepted). Interpreted in **America/New_York**. |
| `cashout_hours_start` / `cashout_hours_end` | string(5) | e.g. `08:00`–`23:00` local to that timezone. |
| `aces_option_min_deposits` | int, not null, default 0 | **Creator Club only.** Deposits a group must already have (non-cancelled `player_activities` `deposit` rows) before `/deposit` offers the Creator Club / Aces Table picker. `0` = always offer. Groups that already deposit to Aces Table keep the picker regardless. |
| `enable_transfer` | bool, not null, default false | Enables `/transfer`, moving chips between the club's two unions (Round Table `RT<->AT`, Creator Club `CC<->AT`). Also needs the deposit API and `auto_claim_enabled`; single-union clubs ignore it (see [`docs/TRANSFER.md`](TRANSFER.md)). |
| `is_active` | bool | Inactive clubs are excluded from owner resolution in bot queries. |
| `created_at` | datetime | Server default `now()`. |

**Business logic:** Club staff = primary `telegram_user_id` **or** any row in `club_linked_accounts` for that `club_id`. They are exempt from cashout cooldown checks. Global admins are not “staff” unless linked; they follow the same rules as players unless `allow_admin_commands` allows them to use deposit/cashout in groups.

---

### `club_linked_accounts`

**Backup** Telegram accounts that share the same club configuration as the primary. Each `telegram_user_id` is **globally unique** (cannot be another club’s primary or another link).

| Column | Type | Business meaning |
|--------|------|------------------|
| `id` | integer PK | |
| `club_id` | FK → `clubs.id` CASCADE | |
| `telegram_user_id` | bigint, unique | Linked user; can add bot to groups, trigger staff-only custom commands, etc. |
| `created_at` | datetime | |

**Business logic:** Documented in [`LINKED_ACCOUNTS.md`](LINKED_ACCOUNTS.md). `/set`, `/mycmds`, `/delete` in private chat remain **primary-only**; linked users use the dashboard or the primary.

---

### `groups`

Maps a **Telegram group/supergroup** (`chat_id` = Telegram chat id) to exactly one **club**. When the bot is added to a group, the linking user must be the club’s **primary** or a **linked** account; the row is created or updated.

| Column | Type | Business meaning |
|--------|------|------------------|
| `chat_id` | bigint PK | Telegram group id. |
| `club_id` | FK → `clubs.id` CASCADE | Which club’s config applies (`/deposit`, `/cashout`, `/list`, custom commands, etc.). |
| `name` | string(255), nullable | **Current Telegram group title** — updated on every `NEW_CHAT_TITLE` event, and refreshed on `/deposit` / `/cashout`. Intended lookup key `(club_id, name)` → `chat_id` for downstream integrations (`find_group_chat_id_by_name` in [`bot/services/club.py`](../bot/services/club.py)). |
| `first_deposit_claimed` | bool | Promo / first-deposit tracking. |
| `last_deposit_union`, `last_deposit_union_at` | string(2) / timestamptz, nullable | Customer's last `/deposit` union pick — `RT`/`AT` for Round Table, `CC`/`AT` for Creator Club. Routes auto chip-adding when the group title names both unions (`RT AT`, `CC AT`). |
| `aces_join_ack_at` | timestamptz, nullable | Set once a Creator Club player completes an Aces Table deposit, so the one-time join link is only shown before their first one. |
| `added_at` | datetime | |

**Indexes:** `ix_groups_club_id_name` on `(club_id, name)` for title lookup.

**Title sync:** [`update_group_name()`](../bot/services/club.py) keeps `groups.name` in sync and also updates `support_group_chats.telegram_chat_title` for any row with the same `telegram_chat_id`. Triggered from [`on_new_chat_title`](../bot/handlers/track.py) on every rename (even when player bind fails).

**Business logic:** `/deposit` and `/cashout` only run in groups that have a row here. **Broadcast** sends to **all** `chat_id`s for the club’s `groups`. There is no per-group override table; everything is club-level.

---

### `referral_links`

Stable deep-link codes for player support groups. One row per **`(club_id, referrer_chat_id)`**. `/referral` creates or reprints the same `code` (`ref_` + 12 alphanumeric). When the group title’s ClubGG player id changes, `referrer_gg_player_id` is updated in place; `code` does not change.

| Column | Type | Business meaning |
|--------|------|------------------|
| `id` | integer PK | |
| `code` | string(32), unique | Opaque `?start=` payload. |
| `club_id` | FK → `clubs.id` CASCADE | RT / CC / GTO dashboard club. |
| `referrer_gg_player_id` | string(255) | From the titled support group; updated on retitle. |
| `referrer_chat_id` | bigint | Support group where `/referral` ran. |
| `created_at` / `updated_at` | timestamptz | |

**Constraints:** `uq_referral_links_club_chat` — unique `(club_id, referrer_chat_id)`; `uq_referral_links_club_player` — unique `(club_id, referrer_gg_player_id)`.

### `referral_attributions`

First-click attribution: clicker Telegram user → referrer link for one club. Status: `pending` (clicked, no titled bind yet), `credited` (new group titled with a new player id; both groups acked), `closed_duplicate` (title bind hit same-club player-id conflict).

| Column | Type | Business meaning |
|--------|------|------------------|
| `id` | integer PK | |
| `referral_link_id` | FK → `referral_links.id` CASCADE | First-click winner. |
| `club_id` | FK → `clubs.id` CASCADE | |
| `clicker_telegram_user_id` | bigint | Person who opened the deep link. |
| `referred_gg_player_id` | string(255) nullable | Set on first credit; updated on referred retitle. |
| `referred_chat_id` | bigint nullable | New support group chat id. |
| `status` | string(32) | `pending` / `credited` / `closed_duplicate`. |
| `credited_at` / `acked_at` | timestamptz nullable | First credit / first dual-group ack. |
| `deposit_met_at` | timestamptz nullable | Bound Venmo, Cash App, PayPal, Zelle, and crypto on the referred group first reached $100. |
| `deposit_telegram_sent_at` | timestamptz nullable | Referrer support group was told the $30 bonus is coming. |
| `deposit_slack_sent_at` | timestamptz nullable | Escalation Slack post succeeded. |
| `deposit_slack_skipped_at` | timestamptz nullable | Escalation notifications were off, so Slack was not required. |
| `deposit_notify_suppressed` | boolean | Already at $100 when this shipped (or a later bind found them already over). No message. |
| `created_at` / `updated_at` | timestamptz | |

**Constraints:** `uq_referral_attr_club_clicker` — unique `(club_id, clicker_telegram_user_id)` (first click wins); partial unique `uq_referral_attr_club_referred_chat` on `(club_id, referred_chat_id)` where chat id is set.

### `player_details`

Maps an external **GG player id** to a **club** and a list of **Telegram group chat ids** (`chat_ids`). One row per **`(gg_player_id, club_id)`**; multiple groups are stored in the **`BIGINT[]`** column (not `INTEGER[]`, so typical Telegram supergroup ids fit).

| Column | Type | Business meaning |
|--------|------|------------------|
| `id` | integer PK | |
| `chat_ids` | `bigint[]` | Telegram group chat ids for this player–club link. |
| `gg_player_id` | string(255) | External GG player identifier. |
| `gg_nickname` | string(255) nullable | In-game nickname from gg-computer Mongo `player_details` (sync/backfill). |
| `club_id` | FK → `clubs.id` CASCADE | |

**Constraint:** `uq_player_details_gg_player_club` — unique `(gg_player_id, club_id)`.

**Indexes:** B-tree on `club_id` and `gg_player_id`; **GIN** on `chat_ids` for containment queries (e.g. `chat_ids @> ARRAY[id]::bigint[]`).

**No FK to `groups`:** PostgreSQL cannot attach a foreign key to individual elements of an array. Whether each id exists in `groups` must be enforced in **application code** (or custom triggers). Deleting a `groups` row does **not** remove that `chat_id` from arrays automatically.

**Nickname sync:** After gg-computer `POST /process-week/sync`, call [`POST /api/weekly-stats/sync-nicknames`](../docs/API.md). Bot bind (`/track`, title change) best-effort refreshes one row via `GET /player-details`.

**Bulk import (CSV):** [`scripts/import_player_details_csv.py`](../scripts/import_player_details_csv.py) reads `chat_id`, `gg_player_id`, `club_id` (supports `[n]` and `"[2, 3]"`). It aggregates rows, merges `chat_ids` on duplicate `(gg_player_id, club_id)`, and uses `ON CONFLICT` to merge with existing DB rows. **Strict validation:** `gg_player_id` must match `^[0-9]{1,48}-[0-9]{1,48}$`; `chat_id` must be negative (Telegram group chats) unless `--allow-nonnegative-chat-id`; `club_id` must be in `[1, 1000000]`; control characters and CSV formula prefixes (`=`, `+`, `@` on non-chat columns) are stripped. Run **dry run** first (default): `python scripts/import_player_details_csv.py --csv player_data_mapped.csv`. To write: `DATABASE_URL=... python scripts/import_player_details_csv.py --csv player_data_mapped.csv --apply`. Rows with unknown `club_id` in the DB or invalid fields are skipped (warnings printed).

**Auto-tracking via group title:** The bot can bind a group chat to `player_details` by parsing the group title and appending the chat id to `chat_ids` for the `(gg_player_id, club_id)` row.

- **One-group-per-(club,player)**: The bot enforces that a given `(club_id, gg_player_id)` pair cannot be tracked by multiple different Telegram group chats. If another group chat id is already present in `chat_ids` for that row, the bind is blocked and the bot returns a conflict message (title-change and “bot added” triggers still remain silent only for invalid format, not for conflicts).
- **Format**: `SHORTHAND / GGPLAYERID / anything` (example: `GTO / 8190-5287 / ThePirate343`). Round Table may use a combined prefix when a player deposits via both unions: `RT AT / GGPLAYERID / anything`.
- **Club resolution**: `SHORTHAND` is mapped to a canonical `clubs.name` via `CLUB_SHORTHAND_TO_NAME` in [`config.py`](../config.py), then resolved to `clubs.id` (case-insensitive exact match).
- **Triggers**:
  - Rename the group title (bot listens for NEW_CHAT_TITLE). If invalid format, bot is silent.
  - `/track` in the group to bind now (responds with invalid format if it can't parse/resolve).
  - `/info` shows what GG player id(s) are currently bound for this chat (or Not bound).

---

### `broadcast_jobs`

Tracks **dashboard-initiated broadcasts** to all linked groups. Status values include `running`, `done`, `cancelled`. Payload snapshot is stored (`response_type`, text, file id, caption) for audit; progress fields `sent`, `failed`, `errors_json` update during the async send. See [`api/routes/broadcast.py`](../api/routes/broadcast.py).

| Column | Type | Business meaning |
|--------|------|------------------|
| `id` | integer PK | |
| `club_id` | FK → `clubs.id` CASCADE | |
| `status` | string(20) | |
| `total_groups` | int | Target count at start. |
| `sent`, `failed` | int | Progress counters. |
| `errors_json` | text | JSON array of error strings (truncated in worker). |
| `response_*` | | Copy of message being broadcast. |
| `created_at`, `finished_at` | datetime | |

---

### `player_activities`

Append-only style log of **completed** deposit and cashout actions for **cooldown**. One row per completion (not per message). `cancelled` exists so a user can abort a cashout **after** a row was written in edge cases—`cancel_last_cashout_activity` marks the latest cashout row cancelled so cooldown looks back to the previous non-cancelled activity.

| Column | Type | Business meaning |
|--------|------|------------------|
| `id` | integer PK | |
| `club_id` | FK → `clubs.id` CASCADE | |
| `telegram_user_id` | bigint | Player (audit; eligibility is per group). |
| `chat_id` | bigint | Support group where it happened; **cooldown key**. |
| `activity_type` | string(10) | `deposit` or `cashout`. |
| `cancelled` | bool | |
| `created_at` | datetime | |

**Business logic:** `check_cashout_eligibility` uses the **latest non-cancelled** deposit or cashout timestamp for that **support group** (`club_id` + `chat_id`). If cooldown is enabled, the next `/cashout` in that group must wait `cashout_cooldown_hours` after that timestamp (subject to bypasses). The cooldown is per method: while it runs, `/cashout` (`check_cashout_gate`) still opens if the group can see a cashout method with `applies_cashout_cooldown = false`, and offers only those methods; a cashout through one still resets the timer. Business hours are advisory only (off-hours notice). Admin `/add` and `/cash` set the timer for the current group without replying to a message.

---

### `cooldown_bypasses`

Per **support group chat** exceptions for cooldown only (business hours are advisory — see `check_cashout_eligibility`).

| Column | Type | Business meaning |
|--------|------|------------------|
| `id` | integer PK | |
| `club_id` | FK → `clubs.id` CASCADE | |
| `chat_id` | bigint | Support group the bypass applies to. |
| `telegram_user_id` | bigint | Legacy; unused for eligibility. |
| `bypass_type` | string(20) | `one_time` (consumed on next successful check) or `permanent`. |
| `used` | bool | For one-time bypass after use. |
| `created_at` | datetime | |

**Business logic:** Granted via `/bypass` and `/bypasspermanent` in the support group (no reply required); see [`bot/handlers/bypass.py`](../bot/handlers/bypass.py).

---

### `custom_commands`

Club-defined **slash commands** (without the leading slash in the column) with optional **customer visibility**.

| Column | Type | Business meaning |
|--------|------|------------------|
| `id` | integer PK | |
| `club_id` | FK → `clubs.id` CASCADE | |
| `command_name` | string(32) | **Unique per club** (`uq_club_command`); stored lowercased on create/update via API. |
| `response_*` | | Same text/photo pattern. |
| `customer_visible` | bool | If false, only club staff + global admins can trigger in groups; DM behavior follows router rules. |
| `is_active` | bool | |

**Business logic:** The bot resolves the group’s `club_id`, then looks up `command_name`. If `customer_visible` is false, the user must be staff or in `ADMIN_USER_IDS` (see [`bot/handlers/commands.py`](../bot/handlers/commands.py)). `/set` in DM syncs presets into this table for the owner’s club.

---

## Payment config (v2)

Dashboard **Deposit Methods** and **Cashout Methods** tabs edit `club_payment_*` via `/api/v2`. Legacy `/api/clubs/.../methods` CRUD routes are removed. The support bot reads these tables through [`bot/services/club_payment_v2.py`](../bot/services/club_payment_v2.py).

### Principles

- **No legacy columns** — v2 tables have no `legacy_*` fields and no FKs to old payment tables.
- **Greenfield data** — config is authored in the dashboard payment tabs or via `/api/v2`.
- **UI-aligned model** — method = envelope; tier = amount band + default message + Stripe; variant = rotation inside a tier; sub-option = crypto branches.

```mermaid
flowchart LR
  DepositTab["Deposit Methods tab"]
  CashoutTab["Cashout Methods tab"]
  V2API["/api/v2/..."]
  V2Tables[club_payment_*]
  Bot["Support bot (v2 default)"]
  DepositTab --> V2API
  CashoutTab --> V2API
  V2API --> V2Tables --> Bot
```

### Tables

#### `club_payment_methods`

Method **envelope** only — no `response_*` or Stripe fields on the method row.

| Column | Business meaning |
|--------|------------------|
| `club_id`, `direction`, `name`, `slug` | Identity; **unique `(club_id, direction, slug)`** |
| `min_amount`, `max_amount` | Absolute amount envelope for the method |
| `has_sub_options`, `is_active`, `sort_order` | Listing and crypto branching |
| `deposit_limit`, `accumulated_amount` | Deposit cap tracking (deposit direction only) |
| `applies_cashout_cooldown` | Cashout only, default `true`: the method follows the club's cashout cooldown. `false` keeps it offered while the group is in cooldown (e.g. crypto); during cooldown `/cashout` lists only these methods |
| `tracks_manual_requests`, `union_type`, `pool_pay_type`, `deposit_union`, `method_tag` | **Pool Pay** shared methods (`pool_pay_type`: `union_method` or `large_cashout`; slug `{type}-union-{suffix}` or `{type}-lc-{suffix}`) |
| `created_at`, `updated_at` | Audit |

#### `club_payment_tiers`

Amount band + tier-level Stripe checkout defaults. **Player copy lives on variants**, not tiers (except legacy rows pending migration).

| Column | Business meaning |
|--------|------------------|
| `method_id` | FK → `club_payment_methods` CASCADE |
| `label`, `min_amount`, `max_amount`, `sort_order` | Band; **unique `(method_id, label)`** |
| `response_*` | Deprecated for new config — leave empty; use variants |
| `use_group_checkout_link`, `group_checkout_provider`, `hyperlink_text` | Per-group Stripe checkout defaults (variants inherit when override is null) |
| `checkout_min_amount`, `checkout_max_amount` | Optional Stripe session bounds |

Creating a method via API seeds a **Default** tier (band only) plus one empty **Default** variant when `has_sub_options=false`.

Tier create/update validates that each band fits the method absolute min/max and does not overlap sibling tiers (API + dashboard).

#### `club_payment_tier_variants`

Weighted rotation **inside a tier** (`tier_id` NOT NULL). **Required:** every tier on non-sub-option methods must have ≥ 1 variant.

| Column | Business meaning |
|--------|------------------|
| `method_id`, `tier_id` | FKs; variant is always tier-scoped |
| `label`, `weight`, `sort_order`, `is_active` | Rotation among active variants; **unique `(tier_id, label)`**, `weight >= 0`. `is_active = false` keeps the variant out of rotation and leaves its weight unchanged |
| `response_*` | Player message shown to users |
| `use_group_checkout_link` | `NULL` = inherit tier; `true`/`false` = override |
| `group_checkout_provider`, `hyperlink_text` | Stripe when override is enabled |
| `checkout_min_amount`, `checkout_max_amount` | Optional checkout bounds |
| `venmo_tag`, `venmo_link` | Venmo-only destination (`@user` + `https://venmo.com/u/user`); required on save for Venmo variants |
| `venmo_response_mode` | Venmo-only: `default` (cover-memo template), `text`, or `photo` |
| `cashapp_tag`, `cashapp_link` | Native Cash App destination (`$cashtag` + `https://cash.app/$cashtag`); required on save for non-checkout Cash App variants |
| `cashapp_response_mode` | Cash App-only: `default` (cover-memo template), `text`, or `photo`; unused on Stripe checkout variants |

#### `club_payment_sub_options`

Same pattern as legacy sub-options; FK to v2 method only. **Unique `(method_id, slug)`**.

### V2 API (`/api/v2`)

All payment-config routes require dashboard JWT. The flow simulator (`GET /api/clubs/{club_id}/simulate/{direction}`) also reads v2 tables.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/v2/clubs/{club_id}/methods?direction=deposit` | List methods with nested `tiers[].variants[]` |
| POST | `/api/v2/clubs/{club_id}/methods` | Create method (+ Default tier) |
| GET/PUT/DELETE | `/api/v2/methods/{id}` | Read / update / delete method |
| POST | `/api/v2/methods/{id}/reset-accumulated` | Reset deposit cap counter |
| PUT | `/api/v2/clubs/{club_id}/methods/reorder` | Body: `{ "order": [method_ids…] }` |
| GET/POST | `/api/v2/methods/{method_id}/tiers` | List / create tiers |
| PUT/DELETE | `/api/v2/tiers/{id}` | Update / delete tier (cannot delete last tier) |
| GET/POST | `/api/v2/tiers/{tier_id}/variants` | List / create tier variants |
| PUT/DELETE | `/api/v2/variants/{id}` | Update / delete variant |
| GET/POST | `/api/v2/methods/{method_id}/sub-options` | List / create sub-options |
| PUT/DELETE | `/api/v2/sub-options/{id}` | Update / delete sub-option |

Pydantic schemas: [`api/schemas_v2.py`](../api/schemas_v2.py). Router: [`api/routes/v2_payment.py`](../api/routes/v2_payment.py).

### Data-entry workflow

1. Draft per-club config (methods, tiers, variants, copy, Stripe) — e.g. from ChatGPT prompts using CSV exports in `local/backups/` as human reference only.
2. Enter data in dashboard **Deposit Methods** / **Cashout Methods** or call `/api/v2` directly. Crypto methods store player copy on **sub-options**; non-sub-option methods store copy on **tier variants** (≥ 1 per tier), not on tier `response_*`.
3. Save and reload to validate structure (Details + Amount tiers tabs).

## Constraints summary

| Constraint | Table |
|------------|--------|
| `uq_club_command` | `custom_commands` — unique `(club_id, command_name)` |
| `uq_player_details_gg_player_club` | `player_details` — unique `(gg_player_id, club_id)` |
| `uq_referral_links_club_chat` | `referral_links` — unique `(club_id, referrer_chat_id)` |
| `uq_referral_links_club_player` | `referral_links` — unique `(club_id, referrer_gg_player_id)` |
| `uq_referral_attr_club_clicker` | `referral_attributions` — unique `(club_id, clicker_telegram_user_id)` |
| Unique | `clubs.telegram_user_id`, `club_linked_accounts.telegram_user_id` |

Foreign keys generally use **ON DELETE CASCADE** from `clubs` so child rows disappear if a club is deleted.

---

## Schema migrations (Alembic)

Schema changes are tracked with [Alembic](https://alembic.sqlalchemy.org/) in [`migrations/`](../migrations/). Each database records its revision in `alembic_version`.

| Revision | What it does |
|----------|--------------|
| `0001_baseline` | Prod schema as of 2026-09-23; replaces the old root `migrate_*.py` scripts. Prod was stamped at this revision, not upgraded. |
| `0002_missing_indexes` | Indexes the old scripts defined but prod never received (`player_activities`, `bonus_records`, `issue_report_attachments`). |
| `0003_bypass_chat_id_not_null` | Deletes pre-per-group `cooldown_bypasses` rows (`chat_id IS NULL`) and sets `chat_id NOT NULL`. |
| `0004_drop_legacy_tables` | Drops the v1 `payment_*` / `method_variants` tables, the old `main.py` bot tables (`group_club`, `user_commands`) and the unused `glide_audit_lines`. |

**How migrations run**

- The Heroku release phase ([`scripts/heroku_release.py`](../scripts/heroku_release.py)) runs `alembic upgrade head` after the import smoke. A failure aborts the deploy; the previous release keeps serving.
- The API, bot, cashier and notification processes refuse to boot unless the database is at head ([`db/schema_guard.py`](../db/schema_guard.py)). Nothing calls `create_all` at startup; unit tests still use it on SQLite.
- Locally: `DATABASE_URL=... alembic upgrade head`. Inspect with `alembic current` and `alembic history`.

**Adding a schema change**

1. Update [`db/models.py`](../db/models.py).
2. `alembic revision -m "short description" --rev-id 0005_short_name` (revision ids must fit `alembic_version`: at most 32 characters).
3. Write `upgrade()` with [`migrations/helpers.py`](../migrations/helpers.py) (`add_column`, `create_index`, `add_constraint`, `set_not_null`, `drop_*`, `execute_data`, ...), never raw `op.*`. Every helper is a no-op when its target already exists or is already gone, so a revision can be re-run safely. `alembic revision --autogenerate` output is a useful checklist but must be rewritten with the helpers.
4. Leave `downgrade()` raising `NotImplementedError` (forward-only). To undo a change, write a new revision.
5. Run `python scripts/check_migrations.py` (also part of the pre-push hook). It checks revision rules, upgrades a throwaway PostgreSQL 17 database twice and runs `alembic check` so models and migrations cannot drift. Needs `brew install postgresql@17` (or `PG17_BIN`).

**Rules**

- **Compatible with the previous release.** Old dynos keep serving while the release phase migrates, and `heroku rollback` never reverts the database. Use expand/contract: add columns and tables in one deploy; drop what the code no longer uses in a later deploy.
- **Data steps stay small.** A revision may include deterministic SQL tied to its schema change (e.g. fill a column before `SET NOT NULL`). Backfills that call Telegram or Stripe, read CSVs or run long stay as dry-run-by-default scripts in `scripts/`.

**Checking prod**

`DATABASE_URL=<prod> python scripts/check_prod_schema_parity.py` diffs a read-only schema dump of prod against a freshly migrated database (`--revision <rev>` to compare with an older revision).

---

## Audit tables

- `mcp_tool_calls` — append-only log of MCP tool calls (`actor` = token name from `MCP_API_TOKENS`, `tool`, `transport` http|stdio, `is_write`, redacted `args_json`, `outcome` ok|error|refused, `error_message`, `duration_ms`, `created_at`). Written by `mcp_server/audit.py`; see [MCP.md](MCP.md).

## Operational notes

- **Schema changes:** see [Schema migrations (Alembic)](#schema-migrations-alembic).

---

## See also

- [API.md](API.md) — REST surface that edits most of these tables
- [MCP.md](MCP.md) — MCP server for AI clients (reads most of these tables)
- [LINKED_ACCOUNTS.md](LINKED_ACCOUNTS.md) — Linked accounts behavior in detail
