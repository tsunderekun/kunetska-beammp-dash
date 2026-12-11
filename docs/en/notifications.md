**English** | [Русский](../notifications.md)

# Notifications

The dashboard can send events to Generic JSON, Discord and Telegram at the same time. Targets are enabled independently and share one language and proxy. Settings live at System → Notifications and are available to `admin` only. A local relay is no longer needed for Discord and Telegram.

Old single-mode settings are read as the `targets` schema, with only the previous target enabled and the other fields retained. The next save writes the new format. New installations have all targets disabled.

The settings file is `dashboard/data/notify.json`. It sits in the gitignored `data/` directory and is never committed. Webhook URLs, bot tokens, HMAC secrets and proxy passwords are masked in the API and the UI and are not written to logs.

Notifications are sent in English by default. The card offers English, Russian, German, Spanish, Brazilian Portuguese, French and Polish; event titles and field labels follow the selected language, while player, mod and finish-marker text stays as data.

## Events

Each event can be enabled separately:

- `server.start`, `server.stop`, `server.restart`, `server.crash` — on by default; a crash is deduplicated for 10 minutes, and the next message carries the count of suppressed crashes;
- `player.join`, `player.leave` — off by default; when enabled, a 5-minute digest is used unless you set the digest to `0` for immediate messages. The buffered batch is sent as `player.digest`;
- `race.start`, `race.finish` — on by default; `race.finish` is sent once from `race_end` with the final standings, not once per finisher. The fields are described below;
- `player.kick`, `player.ban`, `player.mute`, `player.unban`, `player.unmute` — off by default; moderation actions from the dashboard with the name, reason, duration and moderator;
- `backup` — off by default; a failed backup is critical, a successful one is a normal message;
- `incident` — off by default; contact, reset, DQ and cut from the incident journal.

The watcher diffs `players.json` in the runtime directory (`Resources/Server/KunetskaEvents/runtime`, falling back to `/tmp/kunetska_players.json`) every 5 seconds. Race and incident events are tailed from `events.ndjson` there; the existing file is skipped on startup.

### Race fields

`race.start` is built from `race_start`, `race.finish` from `race_end`. The panel remembers `track`, `format`, `car`, `stage` and `participants` from the start and adds them to the finish. If the panel restarts between the events, the pair does not form: the finish arrives without the start fields, with only the standings and the reason.

For `heat_final` the qualifying heat (`stage: "heat"`) sends no notifications: Discord and Telegram receive only the final. The final track label keeps the "· финал" suffix.

| Field | Start | Finish | Contents |
|---|---|---|---|
| Format | yes | yes | `format`: `sprint` → “Sprint”, `rally` → “Rally”, `drag` → “Drag”, `derby` → “Derby”; an unknown code stays as is |
| Track | yes | yes | `track` — the finish marker sent by the client, see “Track and finish” |
| Car | yes | yes | `car` — `car_name` or `car_model`; an empty value is omitted |
| Participants | yes | yes | `participants` — an array of `{pid, name}`; the message joins the names with commas |
| Standings | no | yes | `results` from `race_end`: place, name, time, penalty and score |
| Winner | no | yes | the name of the player in place 1 unless they are disqualified |
| Reason | no | yes | `all_finished`, `timeout` and `stopped` are translated |

Standings follow the place: `🥇`, `🥈`, `🥉`, then `4.`, `5.`. A disqualified player shows `DSQ` instead of a time, a player who did not finish and has no place shows `DNF`. Time is formatted as `m:ss.s` or `s.s`, a penalty as `+N s`, derby score as `N pts`.

The winner is the name of the player with `place: 1` who is not `disq`. The reason is translated: `all_finished` → “All finished”, `timeout` → “Timeout”, `stopped` → “Stopped”, `finished` → “Finished”. Underscores become spaces and an unknown code stays as is.

### Track and finish

The real map name is unknown to the server: BeamMP does not pass the client map to the server. The track field carries the marker the client sent with the finish point:

- a manual point (`/setfinish`) — `вручную`; the panel renders “finish set manually”;
- a random point on a road — `случайная дорога (~Nм)` (random road);
- a POI — `место: <name> (~Nм)` (place);
- a saved point — its own marker; if there is none, the field is empty.

The marker is Russian text and stays as data: only the `вручную` marker (and its `manual` / `manual finish` variants) is translated. An English notification may therefore contain the Russian “случайная дорога (~1200м)”; that is not a localization bug.

The finish title joins the format and the track with `·`: “Sprint · finish set manually”. If both are empty, the title stays “Race finished”. Race history keeps the original `вручную` marker; the translation affects notifications only.

## Generic JSON

The panel sends:

