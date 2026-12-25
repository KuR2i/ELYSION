# ELYSION

**ひとりでも、仕事をチームのように進める。**

目標を入力し、仕事を分け、成果物を記録し、別の役割で確認する。ELYSION は、その流れを自分のPCで扱うための MIT ライセンスのオープンソースです。

- まずは [日本語のはじめかた](GET_STARTED_JA.md) へ
- [ダウンロード](https://github.com/KuR2i/ELYSION/releases)
- [不具合報告](https://github.com/KuR2i/ELYSION/issues)

**現在は実験的なプレビューです。** Python 3.10 以上を使うコマンドライン版です。オフラインで仕事の計画・記録・確認を試せます。オフラインのひな形は AI が完成させた成果物ではありません。外部 AI の接続は既定では無効で、接続確認済みの環境は各リリースページに明記します。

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
as credentials or claim unavailable capabilities. The personal ELYSION
role configuration is not bundled.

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

- The experimental stock Codex CLI connection now performs one official read-only included-Plus and no-credit observation before the selected exec job, with an owner-configurable remaining reserve (default 10%). This uses the same pinned CLI and owner-controlled home, retains explicit opt-in and does not add a post-turn usage query. No private auth state is saved by ELYSION. The official stock Codex CLI 0.179.0 route passed a limited live business workflow and independent review. See the verification history in PROVIDERS.md.

- `knowledge init` creates a local Markdown vault. Use the knowledge commands to manage structured records. `work ... --offline-draft --knowledge-query <text>` attaches up to three current, role-scoped evidence excerpts with an untrusted label; it does not verify originals or grant authority.
- REBOOT records an independently committed review automatically in `experience`; `--learn` remains a compatibility option. This is separate from the committed review; failed learning readback does not undo or rerun a review. Experience is evidence for proposals, not automatic permission or skill activation. On a new offline draft, `--experience-key <prior-key>` can attach a recorded, verified matching-scope outcome only when the selected producer was involved in that previous work.
- `connectors --help` lists optional explicit connector actions. Discord support ships in the source package and has no extra runtime dependencies; the packaging selector `discord` adds no dependency. It remains disabled until the operator supplies an explicit local configuration. It is not called by `tick` or by model output. Network is not needed for the core.
- `elysion_dev.providers` exposes an optional owner-configured official CLI adapter to integrators. The core's injectable `provider_work` requires a durable claim before calling it, never resends UNKNOWN, and holds verified in-flight output at STOP until separate local readback after resume. The default CLI remains offline. Experimental explicit opt-in text handoff is available via work KEY --actor ROLE --expected-revision N --provider-turn after the operator completes the separate, isolated provider setup in PROVIDERS.md. It sends the selected job title/context and bounded work metadata to the configured provider; relevant current, role-scoped local knowledge, shared skill guidance and matching audited experience may also be selected unless --no-auto-context is used. No private personal or organizational knowledge is bundled or automatically imported. Result review is still a separate local operation. The provider process may read the permitted environment, home and files available to the caller OS identity; the operator must impose real isolation. STOP does not prove descendant termination. Real usage quotas and Windows descendant containment are not verified. Unverified requests remain held without replay; process exit alone does not prove turn completion. The parser accepts narrowly recognized official pre-turn warnings and rejects ambiguous/in-turn failures; only bounded typed diagnostics are retained, without raw process output or credentials. The limited stock CLI acceptance described above does not establish other providers, platforms, parallel model execution or general interoperability. The adapter uses the operator-selected/pinned runtime locally; owner-attested isolation and configured runtime environment are not an OS sandbox measurement. Installed provider authentication, consumption, and OS isolation are not certified by the fixture. Do not activate a live adapter without validating it on the selected machine. An additional experimental typed Codex v0.179.0 path has completed a credential-free official native loopback fixture with its matching Code Mode host companion, an explicitly selected model, low effort, zero tool declarations and a synthetic response. This is not a successful real model turn or an entitlement/OS isolation guarantee. Use the exact official package, matching companions and an explicitly selected eligible model; see PROVIDERS.md.

### Optional Discord phone control

A separate explicit connector tick can read an owner-only private channel after finite local standing setup. The typed input is `RESEARCHER: PLAN research Check the selected local source` (substitute an explicitly enabled roster role). The request creates at most one local work item. The optional standing status reply contains no raw artifact or chat payload. For reviewed work, inspect `artifact KEY` and `receipt KEY` on the local CLI. No autonomous model send, publishing, or file transfer is implied. See CONNECTORS.md for setup, expiry, failure and no-replay details.

## Optional official Sign in with ChatGPT (experimental, disabled by default)

A separate opt-in foreground command and local protected credential store are under qualification. See SIWC.md for terms, constraints, included-only owner verification and explicit limits. The normal CLI, existing providers and default offline behavior are unchanged. No successful live SIWC model completion is verified. This experimental connection includes bounded response-event parsing and foreground-only session renewal; synthetic qualification is not proof of live interoperability.

## Verification and release boundary

Extract the source ZIP and run `python -m elysion_dev --help` inside it; this path needs no installation, network, external dependencies, or account. Run `python -B -m unittest discover -s tests -v` from this directory. Tests use synthetic local workspaces, fixtures, and no real model or connector transmission. This preview demonstrates a local workflow and a limited verified stock CLI business workflow and independent review, not autonomous production operation, OS-verified sandboxing, general subscription/billing guarantees or verified 24-hour unattended restart. The source package and wheel metadata are prepared under the MIT License (see LICENSE). The release page identifies the exact distributed version and its verified capability boundaries.

The experimental foreground SIWC route may renew an already connected same-account session near access-token expiry after exact local job consent. It does not poll, sign in automatically, or retry an uncertain token exchange. Explicit sign-out and provider disconnection remain available; invalid or revoked sessions require a deliberate new sign-in. Actual renewal and live model completion remain unverified.

The experimental SIWC response projection accepts bounded inert metadata without retaining it, while authoritative identity, status, text, tools, and plan/authority checks remain strict. Live SIWC interoperability remains unverified.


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


## AI接続の対応範囲（Developer 0.1.1a9）

| 接続先 | 現時点の対応 |
| --- | --- |
| 1. OpenAI Codex CLI | 公式stock CLI 0.179.0、対応条件を満たすアカウントで限定実業務・独立確認を実証（ChatGPT Plusなど製品要件は PROVIDERS.md）。別のtyped app-server経路は実モデル未確認。 |
| 2. OpenAI API（API key直接） | 専用/直接アダプター未実装。API従量課金は上記Plus経路と別。SIWC foregroundも実モデル未確認。 |
| 3. Google Gemini API | 専用/直接アダプター未実装。 |
| 4. Google Gemini CLI | 専用アダプター未実装。 |
| 5. Anthropic Claude API | 専用/直接アダプター未実装。 |
| 6. Anthropic Claude Code | 専用アダプター未実装。 |
| 7. Ollama | 専用/直接アダプター未実装。 |
| 8. LM Studio | 専用/直接アダプター未実装。 |
| 9. その他OpenAI互換API等 | 専用/直接アダプター未実装。任意base URLの汎用API接続なし。 |

Hermes CLIには利用者が明示的にprovider/modelを指定する一般的な接続枠がありますが、実インストール版の公式設定・実効ツールスキーマと模擬受領を確認済みですが、個別のモデル/サービス互換性・認証・料金は未実証です。auto/customや任意base URL接続を提供するものではありません。実装済みアダプター・設定条件の詳細は PROVIDERS.md を参照してください。

実業務受入では、単一の公式stockモデル経路を複数の役割（4役）で利用しました。BLOOMの現行実行は1つのprovider instance、実効モデルレーン1です。設定時の手動provider/model選択と、役割別のモデルを自動選択・切替する機能は別であり、後者は未実装です。

### 外部サービスは任意

Python 3.10以上の通常オフライン起動とローカル知識・スキル・経験管理に、Discord、Notion、Google Drive、AIサービスのアカウントや外部設定は不要です。明示的に選んだprovider/connectorの必要設定が無ければその操作のみ拒否し、無設定のオフライン利用は可能です。外部AI CLIは利用者が個別導入・設定します。Notionの任意一ページ読取は実認証未確認、Google Driveのlive接続は未実装ですが、所有者が明示した外部エクスポートsnapshotをローカルへ取り込めます。任意SIWCライブラリは同梱せず、別ライセンスです（SIWC.md）。AI・外部サービスの料金や利用枠を保証しません。

### Hermes compatibility

Optional Hermes v1.0.6 CLI flags and official profile tool-schema resolution were checked without inference for empty and explicit tool selection. ELYSION remains text-only and does not authorize those tools. The stock Codex verification scope is documented in PROVIDERS.md; Hermes model/authentication/billing and individual providers remain unverified. See PROVIDERS.md for the optional isolated profile. No Hermes, Discord, Notion or external service is required for default offline use.

Auxiliary free-only restricts an OpenRouter fallback lane only; it is not a guarantee of zero auxiliary requests or charges. Model execution and costs require the operator to choose the approved account/route.
