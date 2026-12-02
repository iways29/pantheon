# Badge bridge for Pantheon

The badge can't run Pantheon's MCP OAuth flow, so it talks to three small HTTP
endpoints on the Pantheon app instead. Each endpoint checks a badge-only bearer
token, which is the badge's `PANTHEON_TOKEN`.

Store only a hash of that token server-side. Give it the narrowest scope:
read the feed, decide held facts, and post events. Revoking it must not touch
any other connection.

## `GET /api/badge/feed`

```json
{
  "facts_total": 128,
  "held": [
    {"id": "uuid", "claim": "text", "source": "agent:Kallu Don", "reason": "why the judge held it"}
  ],
  "agents": [
    {"name": "Kallu Don", "mins_ago": 14}
  ],
  "recent": [
    {"claim": "text", "source": "agent:Claude"}
  ]
}
```

- `held`: the oldest 25, the same set the held-fact cards show.
- `agents`: the connected AIs, most recently active first. The first four
  drive the four case LEDs.
- `mins_ago`: computed server-side, because the badge's clock may not be set.
- Keep the response small, under about 8 KB, because the badge has little RAM.
  Trim each claim to about 300 characters.

## `POST /api/badge/decide`

```json
{"type": "decide", "id": "uuid", "decision": "approve"}
```

`decision` is `"approve"` or `"refuse"`. This must call the same code path as
the Approve and Refuse buttons on the held-fact cards, so the audit trail
records it as "owner, via badge".

## `POST /api/badge/event`

```json
{"type": "event", "kind": "focus", "minutes": 42}
{"type": "event", "kind": "lead", "name": "Ada", "org": "Acme", "link": "https://...", "where": "badge beacon"}
```

Suggested handling:

- **focus:** log it as activity only. Don't put it in the brain, because it's
  personal, not company knowledge.
- **lead:** pass it to the judge as a normal incoming fact, for example "Met Ada
  (Acme) at the GitHub hack event". The judge then decides whether to store it,
  hold it for you, or refuse it.

Return any 2xx status on success. The badge keeps each item queued and
retries it until it gets a 2xx.
