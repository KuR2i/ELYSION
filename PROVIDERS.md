# Bring your own local model or agent CLI

ELYSION Developer starts with **no provider enabled**. The provider seam is a
single text-turn handoff to an official CLI installed and authenticated separately
by its operator. It is not an authentication manager, tool dispatcher, or
subscription-limit manager. ELYSION never asks for an API key, reads auth-file
contents, installs a CLI, or changes the provider's account.

## Current optional adapters

| Adapter | Invocation | Boundary |
| --- | --- | --- |
| Codex | non-interactive `codex exec --json`, prompt on stdin, read-only sandbox, no approval escalation, ephemeral session, user-config ignored | Requests disabled shell/hooks/web/MCP; parses only completed text-turn events. Not a proof of full tool or network isolation. |
| Codex typed (experimental, version 0.179.0 only) | Opt in with `kind: codex_app_server`, official stdio app-server; ephemeral isolatedDynamicTools with empty tools/environments, explicit text-only instructions and read-only response proof | Checks a bounded visible OpenAI model catalog and pins an exact model in thread start, checks same official Plus account and included allowance twice before a single turn; rejects credit balance, warnings, unknown events, tool/approval requests, mismatches and incomplete shutdown. No fallback. OS isolation still required; actual successful live model turn not yet verified. |
| Hermes | non-interactive `hermes chat --query-file - --oneshot --format stream-json`, explicit model/provider, dedicated official profile, ignore rules | Official empty platform list verified with the Hermes v1.0.6 resolver (zero tool schemas); mock text receipt only, no live inference. Accepts only the terminal text result. |

All require a user-installed, canonical executable with an operator-approved
SHA-256, a bounded workspace, and the operator's explicit isolation assertion.
The adapter does not certify an executable's publisher or its complete dependency
chain. Flags can vary by version; an unsupported flag or malformed response
fails closed, never falls back to a weaker command or a different provider.

**Isolation policy:** use only a separately isolated execution environment with
the specific approved workspace and no unrelated confidential files, connector
credentials, or external-action permissions. Permit the chosen provider's
necessary inference connection only. The configuration value
`owner-attested-isolated-text` represents the operator's assertion that these
conditions have been checked. It is **not** evidence that this application has
measured an OS sandbox. Codex's stock read-only flag limits model-generated
commands but is not a confidentiality or egress proof. Hermes profile selection is not
OS-level isolation. Unexpected tool events are rejected after capture and
might already have had effects if the environment was not contained.

## Example local configuration (illustrative only)

The real local operator must fill in the paths, pin and isolation selection.
Keep this configuration outside untrusted task text and model output.

```json
{
  "enabled": true,
  "kind": "codex",
  "executable": "/absolute/operator-selected/codex",
  "executable_sha256": "<64 lowercase hex characters from the verified executable>",
  "workspace_root": "/absolute/isolated-workspace",
  "isolation_policy": "owner-attested-isolated-text",
  "timeout_seconds": 120,
  "max_output_bytes": 524288
}
```

Windows requires a canonical native `codex.exe` or `hermes.exe`; shell
wrappers such as `.cmd` and `.bat` are not accepted. Resolve symlinks to the
actual approved executable, and review/pin updates before selecting them.
Hermes additionally requires an explicit `model` and configured `provider`
name; automatic/custom provider selection (including the Ollama alias that resolves to custom in v1.0.6) is not supported here. Both Codex adapters accept
an optional explicit model in configuration; for typed qualification, always select
a model explicitly. The typed experimental adapter requires the native official
0.179.0 executable (no JS launcher), its matching same-package companion
executables and resources, pre-authenticated ChatGPT Plus, included allowance
in both windows above the owner-selected reserve (default 10%), no purchased credits, and a separate
empty isolated workspace. It cannot independently attest provider billing or whole-OS/egress containment. There is no arbitrary CLI option or base URL input.

`provider_from_owner_config(None)` returns a disabled provider. The optional
`config_from_env()` reads only explicitly named ELYSION provider setup
variables, disabled unless `ELYSION_PROVIDER_ENABLED=1`:

- `ELYSION_PROVIDER_KIND`, `ELYSION_PROVIDER_EXECUTABLE`,
  `ELYSION_PROVIDER_EXECUTABLE_SHA256`, `ELYSION_PROVIDER_WORKSPACE_ROOT`