```json
{
  "event": "race.finish",
  "timestamp": "2026-12-11T01:45:04+00:00",
  "server": {"name": "Kunetska", "version": "1.1.23"},
  "title": "Sprint · finish set manually",
  "text": "🥇 Alice · 1:42.3\n🥈 Bob · 1:44.8\n3. Carol · DNF",
  "fields": [
    {"name": "Format", "value": "Sprint", "inline": true},
    {"name": "Track", "value": "finish set manually", "inline": true},
    {"name": "Car", "value": "Gavril D-Series", "inline": true},
    {"name": "Winner", "value": "Alice", "inline": true},
    {"name": "Participants", "value": "Alice, Bob, Carol", "inline": true},
    {"name": "Reason", "value": "All finished", "inline": true}
  ],
  "color": 15906354,
  "data": {}
}
```

If an HMAC secret is set, the request also carries `X-Kunetska-Signature: sha256=<hex>` and `X-Kunetska-Event`. This is the mode for your own relay: the relay can forward to another service, format a Telegram message or store the event.

## Discord

Create an incoming webhook in Channel Settings → Integrations → Webhooks and paste the URL. The panel sends `username`, one embed, and `allowed_mentions: {"parse": []}` so player names and ban reasons cannot ping `@everyone`. Optional fields: avatar URL and thread ID.

The embed has a localized `title`, a short `description`, `color`, up to 25 `fields`, a `footer` with the server name and an ISO `timestamp`. Colors follow severity:

| Severity | Hex |
|---|---|
| critical | `#E5484D` |
| warning | `#F5A524` |
| success | `#30A46C` |
| info | `#3E63DD` |
| muted | `#6B7280` |
| race finish | `#F2B632` |

Discord limits: `content` 2000 characters, embed `title` 256, `description` 4096, up to 25 fields, field name 256, field value 1024, footer 2048, and 6000 characters across all embeds of one message. The panel truncates the fields it controls.

The test button uses `?wait=true` to get the created message and the real error. Normal events use `wait=false`. A 401/403/404 stops delivery and surfaces the error; a 429 waits for `retry_after`. Discord is blocked in some countries, so use the proxy setting.

## Telegram

Create a bot with [@BotFather](https://t.me/BotFather), copy the token, add the bot to the chat and send it a message. Read `chat_id` from `getUpdates`: a private chat has a positive id, a group a negative one.

The panel calls `sendMessage` with a bold title and short `key value` lines:

```json
{
  "chat_id": "-1001234567890",
  "text": "<b>Sprint · finish set manually</b>\n🥇 Alice · 1:42.3\n🥈 Bob · 1:44.8\n3. Carol · DNF\nFormat: <code>Sprint</code>\nTrack: <code>finish set manually</code>\nReason: <code>All finished</code>",
  "parse_mode": "HTML",
  "disable_notification": false,
  "link_preview_options": {"is_disabled": true}
}
```

`HTML` is the default and the safest choice: only `<`, `>`, `&` need escaping. `MarkdownV2` is available for underline, spoiler and blockquotes; it escapes `_ * [ ] ( ) ~ ` > # + - = | { } . !` and `\` in every dynamic value, so a stray dot or dash cannot break the message. Plain text is the third option.

Text is capped at 4096 characters after formatting. A 401/403/404 (bad token or chat) stops delivery; a 400 from broken markup is terminal and shown in the card; a 429 waits for `retry_after`. Incoming commands are not supported: `setWebhook` needs a public HTTPS endpoint and long polling is a separate task.

## Proxy

The proxy field accepts:

- `http://host:port` and `https://host:port` — through `urllib`;
- `socks5://host:port` — DNS resolved locally;
- `socks5h://host:port` — DNS sent to the proxy, which is what you want when `api.telegram.org` or `discord.com` is blocked locally.

Credentials go in the URL: `socks5h://user:pass@host:port`. The panel does not use an external SDK; SOCKS5, RFC 1929 auth and TLS with SNI are implemented with the Python standard library. The proxy URL is masked after saving; leave the field blank to keep the current value.

## Delivery

The queue is bounded to 500 events. One worker sends at a time, with `min_interval` between requests. Temporary failures (429, 5xx, timeouts) are retried with backoff; 400/401/403/404 are terminal for that target. The card shows event-level status and health for each enabled target.

Queued events are also written to `dashboard/data/notify_spool.ndjson`. Successful and terminal targets are recorded separately; after restart only the remaining targets are retried if the event is still enabled. After four failed attempts an event remains in the spool until restart. Delivery is at-least-once: a crash between a send and recording it can duplicate a message.

Player join/leave events are buffered for 5 minutes by default and sent as one digest; set the digest to `0` to send each event immediately. Crashes are deduplicated for 10 minutes, and the next message includes the number of suppressed crashes. Race finishes are sent once from `race_end` with the final standings.

The test button sends `Kunetska notification test` to each enabled target and shows separate results. It uses the same proxy and payload builder as normal events.

## Security

- The settings file is not committed and is owned by the dashboard user.
- URLs, tokens and proxy passwords are masked in the API and the UI; they are never logged.
- A Discord webhook URL and a Telegram bot token are bearer secrets: anyone with them can post to the channel or the bot. Rotate them if they leaked.
- The bot token from a chat or a screenshot should be revoked in @BotFather and replaced.
