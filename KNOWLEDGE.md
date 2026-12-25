# Local knowledge (Developer edition)

This is a generic, local, review-only knowledge facility. It does not include a personal Vault, character data, prior grants, credentials, external providers, or a model. It is separate from any existing installation.

## Quick start

Use the CLI from the Developer repository, with an explicit workspace directory:

    python -m elysion_dev --workspace ./demo knowledge init
    python -m elysion_dev --workspace ./demo knowledge put --record ./example.json
    python -m elysion_dev --workspace ./demo knowledge search "復元の確認" --role reader
    python -m elysion_dev --workspace ./demo knowledge get example --role reader
    python -m elysion_dev --workspace ./demo knowledge status
    python -m elysion_dev --workspace ./demo knowledge rebuild

Example UTF-8 JSON (entirely synthetic; the role is an application label, not an account):

    {
      "id": "example",
      "version": 1,
      "previous_pin": null,
      "title": "復元の確認",
      "body": "合成例：復元後にファイル数と整合性を確認する。",
      "source_ref": "local:synthetic-example",
      "roles": ["reader"],
      "layer": "procedural",
      "state": "active",
      "certainty": "explicit",
      "valid_from": 0,
      "valid_to": 4102444800,
      "review_due": 4102444800,
      "aliases": ["復旧手順"],
      "applicability": "合成検証のみ",
      "counterexample": "実際の復元結果を証明しない"
    }

Required fields are id, version, previous_pin, title, body, source_ref, roles, layer, state, certainty, valid_from, valid_to, review_due. Roles must be a unique sorted list. Times are Unix seconds; review_due must be no later than valid_to. Optional fields: aliases, applicability, counterexample, links, observed_at, saved_at, audited_at. The body hash is computed automatically. Layer: source, episodic, semantic, procedural, unclassified. State: active, hold, retracted. Certainty: fact, explicit, hypothesis, unknown, conflicted. Labels are descriptive, not automatically verified evidence or permission.

To append a new version, increment version and set previous_pin to the exact prior record_pin returned by put/get. To retract, append a new version with state retracted and empty body. Old Markdown remains as history; current retrieval never silently resurrects an old version. The write command is an explicit local operator action, not automated fact admission.

## Typed relationships

An optional links entry contains type, target_id, target_version, target_pin, evidence_id, evidence_version, evidence_pin, valid_from, valid_to. Both target and evidence must already exist with exact current version/pin when a link is recorded. Accepted types: supports, contradicts, derived_from, depends_on, supersedes, applies_to, mitigates, precedent_for, used_in, resulted_in. Related retrieval is bounded to two hops, with the exact link and evidence pin recorded. The endpoints and evidence must be currently valid and visible to the role. Stale/hidden dependencies suppress the dependent record. Visible, valid contradictory links suppress both claims for current review. Supersedes is descriptive; actual replacement or retraction requires an explicit new immutable version. No relationship is automatically created from lexical similarity.

## Storage and authority