- `ELYSION_PROVIDER_ISOLATION_POLICY`, optional `ELYSION_PROVIDER_MODEL`
- For Codex included-plan paths, `ELYSION_PROVIDER_RESERVE_PERCENT` (default 10; owner-selected integer 0-99; not an extra allowance)
- For Hermes, ELYSION_HERMES_PROVIDER and the official HERMES_HOME
  path to a separate owner-controlled profile. Copy
  elysion_dev/hermes-text-profile.example.json (included in source and wheel) to that profile's config.yaml (JSON
  syntax is supported by YAML; the ELYSION preflight accepts this JSON form only, not arbitrary YAML). Configure credentials only via Hermes's
  own supported authentication, not in this non-secret profile file. Do not
  install plugins, configure MCP, hooks, fallbacks, or unrelated credentials
  there. ELYSION checks the text profile's controlling settings before launch;
  it does not read auth files or install Hermes. --ignore-rules preserves
  the profile while suppressing rules and auto-loaded context. An empty
  --toolsets "" is not used because it falls back to defaults; --safe-mode
  would ignore the profile. --source tool selects the documented integration
  source. Hermes v1.0.6 profile resolution confirmed an empty effective tool
  schema and explicit toolset selection without inference. This does not grant
  ELYSION tool-call permission: its current provider route remains text-only.
  One-shot excludes session-title inference; compression is disabled and
  no fallback providers are configured. Auxiliary free-only constrains
  OpenRouter fallback but is not a universal billing guarantee.
  Provider-specific authentication, inference, usage and cost remain
  unverified; permit only the explicitly selected provider's approved
  connection in the existing isolated environment. Do not use paid API
  connections without the operator's authorization.

The stock `codex` exec route now performs one official read-only stdio
`account/rateLimits/read` observation before sending the approved prompt. It
requires ordinary Plus usage eligibility, both official usage windows above
the selected remaining reserve, and no purchased/unlimited credits. No
extra headroom is imposed and no allowance is reserved. It captures one
local environment and uses the same pinned official CLI, cwd and Codex
home with forced ChatGPT/OpenAI selection for the observation and exec.
Use a personally controlled, isolated local Codex home (set CODEX_HOME
before explicit official `codex login` if configuring a separate home).
Do not switch accounts, change CLI/home configuration or run concurrent
sign-in while the selected job runs. This is not an atomic provider-side
account lock, OS sandbox proof or billing guarantee. Account identity is
not saved or sent to ELYSION storage. There is no post-turn quota RPC.
If the pre-send observation fails, no model child is launched. Only a
validated official response showing the configured reserve is exhausted,
with confirmed read-only process shutdown, produces the finite receipt
proof `OFFICIAL_RESERVE_REFUSED` and logical `NOT_SENT_ALLOWANCE` outcome.
Unavailable, invalid or unconfirmed observation remains `HOLD_UNKNOWN`.
The original durable claim and no-replay behavior are retained in both
cases; a new, separately planned job is required for another explicit turn.
This distinct stock exec path is experimental. A limited live stock CLI workflow and independent review passed with Codex 0.179.0 (see verification scope below);
other models, platforms and paths are not thereby verified.

The child inherits only a limited OS path/locale/home-variable allowlist.
Unrelated API keys, cloud/Git tokens and hook-approval settings are not
forwarded. Authentication must already be provided by the official installed
CLI in the isolated environment. No prompt may include credentials or
unapproved personal/business data.

## Contract with the local orchestrator

`provider.run(prompt, cwd=..., request_id=...)` requires a durable pre-existing
caller-owned claim. Never use the adapter as an independent dispatch route and
never replay an ambiguous request or reuse its ID as a new task.

| State | Meaning |
| --- | --- |
| `DISABLED` | No opted-in adapter; nothing launched. |
| `HOLD_LOCAL_CONFIG` | Bounded configuration/path/start preflight failed before a turn was sent. The typed adapter may have launched a startup process and checked allowance, but no turn was admitted. |
| `VERIFIED_OUTPUT` | Successful process exit plus completed, text-only structured turn. **Not** verified facts or execution authority. |
| `HOLD_UNKNOWN_SEND` | Process started but timeout, nonzero exit, output bound, tool event or malformed/incomplete response prevented proof of settlement. Do not retry automatically. |

Receipts preserve request identity, prompt hash, output/stream hash when
available, bounded status and elapsed time. Raw stdout/stderr, auth details and
the prompt do not appear in the receipt. The returned text remains untrusted
and must be reviewed by the orchestrator. The adapter starts one process,
never automatically resubmits a turn or changes providers. The official CLI
itself may have its own documented request/reconnection behavior; a local
process is not an authoritative count of remote requests. Provider usage limits
and billing terms remain in force.

