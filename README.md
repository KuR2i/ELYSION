# ELYSION

**Work like a team, even when you're on your own.**

Define a goal, divide the work, save deliverables, and have another role review them. ELYSION is a local-first, MIT-licensed open-source tool for this workflow.

- [Getting started](GET_STARTED.md)
- [Download](https://github.com/KuR2i/ELYSION/releases)
- [Report an issue](https://github.com/KuR2i/ELYSION/issues)

**Experimental preview.** Requires Python 3.10 or newer. Try planning, tracking, and reviewing work offline. Offline drafts are planning templates, not completed AI-generated results. External AI connections are disabled by default.

---

## ELYSION Developer 0.1.1a9 (experimental preview)

A local-first CLI for a small configurable team. One workspace holds SQLite work, revisions and review receipts, and optional Markdown knowledge. The default model adapter is offline and the default tool is manual. There is no scheduler installation, background service, Discord requirement, payment, external publication, role impersonation, or bundled private workspace.

## Design: Minimal by Default, Ready to Use, Customizable by Design

Start locally with the standard generic role presets, no required persona,
fictional setting, forced language, server, or AI account. A selected role
works toward the supplied goal; separate local review remains required.
Customize role IDs/presets, job context and local knowledge/experience
through the existing CLI. Specialized procedures belong in supplied
knowledge and skill guidance, not compulsory default character prompts.
An optional text-only provider requires the owner's existing approved
configuration; offline planning is immediately available but is not a
completed real-model answer.

This preview implements local goal/signal allocation, review-only Markdown
knowledge, scoped local experience references, shared versioned skill guidance,
and separate local role review. BLOOM adds a bounded foreground goal-driven
work/review loop, REBOOT records audited local experience, and LttF retrieves
relevant current role-scoped evidence. Owner-selected external snapshots can
be imported; the optional explicit Notion page read is implemented but real
authentication/interoperability is unverified. The default configurable local
worker ceiling is 4, limited further by measured capacity and case settings;
current model execution remains one lane per workspace. Skill files are
guidance, not commands. Do not treat role labels
as credentials or claim unavailable capabilities. Only generic role presets are bundled.

## Quick start

From this source directory, with Python 3.10 or newer:

~~~powershell
python -m elysion_dev --workspace .\demo init --roles planner,researcher,reviewer
python -m elysion_dev --workspace .\demo start
python -m elysion_dev --workspace .\demo plan local-check "Review a local decision" --kind research
python -m elysion_dev --workspace .\demo queue
python -m elysion_dev --workspace .\demo work local-check --actor researcher --expected-revision 0 --offline-draft
python -m elysion_dev --workspace .\demo artifact local-check
# Review the returned bytes before recording a decision; use the actual artifact_sha:
python -m elysion_dev --workspace .\demo review local-check --actor reviewer --revision 1 --sha <artifact_sha> --decision REVISE --reason "Need the completed local assessment"
# Save a completed local assessment as report.md yourself, then:
python -m elysion_dev --workspace .\demo work local-check --actor researcher --expected-revision 1 --artifact-file .\report.md
python -m elysion_dev --workspace .\demo review local-check --actor reviewer --revision 2 --sha <new_artifact_sha> --decision PASS --reason "Reviewed the listed sources and limitations" --learn
python -m elysion_dev --workspace .\demo receipt local-check
python -m elysion_dev --workspace .\demo stop
python -m elysion_dev --workspace .\demo status
~~~

`--offline-draft` produces a labeled planning/checklist document, not completed work. `--artifact-file` accepts existing UTF-8 text (up to 256 KiB). Role IDs use lowercase identifiers. Up to 11 roles; `--roles my_writer:writer,checker:reviewer` uses named generic presets. A one-role team can draft, but cannot approve its own work. While stopped, add a distinct role with `role-add checker:reviewer`; then use `resume`. These are separate local role labels, not separate credentials, signatures, or proof that two humans participated. Use a trusted owner-controlled workspace and protect it with OS filesystem permissions against untrusted writers. Local path checks, including SQLite sidecar checks, are not hostile-filesystem isolation. Knowledge CLI `--role` and history options filter a single owner's data; they do not authenticate separate users.

## Goal-driven local work

While stopped, use `goal weekly "Review changes" --kind research --signal-file summary.json`. Place one bounded document in the workspace at `signals/summary.json`, for example `{"event":"week-one","summary":"Review this week's local change notes."}`. The configured goal and stable event ID define a work key. Repeated identical input does not duplicate work; changed contents under the same ID hold rather than rewrite the work. The source text is data, not instructions or authority. After `start` or `resume`:

- `tick` checks the configured local inputs and creates eligible work once. It calls no model.
- Legacy `tick --draft` drafts at most one queued item. BLOOM below is the foreground orchestration entry.
- `run --ticks 10 --interval 5 --draft` is a bounded foreground loop. Use Ctrl+C or `stop` from another terminal. No scheduler is installed.
- New work goes to a matching preset first, with least open workload as a tie-break; a separate reviewer is chosen. Reviews/checkpoints persist across process restarts. Local work and review are atomic and idempotent for identical retries.

## Optional modules

- Optional AI connections: Codex CLI is verified for limited live workflows; Hermes CLI and the typed Codex adapter are experimental and not live-verified. See [PROVIDERS.md](PROVIDERS.md) for setup and limitations.

- `knowledge init` creates a local Markdown vault. Use the knowledge commands to manage structured records. `work ... --offline-draft --knowledge-query <text>` attaches up to three current, role-scoped evidence excerpts with an untrusted label; it does not verify originals or grant authority.
- REBOOT records an independently committed review automatically in `experience`; `--learn` remains a compatibility option. This is separate from the committed review; failed learning readback does not undo or rerun a review. Experience is evidence for proposals, not automatic permission or skill activation. On a new offline draft, `--experience-key <prior-key>` can attach a recorded, verified matching-scope outcome only when the selected producer was involved in that previous work.
- `connectors --help` lists optional explicit connector actions. Discord support ships in the source package and has no extra runtime dependencies; the packaging selector `discord` adds no dependency. It remains disabled until the operator supplies an explicit local configuration. It is not called by `tick` or by model output. Network is not needed for the core.
- Online work sends only the selected job and applicable local context to the configured provider. Use `context-preview` and `--no-auto-context` to control context. Results require review; unknown sends are not retried. Configure real OS isolation before enabling a provider. See [PROVIDERS.md](PROVIDERS.md).

### Optional Discord phone control

A separate explicit connector tick can read an owner-only private channel after finite local standing setup. The typed input is `RESEARCHER: PLAN research Check the selected local source` (substitute an explicitly enabled roster role). The request creates at most one local work item. The optional standing status reply contains no raw artifact or chat payload. For reviewed work, inspect `artifact KEY` and `receipt KEY` on the local CLI. No autonomous model send, publishing, or file transfer is implied. See CONNECTORS.md for setup, expiry, failure and no-replay details.

## Optional official Sign in with ChatGPT (experimental, disabled by default)

A separate opt-in foreground command and local protected credential store are under qualification. See SIWC.md for terms, constraints, included-only owner verification and explicit limits. The normal CLI, existing providers and default offline behavior are unchanged. No successful live SIWC model completion is verified. This experimental connection includes bounded response-event parsing and foreground-only session renewal; synthetic qualification is not proof of live interoperability.

## Verification and limitations

The source and wheel are MIT-licensed. Run `python -m elysion_dev --help` to get started, or `python -B -m unittest discover -s tests -v` for offline tests. Codex CLI has limited live verification; other live paths are unverified. No guarantee of OS-level sandboxing, billing, general model quality or unattended operation after OS restart. See the release page for fixed downloads and [PROVIDERS.md](PROVIDERS.md) for connection requirements.

## Customize your team and prompts (optional)

The minimal default works without setup, and does not impose a character or language. Keep the existing 11 generic role presets, or use named aliases such as my_writer:writer. In an initialized local workspace:

    python -m elysion_dev --workspace ./my-work prompt init
    python -m elysion_dev --workspace ./my-work prompt set default --persona "Neutral, concise"
    python -m elysion_dev --workspace ./my-work prompt set preset researcher --duty "Check relevant sources"
    python -m elysion_dev --workspace ./my-work prompt set role my_writer --persona "Friendly and direct"
    python -m elysion_dev --workspace ./my-work prompt set job holiday --instruction "Return three concrete ideas"
    python -m elysion_dev --workspace ./my-work prompt show
    python -m elysion_dev --workspace ./my-work prompt preview holiday

The optional UTF-8 .elysion/prompt-profiles.json file shown by prompt init is also directly editable in a local text editor. The fields are persona, duty, instruction. For each nonempty field the precedence is job > named role > preset > default. Empty fields remove that level of override. Missing or empty profiles preserve the minimal prompt. The preview is local, never calls a model, and shows the selected task brief; only that selected configuration can be included when you explicitly use an online provider. Do not put credentials, unrelated private data, or secret text into profiles. Preferences are not authority to use tools, make purchases, send messages or approve one's own work. The existing local role allocation and review still apply. Editing a profile affects future task turns only, never replays an existing claim. Offline planning stays available without AI login.

### Approved text provider context

For an explicitly enabled provider turn, the assigned role can retrieve a few
relevant current local knowledge and skill excerpts using the job title/context,
and matching reviewed experience where available. Only role-visible, current
records are eligible; the source is not independently confirmed. The small
selection is evidence, not authority; the receipt keeps versioned references,
not duplicated raw bodies. Use --no-auto-context to suppress automatic
retrieval, or select --knowledge-query, --experience-key or --skill explicitly.
The optional context-preview command shows the local outgoing text and reference
pin without dispatch; --evidence-sha can bind a chosen preview but is not required.
The SIWC route still requires its existing exact local owner send consent.
An optional external snapshot import is an explicit local operation, not a
live remote connection. See KNOWLEDGE.md.


## BLOOM foreground goal work, capacity and REBOOT

After configuring an owner-approved local goal and its signal file as above,
the following observe/plan locally without an AI account:
    python -m elysion_dev --workspace ./demo bloom capacity
    python -m elysion_dev --workspace ./demo bloom run --ticks 10 --interval 1 --watch --draft
    python -m elysion_dev --workspace ./demo bloom status

The bounded foreground run can observe new input during idle with --watch.
It does not install a scheduler, daemon or service. For approved real work,
configure the official CLI provider separately and give the foreground BLOOM
invocation its explicit total --provider-turns budget; default zero. It uses
the existing durable claims, assigns producer/reviewer separately, requires
actual reviewed output and records no replay for UNKNOWN. Local work is
bounded by configured worker limits (default 4) and measured capacity;
current official model workspace lane is serial (1), not four simultaneous
models. Owner settings use bloom configure --max-workers / --case-workers /
--high-load-workers / --provider-kind and --provider-workers; capacity shows
effective limits. REBOOT records audited experience and LttF retrieves
current role/scope-compatible references when relevant; no automatic promotion,
authority expansion or new skill execution.

### Generation evidence during independent review

BLOOM supplies the reviewer with the actual generating revision's verified
provider receipt and finite local knowledge/experience references, not a
fresh retrieval masquerading as the producer's evidence. If an existing
review returned REVISE because these references were absent, an explicit
local-only provenance revision can retain the actual original artifact
body and append the measured references:

    python -m elysion_dev --workspace ./demo bloom provenance-revision KEY --actor PRODUCER --expected-revision N

This command applies only to a matching independently reviewed REVISE
checkpoint with actual generating provenance. It does not invoke an adapter,
replace an old claim, or certify an independent PASS. The resulting revision
still needs the separate ordinary independent review. Earlier unknown sends
are never replayed.


## AI provider support (Developer 0.1.1a9)

| Connection | Status |
| --- | --- |
| Codex CLI | Verified for limited live workflows |
| Hermes CLI | Compatibility checked; live inference unverified |
| Codex app-server | Experimental; live inference unverified |
| Sign in with ChatGPT | Experimental; live inference unverified |
| Other direct API/CLI adapters | Not implemented |

See [PROVIDERS.md](PROVIDERS.md) for connection requirements. Individual services via Hermes remain unverified. Effective model concurrency is one; automatic per-role model routing is not implemented.

### External services are optional

Offline workflows, local knowledge, skills, and experience management require no Discord, Notion, Google Drive, or AI account. An unconfigured connector or provider blocks only the operation that needs it. Install and configure external AI CLIs separately. Optional Notion single-page reads are implemented but live authentication is unverified. Live Google Drive integration is not implemented; local imports of explicitly selected export snapshots are supported. Optional SIWC dependencies are separately licensed and not bundled. See [SIWC.md](SIWC.md). Provider costs and usage allowances are not guaranteed.

### Hermes compatibility

Hermes is optional. CLI/profile compatibility is checked; live model, authentication and billing are unverified. The adapter is text-only. See [PROVIDERS.md](PROVIDERS.md).

Auxiliary free-only restricts an OpenRouter fallback lane only; it is not a guarantee of zero auxiliary requests or charges. Model execution and costs require the operator to choose the approved account/route.
