# Optional Sign in with ChatGPT connection (experimental, disabled by default)

ELYSION Developer is free, local-first OSS. The default CLI and existing native
providers are unchanged. This optional experimental connection uses only the official
application-specific open-source OAuth flow, not existing Codex or ChatGPT
credential files, cookies, passwords, API keys or tokens from other integrations.
No automatic model call, account switching, usage pooling, paid fallback, or
background model usage is enabled. Nothing here proves live access or entitlement.

## Privacy and user control before connecting

Review the [Sign in with ChatGPT Terms](https://openai.com/policies/sign-in-with-chatgpt-terms/)
before choosing to connect. This integration is not sponsored or endorsed by
OpenAI. Connect only in a personally controlled, local runtime. The provider
returns account identity and authorized plan-usage tokens through the official
login/consent flow. ELYSION uses the validated account identity and issued
application client ID to keep registrations separate. The protected local
credential record retains the ID token (which may contain basic profile details),
access and renewable tokens, granted scopes, expiry and app-specific identity.
They are not transferred to another provider, your ELYSION workspace, logs,
analytics, support transcripts or source control. Do not put this folder on a
shared, managed, cloud or synced drive or include it in backups sent elsewhere.

Only the selected, explicitly accepted job title/context and bounded work
metadata is sent to OpenAI for the single text turn. Your ChatGPT conversations,
memories, Personal Second Brain, knowledge vault and API key are not accessed or
automatically attached. Do not put secrets/private information in that job.
The model result is untrusted and must undergo separate review. No tools, shell,
external actions or automatic publication are authorized. There is no background
inference in this version; separate express consent would be needed.

## Included plan use, no extra cost

Your plan's usage is shared. Plus five-hour usage is shared between apps;
the per-app weekly limit is a cap, not reserved credits or an extra allowance.
A weekly cap below 100% also prevents that app from using credits. Before any
actual ELYSION model turn, verify the exact connected app and account in official
[ChatGPT Settings → Usage](https://chatgpt.com/#settings/Usage), choose an app cap
at most 90%, verify app credit use and automatic purchases OFF, and ensure the
required included reserve in the official applicable windows is visible and
sufficient. ELYSION has **no independently verified official programmatic SIWC
quota/credit settings API**. Actual owner readback is therefore required, not
fabricated from catalog visibility or native Codex counters. If eligibility,
allowance or reserve cannot be verified, do not admit a model turn. An admission
is a bounded foreground owner attestation of the readback, never an authoritative
quota meter. Decline/limit errors wait; no paid or alternative account fallback.

## Local credential security, sign-out and recovery

Current file-store code is POSIX-only, for a local user-owned POSIX Linux home; WSL is not live-qualified. Native Windows and managed
storage refuse. A separate directory must be 0700, records/lock 0600; symlinks,
hardlinks, unsafe ancestors, mismatched identity and shared workspace paths
are refused. Atomic replace plus fsync and per-store serialized locks prevent
ordinary interrupted or parallel rotations. These are OS-owner controls, not a
promise of protection against another process acting as the same OS user.
Server-signed identity/issued client/nonce/scope/expiry validation precedes
storage. No tokens are printed. Background refresh is not enabled. The owner-approved foreground work route may
renew the selected existing session near expiry without a separate renewal prompt;
explicit manual refresh remains available. Unknown refresh holds the
session and clears local tokens; sign in again via the same issued client
after reconciling. Unknown revoke denies further local use and clears local
tokens, reports remote unconfirmed. Disconnect via ChatGPT Settings → Security
and login → Login connections → Sign in with ChatGPT to confirm revocation.
Already-recorded usage is not reversed. A user may remove the protected local
store after disconnecting and stopping the app.

## Technical references and current limitations

- [Official OSS OAuth flow](https://developers.openai.com/siwc/token-sharing-open-source/sign-in)
- [Official model and inference](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference)
- [Official discovery](https://auth.openai.com/.well-known/openid-configuration)
- [Session lifecycle](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions)
- [Plan usage and credit controls](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)

This is deliberately not a claim of production readiness: real registration,
OAuth callback, actual published JWKS/token compatibility, local filesystem permission
behavior, direct endpoint response framing, included eligibility, usage
and successful model inference are not yet tested. Synthetic tests use generated
fixture JWTs, MockTransport, local temporary directories and no real tokens.
The optional libraries are separately licensed and not vendored; their installed
versions and licenses need independent review. No proprietary OpenAI SDK code
is copied. The MIT source does not include these separately licensed packages.


## Foreground CLI entry points (illustrative only, not tested live)

Install the optional SIWC dependency set only after reviewing its package
licenses and the environment. The normal ELYSION CLI still works without it.
From a personally controlled local Linux/WSL runtime, inspect:

    python -m elysion_dev.siwc_cli --help

The experimental implementation supports explicit sign-in, refresh, sign-out and one-task
work subcommands from a terminal. The local store is selected under the OS
account's configured home directory; current Linux filesystem type guard is
conservative and does not prove the device is user-controlled. The user must
confirm that fact. Sign-in starts only upon a separate explicit terminal
confirmation and opens the official browser consent. Do not paste passwords,
existing API keys or CLI tokens. Store account binding for later sign-in,
foreground refresh, sign-out or explicit task; do not publish it.

    python -m elysion_dev.siwc_cli --workspace APPROVED_LOCAL_WORKSPACE sign-in
    python -m elysion_dev.siwc_cli --workspace APPROVED_LOCAL_WORKSPACE refresh --account BINDING
    python -m elysion_dev.siwc_cli --workspace APPROVED_LOCAL_WORKSPACE sign-out --account BINDING
    python -m elysion_dev.siwc_cli --workspace APPROVED_LOCAL_WORKSPACE work KEY --actor ROLE --expected-revision REV --account BINDING --model EXACT_VISIBLE_MODEL --app-cap-percent 90 --reserve-percent 10 --python-sha VERIFIED_RUNTIME_SHA

These placeholders are not approval or evidence. The work command pins the approved local Python runtime executable and requires
the owner to review the exact prepared job text and attest current account/app
usage and credit OFF before it admits one revision. Signed stored access-token
identity is freshly revalidated against official JWKS. After the owner approves
this exact foreground task, a valid same-account renewable session can rotate its
refresh token near expiry when the provider permits. No separate renewal prompt,
background polling, automatic login, or retry after an uncertain token exchange.
Only the latest validated token set is stored. The local STOP, usage attestation,
work checkpoint, and generation checks remain in force. Owner-attested usage evidence is not a remote quota
meter. If an app cap or reserve is not visible or sufficient, cancel and HOLD.
Do not retry an uncertain provider result even with another account or model.
A bounded local owner-attestation record is consumed before the existing durable work claim records completion or unknown and prevents replay. If preflight later holds, that admission is not automatically retried.

The experimental implementation pins the local Python executable hash for the direct
transport and does not install or vendor its optional dependencies. Dependency metadata examined identified
httpx 0.28.1 (BSD-3-Clause), PyJWT 2.13.0 (MIT), cryptography 50.0.0
(Apache-2.0 OR BSD-3-Clause), httpcore 1.0.9 (BSD-3-Clause), anyio 4.14.2
(MIT), certifi 2026.10.19 (MPL-2.0), idna 3.18 (BSD-3-Clause), h11 0.16.0
(MIT), cffi 2.1.1 (MIT-0), pycparser 3.0 (BSD-3-Clause), typing_extensions
4.16.0 (PSF-2.0). These packages were not redistributed, and metadata is not a
full vulnerability or supply-chain audit. Actual target runtime dependencies
and licenses must be reviewed before activation or distribution.

STOP is checked atomically immediately before the POST admission; a persisted
one-use owner attestation and core pending claim are tied to prompt, account,
runtime and revision. STOP before admission blocks sending. STOP after admission
cannot cancel an already-admitted external effect. Session generation and lock
are held through the POST so concurrent signout/refresh cannot send an older
token. A bounded in-flight request may delay signout; retrying an unknown send
is prohibited.

## Session continuity (experimental)

The official [token reference](https://developers.openai.com/siwc/token-sharing-open-source/token-reference) describes one-hour access tokens and renewable 30-day refresh tokens. A successful refresh rotates the token; continuous renewal while valid is not a guarantee of permanent login after inactivity, revocation, or provider policy changes. The [sessions guide](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions) describes the same-client refresh grant and serialization. This app follows the existing protected local store and explicit foreground consent; no new account or scopes are requested during renewal. A terminal invalid refresh clears the unusable tokens; choose sign-in explicitly. An unknown refresh result remains quarantined without a second exchange or model request; no token or raw failure is logged. For temporary early-renewal refusal, hold rather than loop. Explicit sign-out and ChatGPT Settings disconnect remain available. See [recovery guidance](https://developers.openai.com/siwc/token-sharing-open-source/errors-and-recovery).

## Response compatibility (experimental)

The text-only response parser projects the authoritative response fields from bounded JSON. Future inert metadata is discarded, never interpreted or logged. Suspicious unknown names, oversized or nested authority-bearing metadata, contradictory identity, nonstandard tier, storage, background execution, tools or nonzero hosted-tool usage, fatal/incomplete status, and prompt/context drift still fail closed. Known optional null/default fields are checked against the [official generated Response type](https://github.com/openai/openai-python/blob/main/src/openai/types/responses/response.py), [Reasoning type](https://github.com/openai/openai-python/blob/main/src/openai/types/shared/reasoning.py) and [SIWC preview limits](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations). Optional usage totals are reported only when all three exact nonnegative integer counts reconcile; otherwise usage is unknown, not estimated. The body, arbitrary extra field names, raw metadata and hidden reasoning are not retained. Synthetic interoperability is not proof of successful live inference.
