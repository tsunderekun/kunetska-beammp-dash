**English** | [Русский](../notifications.md)

# Notifications

The dashboard sends events to Generic JSON, Discord and Telegram at the same time. Targets are enabled independently and share one language and proxy. Settings live at System → Notifications and are available to `admin` only. A local relay is not needed for Discord or Telegram.

Single-mode settings are read as the `targets` schema: only the previous target is enabled, the other fields are kept. The next save writes the new format. New installations have all targets disabled.

The settings file is `dashboard/data/notify.json`. It sits in the gitignored `data/` directory and is never committed. Webhook URLs, bot tokens, HMAC secrets and proxy passwords are masked in the API and the UI and are not written to logs.

Languages: English (default), Russian, German, Spanish, Brazilian Portuguese, French, Polish. Titles, field labels, standings, reasons, incident kinds, detail templates and size/time units are translated. Player names, car names, mod names and unknown markers stay as data.

## Events and titles

Every event has a short title with an importance emoji: `🏁 Race finished — Sprint`, `🟢 Server started`, `❌ Backup failed`. The human body goes to `text` (Discord `description`), short pairs go to `fields`.

| Event | Default | Severity | Color | Title example |
|---|---|---|---|---|
| `server.start` | on | success | `#30A46C` | `🟢 Server started` |
| `server.stop` | on | muted | `#6B7280` | `🔴 Server stopped` |
| `server.restart` | on | info | `#3E63DD` | `🔄 Server restarted` |
| `server.crash` | on | critical | `#E5484D` | `💥 Server crashed` |
| `player.join`, `player.leave` | off | info / muted | `#3E63DD` / `#6B7280` | `👋 Player joined — Ann` |
| `player.digest` | on | info | `#3E63DD` | `👥 Player activity · 5 min` |
| `player.kick`, `player.mute` | off | warning | `#F5A524` | `🚪 Player kicked — Ann` |
| `player.ban` | off | critical | `#E5484D` | `⛔ Player banned — Ann` |
| `player.unban`, `player.unmute` | off | success | `#30A46C` | `✅ Player unbanned — Ann` |
| `race.start` | on | info | `#3E63DD` | `🏁 Race started — Sprint` |
| `race.finish` | on | gold | `#F2B632` | `🏁 Race finished — Sprint` |
| `backup` | off | success / critical | `#30A46C` / `#E5484D` | `💾 Backup created` |
| `incident` | off | warning / critical | `#F5A524` / `#E5484D` | `✂️ Track cut — Ann` |
| `test` | button | info | `#3E63DD` | `🔔 Notification test` |

Crashes are deduplicated for 10 minutes. The "Suppressed crashes" field appears in the next message only when crashes were suppressed between shows.

Player joins and leaves are buffered for 5 minutes by default and sent as one `player.digest`. Its lines look like `Joined (2): Ann, Bob`, `Left (1): Carl`, `Online now: 4/16`. The player count is omitted when online is unknown. Setting the digest to `0` sends each event immediately.

### Race

`race.start` is built from `race_start`, `race.finish` from `race_end`. The panel remembers `track`, `format`, `car`, `stage` and `participants` from the start and adds them to the finish. If the panel restarts between the events, the pair does not form: the finish arrives with standings and reason only.

For `heat_final` the qualifying heat (`stage: "heat"`) sends no notifications. For the final and a single race, the stage (`final`, `race`) is appended to the track label and translated with it.

Race title: `🏁 Race started — <format>` or `🏁 Race finished — <format>`. The format is in the title, so there is no separate `Format` field. The winner is not repeated as a field: first place is visible in the standings.

| Field | Start | Finish | Contents |
|---|---|---|---|
| Track | yes | yes | human-readable track marker |
| Car | yes | yes | `car`; an empty value is omitted |
| Participants | yes | yes | names joined with commas, long lists end with `… and N more` |
| Standings | no | yes | `text`: top 10 by place |
| Reason | no | yes | `all_finished`, `timeout`, `stopped`, `finished` |

Formats: `sprint` → "Sprint", `rally` → "Rally", `drag` → "Drag", `derby` → "Derby", `ring` → "Ring", `heat_final` → "Heat final". An unknown code stays as is.