On POSIX a stalled process group is killed; on Windows only direct-child
termination is guaranteed by this adapter. The separate containment boundary
must prevent/enclose descendants. Timeout and stream bounds are local safety
mechanisms, not model quota or provider billing estimates.

## Verification and references

`python -m unittest discover -s tests -p test_providers.py` exercises actual
local Python fake subprocesses, exact stdin handling, strict JSONL termination,
disabled/hash/path/policy refusal, secret environment filtering, timeout,
oversize output and ambiguous tool/nonzero results. No real provider/model is
called by these fixtures.

Verification scope (not a guarantee for every installation): limited live stock
Codex CLI business work and independent review were verified. Unverified
requests are held without automatic replay; process exit alone cannot prove
settlement. General quota enforcement, billing and cross-platform OS
isolation remain unverified. The claim receipt optionally retains bounded typed
adapter state, reason, launch flag, elapsed time, exit code, stream hash and finite
parser branch/event/item categories; opaque fields and raw process data are not
saved, and historic missing reasons cannot be recovered.
The adapter is optional, not a claim that every CLI version has been supported.

Official primary references:

- [Codex CLI reference](https://developers.openai.com/codex/cli/reference)
- [Codex non-interactive mode and JSONL](https://developers.openai.com/codex/noninteractive)
- [Codex configuration schema (official repository)](https://github.com/openai/codex/blob/main/codex-rs/core/config.schema.json)
- [Hermes official CLI reference](https://hermes-agent.nousresearch.com/docs/reference/cli-commands)
- [Hermes official CLI parser](https://github.com/NousResearch/hermes-agent/blob/main/hermes_cli/_parser.py)


## Experimental explicit CLI text handoff

The normal CLI is offline. The operator may opt into exactly one text-only request for an eligible, selected local job with: The stock Codex text-only handoff disables automatic project-instruction document discovery (project_doc_max_bytes=0); this is not a change to the operator's normal coding-project CLI configuration.

    python -m elysion_dev --workspace APPROVED_WORKSPACE work KEY --actor PRODUCER --expected-revision REVISION --provider-turn

This requires explicitly configured ELYSION_PROVIDER_* variables, a selected executable pin and the exact approved isolated workspace. The selected job title/context and bounded work metadata are sent to that provider; do not enter private data or secrets in that job. No private personal or organizational knowledge is bundled or automatically transferred. Approved provider work may include relevant current role-scoped local knowledge, shared skill guidance and matching audited experience. Use --no-auto-context to disable automatic selection, --knowledge-query/--experience-key/--skill for optional selection, or context-preview before sending. The provider may read home, files and permitted environment available to the caller OS identity. The launcher pin does not pin its dependencies, and the isolation assertion is not proof of containment. Use real OS isolation configured separately before enabling this feature. Limited stock CLI work and independent review are described under verification scope above. Windows descendant containment, broad quota/billing guarantees and STOP-related termination are not certified. A verified result held due to STOP may be read back after resume via provider-reconcile KEY --actor PRODUCER --revision REVISION; this never makes a new provider call. UNKNOWN remains held, never automatically retried. A separate reviewer must verify output before PASS.

The additional CLI, diagnostic and strict warning-rejection tests use fake providers only. The stock CLI parser accepts only narrowly recognized official pre-turn warnings when followed by a complete single text turn. Codex warnings can also indicate skipped events, so severity alone cannot establish a complete safe turn. In-turn, fatal, unknown, incomplete and tool events still hold. Finite parser diagnostics help identify rejection classes without retaining raw event content. This is not a diagnosis or proof of resolution of either earlier UNKNOWN. These commands do not add automatic model calls to tick, run, connector intake or independent audit.

## Typed app-server protocol acceptance

The official experimental app-server path is pinned to 0.179.0. Do not enable it on other versions. Its protocol isolation acknowledgment is not OS security proof; independently isolate files, credentials, network and descendants. The adapter records only finite state booleans and digests; account identifiers and raw protocol messages are not saved. Credential-free isolated startup, unsubscribe and clean shutdown have been measured. Synthetic protocol fixtures cover completed turns and negative events; a successful live model turn is not yet established. Unknown notices fail closed. Do not replay held requests.

The typed adapter makes one official `model/list` read before the turn. An explicit owner model must match exactly one visible text-capable, non-specialty catalog item; otherwise the bundled-known v0.179.0 default `gpt-5.5` is selected explicitly only if the current restricted OpenAI catalog also lists it. It is never replaced automatically. This bundled-known fallback is not a compatibility or availability guarantee. For qualification, an operator must explicitly select an eligible visible model from the current account catalog and verify support by the exact installed runtime. Use no automatic substitution. An empty, partial, ambiguous or malformed catalog fails closed, as does a thread response selecting another model. Catalog presence is not proof of runtime metadata provenance, account entitlement or billing. Model metadata fallback warnings are still held (not suppressed). A credential-free loopback fixture demonstrated that a catalog-known model eliminates a synthetic missing-metadata warning; this is not live provider acceptance.


### Qualified offline native package configuration (not a live acceptance)

Use the complete official Codex v0.179.0 distribution; do not copy a lone
binary out of its package. The matching same-package codex-code-mode-host
must be available in the isolated runtime namespace. The official package
archive digest was verified for the synthetic fixture; its signature bundle
was not independently verified. Platform compatibility and actual entitlement
remain unverified.

The typed adapter now pins reasoning effort low when starting the app-server,
requires the same thread acknowledgement and passes low for the single turn.
The exact official native executable and same-package host produced a local
synthetic text completion with an explicitly selected model, exact low at thread/turn/upstream,
zero tool declarations, one static mock response, and clean shutdown. This
was a no-auth local fixture, not a paid or actual model call. Do not assume
this model or any other catalog entry is usable on a real account.

Illustrative PowerShell configuration; replace placeholders with reviewed
local values, leave the adapter disabled until the official runtime, companion
files, account, permitted egress, isolated workspace and current allowance
are independently verified:

    $env:ELYSION_PROVIDER_ENABLED = '0'
    $env:ELYSION_PROVIDER_KIND = 'codex_app_server'
    $env:ELYSION_PROVIDER_EXECUTABLE = '<canonical native executable>'
    $env:ELYSION_PROVIDER_EXECUTABLE_SHA256 = '<verified 64 lowercase hex>'
    $env:ELYSION_PROVIDER_WORKSPACE_ROOT = '<approved absolute workspace>'
    $env:ELYSION_PROVIDER_ISOLATION_POLICY = 'owner-attested-isolated-text'
    $env:ELYSION_PROVIDER_MODEL = '<exact visible, supported, qualified slug>'

After owner approval of the specific task and prerequisites, enable only for
one explicit provider-turn (above); turn it off after the local command.
Catalog presence, the executable hash, low effort, successful local fixture,
and the operator assertion do not guarantee actual entitlement, billing,
sandbox containment or token use. An unknown result is HOLD, never replayed.

Stock Codex 0.179.0 may emit typed nonfatal startup warnings between thread and turn start. The adapter accepts that envelope only when a single complete text-only turn and final answer follow; explicit event loss, goal timeout, in-turn warnings, tool events, fatal/incomplete streams and malformed or duplicate items still hold. Raw warning text is not stored. Unverified requests are not replayed; the limited live stock CLI workflow is described above.

New verified typed receipts retain the actual adapter provider. On
STOP reconciliation, its diagnostic is required and must match the
recorded provider's successful typed projection; route/type/reason
mismatch is refused without dispatch. Historical base-only or unbound
typed receipts retain their original compatibility; historical routes
cannot be reconstructed from missing metadata. This is not tamper-proof
storage or a claim of hostile-filesystem isolation.

The foreground task brief is shared by stock CLI and SIWC consent/send:
assigned role, work kind, requested goal, and supplied local context.
It asks for an actual internal deliverable, evidence, uncertainty and
independent-review handoff, not a compulsory planning checklist. There is
no forced output language or persona. Only supplied context and selected role-scoped local evidence are available
to the model. The approved provider-turn may automatically retrieve relevant
current local knowledge, shared skill guidance and matching audited references;
--no-auto-context disables it. Optional context-preview shows exact text
without dispatch. SIWC still displays/approves its exact outgoing text.
The brief grants no tools, external action, credentials or new authority.

The foreground BLOOM runner uses an explicit total --provider-turns budget
(default zero), existing durable claims and a single official model lane per
workspace. The configurable local work ceiling defaults to 4; this does not
mean four simultaneous active model turns. It performs no external publication,
paid fallback or replay of UNKNOWN claims.
