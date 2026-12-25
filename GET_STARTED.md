# Getting started with ELYSION

**Turn a goal into a plan, assigned work, deliverables, and review.**

ELYSION is a local-first open-source tool that lets individuals organize work into multiple roles.

## Try it for free (Windows)

You need Windows and Python 3.10 or newer. The offline demo requires no account, AI connection, or extra charges.

1. Open the [releases page](https://github.com/KuR2i/ELYSION/releases).
2. Download the distribution ZIP with `preview-source` in its name from Assets and extract it. Choose this ZIP rather than the wheel or GitHub's automatic source archives.
3. If needed, install [Python](https://www.python.org/downloads/).
4. Double-click `TRY-ELYSION.cmd` in the extracted folder. The demo creates a new workspace, a sample task, and a draft plan. Open the displayed `draft.txt` to see the result. The fixed a9 demo may display Japanese text.

The demo uses a sample holiday-planning task. It produces an offline planning template, not an AI-generated answer. It does not inspect unrelated files, contact external services, or publish anything.

## Create your own task

Open the extracted directory, type `cmd` in File Explorer's address bar, and press Enter. Run these commands one at a time:

```bat
py -3 -m elysion_dev --workspace .\my-work init --roles planner,researcher,reviewer
py -3 -m elysion_dev --workspace .\my-work start
py -3 -m elysion_dev --workspace .\my-work plan holiday "Plan my holiday" --kind research
py -3 -m elysion_dev --workspace .\my-work work holiday --actor researcher --expected-revision 0 --offline-draft
py -3 -m elysion_dev --workspace .\my-work artifact holiday
py -3 -m elysion_dev --workspace .\my-work stop
```

If `py` is unavailable, use `python` instead of `py -3`. Use `resume` to continue, `queue` to inspect tasks, and `artifact` to view deliverables. To import your own completed work, follow the `--artifact-file` and separate review examples in the [README](README.md).

## Connect an AI provider (optional)

AI connections are experimental and disabled by default. Bring your own supported official AI CLI and account. Codex CLI is verified for limited live workflows; Hermes CLI compatibility has been checked but live inference is unverified.

Follow [PROVIDERS.md](PROVIDERS.md) for isolation, usage, and connection requirements. This preview does not guarantee a mobile-only interface, a GUI, or 24-hour unattended operation.

If you encounter a problem, check the release version and requirements, then [report an issue](https://github.com/KuR2i/ELYSION/issues). Remove personal information, credentials, and private paths from any report.

## Customize roles and prompts (optional)

The default configuration works without customization. No particular language, character, or personality is required. Use the existing role presets or choose an alias such as `my_writer:writer`.

The following examples use the initialized `my-work` workspace and registered task `holiday`.

```bat
py -3 -m elysion_dev --workspace .\my-work prompt init
py -3 -m elysion_dev --workspace .\my-work prompt set default --persona "Clear and concise"
py -3 -m elysion_dev --workspace .\my-work prompt set preset researcher --duty "Organize the evidence"
py -3 -m elysion_dev --workspace .\my-work prompt set job holiday --instruction "Summarize three concrete ideas"
py -3 -m elysion_dev --workspace .\my-work prompt preview holiday
```

You can also edit the UTF-8 `.elysion/prompt-profiles.json` file directly. Its fields are `persona`, `duty`, and `instruction`. Nonempty fields take precedence in this order: task, named role, preset, default. To add a named role, use `role-add my_writer:writer` while stopped, then after resuming use `prompt set role my_writer --persona "Friendly and clear"`.

The preview displays the selected task brief locally without inference or charges. Settings are included in online work only when explicitly selected. Do not enter credentials or unrelated personal information. Prompt changes do not grant new permissions, change billing controls, or modify completed tasks. Offline planning and review need no AI account.

## Goal-driven work with BLOOM

After registering a goal and signal file as described in the [README](README.md), run BLOOM in the foreground to watch for new input, allocate work, plan, and review. This example uses no AI connection:

```bat
py -3 -m elysion_dev --workspace .\my-work bloom capacity
py -3 -m elysion_dev --workspace .\my-work bloom run --ticks 10 --interval 1 --watch --draft
py -3 -m elysion_dev --workspace .\my-work bloom status
```

Press Ctrl+C or use `stop` from another terminal to stop. No background service or OS scheduler is installed. The default local worker limit is four, subject to capacity and case settings. Model execution currently uses one lane. AI calls require a separately configured provider and an explicit `--provider-turns` budget. Insufficient allowance or unknown send outcomes are not automatically retried.

LttF retrieves relevant current local knowledge, shared skills, and reviewed experience within the assigned role's scope. REBOOT records independent review results automatically. Optional single-page Notion reads are disabled by default; live authentication and network operation are unverified. Importing a local export snapshot is separate. See [KNOWLEDGE.md](KNOWLEDGE.md) and [PROVIDERS.md](PROVIDERS.md).