Standings follow the place: `🥇`, `🥈`, `🥉`, then `4.`, `5.`. A winner line looks like `🥇 Ann · 1:42.3 · +2 s · 11 pts`. Penalty and score appear only when non-zero. A disqualified player shows `DSQ` instead of a time, a non-finisher without a place shows `DNF`. With more than ten participants the last line is `… and N more`. Time is `m:ss.s` or `s.s`.

### Track and finish

The real map name is unknown to the server: BeamMP does not pass the client map to the server. The client sends a marker with the finish point. The panel translates known markers into all seven languages:

- `вручную` / `manual` / `manual finish` → "finish set manually";
- `случайная дорога (~1200м)` → "random road (~1200 m)";
- `место: Мост (~300м)` → "place: Мост (~300 m)";
- the stage suffix `· отбор` / `· финал` / `· заезд` → translated stage.

A saved point with its own marker stays as is. Race history keeps the original marker; the translation affects notifications only.

### Moderation

The title holds the action and the player name. Fields: "Reason", duration and "By". Empty fields are omitted. Duration comes from `minutes` and `until`: "Permanent", "2 h", "2 h · until 22.12 14:30 UTC", "45 min". If only `until` is known, the "Until" field shows the date.

### Backup

A successful backup is `💾 Backup created`, a failure is `❌ Backup failed` with the critical color. Fields: type ("Automatic" or "Manual"), file name, size in B/KB/MB/GB and error. The file name and error text are marked `code: true`.

### Incidents

The title is the incident kind and player name: contact, reset/repair, track cut, car pull (Ctrl), disqualification. Details from the journal are translated by known Lua templates:

- `checkpoint 3/10`, `vehicle reset/repair`, `finish timeout`;
- `collision penalty +10 sec`, `derby contact at 60 km/h`, `nodegrabber drag 4.2m`;
- `route jump -120m`, `sector too fast 300m in 2s`, `offroute shortcut`;
- `cut disqualification`, `cut limit exceeded`, `reset limit exceeded`;
- `nodegrabber drag disqualification`, `nodegrabber drag limit exceeded`;
- `collision disqualification`, `vehicle reset disqualification`, `vehicle edit disqualification`;
- `repair before first checkpoint`, `player DNF`, `DNF: engine` (codes `engine`, `driveshaft`, `powertrain`, `unknown` are translated), `administrator disqualification`, `client telemetry timeout`.

An unknown detail stays as is. If the event has `other_name`, the "Other player" field is shown. The watcher adds race context from `races[race_id]`: "Format" and "Track" fields. `race_id` itself is not shown. A `dq` incident gets the critical color, the rest get warning.

## Fields and Generic JSON

Every event produces `{title, text, fields, color}`. A field is `{name, value, inline}`, and technical values (version, file name, error) add `"code": true`. `inline: true` is for short pairs, `inline: false` for long lists such as participants and errors.

Generic JSON sends:

```json
{
  "event": "race.finish",
  "timestamp": "2026-12-11T01:45:04+00:00",
  "server": {"name": "Kunetska", "version": "1.5.5"},
  "title": "🏁 Race finished — Sprint",
  "text": "🥇 Alice · 1:42.3 · +2 s · 11 pts\n🥈 Bob · 1:44.8\n• Carol · DNF",
  "fields": [
    {"name": "Track", "value": "finish set manually", "inline": true},
    {"name": "Car", "value": "Gavril D-Series", "inline": true},
    {"name": "Reason", "value": "All finished", "inline": true},
    {"name": "Participants", "value": "Alice, Bob, Carol", "inline": false}
  ],
  "color": 15906354,
  "data": {}
}
```

With an HMAC secret the request also carries `X-Kunetska-Signature: sha256=<hex>` and `X-Kunetska-Event`. Your own relay can forward the object or store it.

## Discord

Create an incoming webhook in Channel Settings → Integrations → Webhooks and paste the URL. The panel sends `username`, one embed and `allowed_mentions: {"parse": []}` so names and reasons cannot ping `@everyone`. Optional: avatar URL and thread ID.

