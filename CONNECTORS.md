# Optional Developer connector: Discord (offline by default)

This module is an opt-in CLI boundary, not an agent tool or scheduler. The core
offline company, knowledge and work queues do not invoke it automatically. No
live Discord connection or send is certified by this integrated public preview.
Slack remains unimplemented. The separate explicit read-only Notion page
snapshot adapter is described in KNOWLEDGE.md; real Notion authentication and
interoperability remain unverified.

## Configuration

Save a file such as "discord.json" inside your selected, locally protected
workspace. This example is disabled and uses deliberate non-runnable
placeholders; do not distribute personal IDs or tokens with a project:

    {
      "version": 1,
      "adapter": "discord",
      "enabled": false,
      "allow_read": false,
      "allow_send": false,
      "token_env": "ELYSION_DISCORD_BOT_TOKEN",
      "owner_id": "<your guild owner's numeric ID>",
      "bot_id": "<your bot's numeric ID>",
      "guild_id": "<selected guild numeric ID>",
      "channel_id": "<selected text channel numeric ID>",
      "roles": ["RESEARCHER", "REVIEWER"],
      "not_before_epoch": 0,
      "max_age_seconds": 900
    }

Replace the four placeholders with exact Discord snowflakes and select only
the guild text channel intended for this workflow. Use role identifiers you
have chosen locally; these names do not create Discord users or roles.
The guild owner must be the configured owner; other administrators, DMs and
threads are not supported by this intentionally narrow first adapter.
Set "not_before_epoch" to your intended starting UTC epoch; 0 permits any
message still inside the bounded age window. Age is 60–86400 seconds.

Use a separately authorized Discord bot with only required permissions in the
selected channel (view/read history, message content where applicable, send
only if personally enabled). Set the token in the named environment variable
through your local secret handling; do not put the token in config, terminal
history, input files or source. The module neither saves nor prints it.
The connector confirms the current bot, guild owner and exact text channel
before each actual operation. This is **not** a proof that no other guild
members can view that channel: review its audience and permissions yourself.
Do not transmit confidential data to a destination you have not reviewed.

First validate locally, then explicitly set enabled=true and allow_read=true
only if you intend to access Discord. allow_send remains false unless needed.
From a normal interactive terminal in the repository:

    python -m elysion_dev --workspace ./my-workspace connectors validate --config discord.json
    python -m elysion_dev --workspace ./my-workspace connectors status

Validation and status have no network access, and status does not create a
database if there are no receipts.

## Explicit read

An owner message such as "RESEARCHER: Review this document" is a candidate
input, not permission, a work order, a command or a model prompt. Only exact
owner-authored, unedited, ordinary channel messages with a configured role
prefix are admitted. Bots, webhooks, unresolved references, unknown roles and
normal Discord reply messages are not accepted in this first adapter.

    python -m elysion_dev --workspace ./my-workspace connectors ingest --config discord.json --live

The command uses the official HTTP API, checks identity and the selected
channel, reads at most five pages of twenty, and re-fetches owner candidates
before local admission. If the window cannot be proven complete, it fails
closed rather than silently admitting a partial window. An empty initial
response does not establish that permission or message-content access exists.
Duplicate immutable message receipts return DUPLICATE_READBACK. A changed
message/scope under the same key is refused. Inbound local receipts store
identity, role, time and content digest, not plaintext. Use --show-text only
if you explicitly want the admitted text displayed on the local console.
No queue admission, tool invocation, model call or outbound post follows read.

## Explicit one-shot send

Set allow_send=true only after personally reviewing the destination. Place
the intended text in a workspace-local UTF-8 text file. Choose one stable
request key for each intended message. Preparation is local only:

    python -m elysion_dev --workspace ./my-workspace connectors prepare --config discord.json --role REVIEWER --key example-1 --text-file report.txt

Read the complete preview, exact channel and expiry. The output includes an
intent digest and the phrase bound to its exact body, destination, policy and
five-minute expiry. If you decide to send, paste both returned values into
the following command in an interactive local terminal, using the same file:

    python -m elysion_dev --workspace ./my-workspace connectors send --config discord.json --intent <returned-intent> --text-file report.txt --approve "<returned-approval-phrase>" --live

The adapter checks exact content, scope, state and expiry; requires the local
console; writes SENDING before one POST; disables automatic mention parsing,
link embeds and retries; and verifies the direct response nonce and exact
message readback. If a direct response omits its nonce, authorization expires,
or the post/readback is uncertain, it does not guess success. UNKNOWN/SENDING
blocks additional sends in the workspace, including a repeat key. A verified
duplicate returns a no-replay receipt. Inspect the actual Discord channel and
local status manually before deciding what should happen next. Do not delete
or alter the receipt ledger to work around an uncertain effect. No automatic
reconciliation or fallback is implemented.