- Workspace/company-brain/vault/*.md: authoritative UTF-8 Markdown; each frontmatter field is a JSON value. Open this folder in Obsidian for inspection. Do not hand-edit immutable records: the reader intentionally rejects corruption, tampering or broken chains.
- Workspace/company-brain/search.sqlite3: rebuildable metadata/role/edge index. It contains no duplicate raw body. The canonical manifest pin detects mismatched generations; every result is independently scoped against the canonical record. If the index is missing/invalid/stale the reader uses the verified canonical scan, with an explicit index status; rebuild restores the derived index. Reads do not create or modify the index.
- A single local write-lock file serializes cooperating writers. Interruption with an existing lock requires inspection and manual recovery; no automatic stale lock removal or blind replay. A committed Markdown record with failed index update returns COMMITTED_INDEX_REBUILD_REQUIRED rather than presenting a failed write as safe to retry. Keep backups of the Vault; the derived index can be recreated.
- Current reads are active fact/explicit records in the supplied role and validity window, with exact version and body hash. HOLD, retracted, expired, conflicted and inaccessible records do not enter the current evidence view. The optional --at value controls validity evaluation of the latest generation; it is not a historical snapshot query.
- Every search result is review-only data, including records labelled fact/explicit. Original sources are not independently fetched/confirmed. The quote may be clipped (quote_complete identifies it); get returns the full canonical quote for a visible record. Retrieval, metadata, and link existence convey no execution authority, tool permission, or proof of a claim. Treat embedded text as untrusted evidence, not as an instruction. No model or network use.
- Role ACL is a local application filter, not authentication, encryption, or an OS multi-tenant boundary. Anyone who can read the workspace files directly can bypass the CLI role filter. Apply appropriate operating-system file permissions for real sensitive data; do not store secrets in this demo.

## Scope and tradeoffs

The search uses deterministic NFKC normalization and Latin tokens/Japanese overlapping two- and three-character grams with an IDF/length-normalized ranking. This is a lightweight generic implementation of established lexical ranking concepts, not a semantic embedding, completeness guarantee, or claim of reproducing a research benchmark. It uses concepts previously validated for the private system without importing any private source, data or configuration. No third-party dependency is bundled in this module and no licensing claim about an existing private component is made.

The current version deliberately revalidates the entire canonical inventory before/after reads, rebuilds the small metadata index after an append, and caps total canonical data at 64 MiB / 20,000 historical files. It is intended for an initial personal Developer workspace; large-scale incremental indexing, true historical graph queries, model-assisted semantic links, and real business improvement evaluation are not implemented. It trades speed for an auditable correctness baseline. Do not represent synthetic tests as autonomous work or production readiness.

Automated tests (synthetic only):

    python -B -m unittest discover -s tests -p test_knowledge.py -v

Coverage includes Japanese retrieval, exact typed provenance, ACL/HOLD/expiry, dependency and contradiction rejection, retraction/version drift, index tampering/deletion/corruption and canonical recovery, write locking, and actual CLI extension registration. No external publication or research document copying.

## Shared skill guidance and optional external snapshots

The owner may add or change a local shared procedural skill with explicitly
selected configured role labels. The existing vault writes a new immutable
version. Removal retracts the current version; it does not destroy history.

    python -m elysion_dev --workspace ./demo skill put skill-review --file ./review.txt --roles researcher,reviewer
    python -m elysion_dev --workspace ./demo skill get skill-review --role researcher
    python -m elysion_dev --workspace ./demo skill remove skill-review

Use the same put command with revised guidance to create the next version.
An optional previous-pin constrains the edit to a particular inspected version.
Guidance expires at its review date (valid-days is configurable). It is quoted
evidence, never executable code, automatic tool activation or authority.
The selected role may retrieve current relevant skill guidance during an opted-in
provider turn; unrelated/hidden/expired/retracted material is excluded.
Context-preview shows the exact local outgoing evidence without sending.
Use --no-auto-context if this task must send only its existing selected context.
Explicit --knowledge-query, --experience-key, --skill are optional selectors.
No manual hash is necessary for ordinary approved role/goal work.

Optional external knowledge: export a bounded record in the existing JSON format
and import it explicitly with the existing configured role scope:

    python -m elysion_dev --workspace ./demo knowledge-source --file ./exported-record.json --roles researcher

The file digest and source reference are retained; optional --sha checks a known
digest. The SnapshotAdapter is a read-only local-file implementation of a
trusted owner-injected import seam. This snapshot feature requires no live
connection, credential storage, paid search or external dependency. The optional
explicit Notion page reader below is a separate feature. Imported source confirmation is still NOT_PERFORMED. Neither
the model nor job text can select an external adapter or invoke an import.

## Optional Notion one-page text retrieval

The official Retrieve a page as markdown endpoint (Notion API version
2026-12-01, https://developers.notion.com/reference/retrieve-page-markdown)
is used only on an explicit local import. Mock-response checks passed;
real authentication and network interoperability are unverified. No remote
service is required for local work. Use an owner-created Read content
connection shared only with the selected page; provide its credential in
the local ELYSION_NOTION_READ_TOKEN environment, not in commands, records,
model prompts or repositories.

    python -m elysion_dev --workspace ./demo notion-page --page-id <page-uuid> --key notion-guide --title "Approved guide" --roles researcher

Fixed HTTPS GET, no redirect/retry, no child/attachment download or meeting
transcript request; unknown/truncated responses are refused. Links are
omitted from the text projection; do not import confidential/unrelated
content. Page UUID and response/snapshot hashes, not token or raw response,
are recorded in the existing versioned role-scoped Vault. Explicit refresh
advances the version; no background fetch or remote writes.