The embed has `title`, `description` (event body), `color`, up to 25 `fields` with `inline`, a `footer` with the server name and an ISO `timestamp`. Discord ignores the `code` flag: file names and errors are sent as plain field text. Long values such as the participant list use `inline: false`.

Discord limits: `content` 2000 characters, embed `title` 256, `description` 4096, up to 25 fields, field name 256, field value 1024, footer 2048, and 6000 characters across all embeds of one message. The panel truncates the fields it controls.

The test button uses `?wait=true` to get the created message and the real error. Normal events use `wait=false`. A 401/403/404 stops delivery; a 429 waits for `retry_after`. Discord is blocked in some countries, so use the proxy setting.

## Telegram

Create a bot with [@BotFather](https://t.me/BotFather), copy the token, add the bot to the chat and send it a message. Read `chat_id` from `getUpdates`: a private chat has a positive id, a group a negative one.

The message format is selected in settings: `HTML` (default), `MarkdownV2` or plain text. The title is bold, followed by the body and `Label: value` lines. The `<code>` tag and backticks are used only for fields with `code: true` — file name, version, error text; other values stay plain.

HTML:

```json
{
  "chat_id": "-1001234567890",
  "text": "<b>🏁 Race finished — Sprint</b>\n🥇 Alice · 1:42.3 · +2 s\n🥈 Bob · 1:44.8\n• Carol · DNF\nTrack: finish set manually\nReason: All finished",
  "parse_mode": "HTML",
  "disable_notification": false,
  "link_preview_options": {"is_disabled": true}
}
```

MarkdownV2 escapes `_ * [ ] ( ) ~ ` > # + - = | { } . !` and `\` in regular text, and the backtick and `\` inside `code`. The title is wrapped in `*...*`.

HTML escapes `<`, `>`, `&`. In plain-text mode the request has no `parse_mode` key and no markup.

Length is counted in UTF-16 code units after escaping. The budget is 3900 against Telegram's 4096 limit: emoji take two units and escaping adds characters. Text is cut by lines and spaces before escaping, never inside tags or entities. When lines do not fit, the rest is folded into `… and N more` (Russian `… и ещё N`), and an oversized first line is cut with `…`.

If Telegram answers HTTP 400 (or `ok: false` with `error_code: 400`) to `sendMessage`, the panel retries once as plain text without `parse_mode`. If the second attempt is also 400, that is a terminal error for Telegram and no further retries happen. 401/403/404 (bad token or chat) are terminal too, 429 waits for `retry_after`, 5xx and timeouts retry with backoff. Incoming commands are not supported: `setWebhook` needs a public HTTPS endpoint and long polling is a separate task.

## Proxy

The proxy field accepts:

- `http://host:port` and `https://host:port` — through `urllib`;
- `socks5://host:port` — DNS resolved locally;
- `socks5h://host:port` — DNS sent to the proxy, which is what you want when `api.telegram.org` or `discord.com` is blocked locally.

Credentials go in the URL: `socks5h://user:pass@host:port`. The panel does not use an external SDK; SOCKS5, RFC 1929 auth and TLS with SNI are implemented with the Python standard library. The proxy URL is masked after saving; leave the field blank to keep the current value.

## Delivery

The queue is bounded to 500 events. One worker sends at a time, with `min_interval` between requests. Temporary failures (429, 5xx, timeouts) are retried with backoff; 400/401/403/404 are terminal for that target. For Telegram a 400 first gets one plain-text retry. The card shows event-level status and health for each enabled target.

Queued events are also written to `dashboard/data/notify_spool.ndjson`. Successful and terminal targets are recorded separately; after restart only the remaining targets are retried if the event is still enabled. After four failed attempts an event remains in the spool until restart. Delivery is at-least-once: a crash between a send and recording it can duplicate a message.

The test button sends a localized test message to each enabled target and shows separate results. It uses the same proxy and payload builder as normal events.

## Security

- The settings file is not committed and is owned by the dashboard user.
- URLs, tokens and proxy passwords are masked in the API and UI; they are never logged.
- A Discord webhook URL and a Telegram bot token are bearer secrets: anyone with them can post to the channel or the bot. Rotate them if they leaked.
- The bot token from a chat or a screenshot should be revoked in @BotFather and replaced.