Interactive CLI approval is an explicit local user decision, **not** proof
of an OS human identity or cryptographic signing by the guild owner. Never
expose this send command or direct transport object to an autonomous model/tool
executor. The scope configuration and workspace are assumed controlled by
the local operator; SQLite transition guards protect normal application use,
not deliberate database tampering by someone with filesystem write access.

## Data, tests and extension boundary

Local connector receipts live at ".elysion/connectors/receipts.sqlite3".
No source text, token, authentication header, or raw provider response is
stored in the ledger. Scope IDs, role, content digest and send status are
recorded for idempotency; protect the workspace accordingly. Input and output
text files must resolve inside the workspace. No cloud sync or telemetry is
introduced. Incoming data stays untrusted; optional local output is shown
only to the operator. Manual message text is sent to Discord only when the human explicitly invokes the approved send command. The separate opt-in standing route below sends only a fixed audited result receipt.

The Python "ConnectorTransport" Protocol is a narrow future-adapter seam:
confirm exact current scope, bounded pages, exact message readback, one-shot
create. This is not a generic URL fetcher; other platforms need their own
official identity, permission, source and idempotency verification. Only the
Discord API v10 adapter is implemented. No Slack configuration/secret is read.

Offline fixture tests: "python -B tests/test_connectors.py". Tests use mocked
HTTP response dictionaries, synthetic IDs/tokens and scratch local receipts.
They exercise no actual external access, network sends, model or credentials.
No real-user Discord integration, guild privacy, permission setup, network
isolation or sustained automation acceptance is claimed.

Primary technical references, verified during implementation:
- https://docs.discord.com/developers/reference
- https://docs.discord.com/developers/resources/message
  (bounded message history, exact GET, content, nonce, allowed mentions)
- https://docs.discord.com/developers/resources/channel
- https://docs.discord.com/developers/resources/guild
- https://docs.discord.com/developers/resources/user


## Optional phone PLAN intake and audited receipt (disabled by default)

This is a narrow local core integration, not a general remotely controlled
agent. The owner explicitly opts in once for a finite 1–7 day interval on the
exact existing config. Use a dedicated text channel with only the guild owner
and Bot having access. The API readback must show the configured owner, Bot,
guild and channel, the complete guild role list with **no ADMINISTRATOR
permission**, exactly three channel overwrites (everyone VIEW_CHANNEL deny,
owner and Bot member VIEW_CHANNEL allow), no other overwrites. Unknown,
incomplete or different audience is a HOLD. This checks the observed Discord
permission projection; it cannot atomically lock remote ACLs against later
administrative changes. Manual send does not establish this private audience;
review its destination before approval.

With a locally controlled enabled config (read and send selected), in the
workspace's interactive terminal:

```
python -m elysion_dev connectors standing-preview --config connector.json --days 7
python -m elysion_dev connectors standing-enable --config connector.json --issued <issued> --expires <expires> --approve "APPROVE PRIVATE PLAN RESULTS <exact preview suffix>"
python -m elysion_dev start
python -m elysion_dev connectors tick --config connector.json --live
```

The enable step is local, no network; copy the exact displayed dates and phrase
within five minutes. Merely setting allow_send does not grant standing replies.
The approval is recorded once per finite grant. It does not authorize general
sends, provider/model execution, external writes beyond the correlated fixed
receipt, or disclosure of artifact bodies. Stop invoking the tick, disable
the config, or stop the local core to halt work; expiry and any changed config
also block the standing path. No new background scheduler is installed.

From the configured owner account, a normal unedited message like
`RESEARCHER: PLAN research Compare available public approaches` creates one
deterministic local offline draft in the existing core. Only four literal
kinds (research/design/operations/general) are allowed. The DB links the exact
message/channel/scope/content digest to a local job. On further ticks the
same source cannot create a second job. The current core creates an offline
checklist, **not** a model-built research result. Its independent reviewer
uses the existing local review operation. The optional foreground BLOOM
runner can perform separately assigned model production/review only under an
authorized turn budget; this connector itself does not invoke a model or general phone chat. Once an actual exact PASS receipt is present, a subsequent tick verifies
current source, private ACL, local core RUNNING and exact independent artifact
receipt before a single correlated reply. That reply contains the message ID,
local job key, revision, artifact SHA and review receipt SHA only — no title,
document body or user content. The existing durable outbox/nonce/readback is
reused; any ambiguous effect blocks additional sends, with no replay. Every
reply requires the original owner message to still be inside the configured
age window and the standing grant to still be active. Older results remain
local; this is not a permanent background notification queue.

This route has a local actual-core end-to-end test with **mocked Discord only**
(`python -B tests/test_connector_standing.py`). No live Discord setup, actual
phone delivery, OS scheduler, model dispatch or full unattended review has
been demonstrated. Never expose these local approval/transport operations to
untrusted model/tool executors.
