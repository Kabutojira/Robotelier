# Opt-in C0 research text ingestion

This slice sends one reviewed Robotelier research note to an explicitly selected
C0 space and verifies its extracted text. It does not publish an episode, assert
provenance, accept claims, move a cursor, change the wiki, or alter the default
Git-backed daily workflow. It runs on demand from the trusted operator/controller
on Linux; serialize invocations with other repository writers. Do not pass C0
credentials into Hermes agent processes or use this as an agent command.

## Contract and inputs

The public C0 [reference], [text-ingest contract] and [current documents contract]
were checked offline against the intended REST shapes. Before an authorized live
fixture, confirm both routes in the target `/openapi.json` and confirm effective
Read and Write authority in the selected space. This command does not discover an
instance, obtain or refresh credentials, change grants, or fall back to Shared.
Supply an already-provisioned bearer via `ROBOTELIER_C0_TOKEN` in the trusted
process environment, not on the command line or in Git. For readback alone only
Read authority is needed. A selected-space API key or a suitable existing bearer
token may be used, subject to the target's actual grants and scopes.

Use a trusted HTTPS instance base (including the installation prefix if needed), a
canonical space UUID, and a regular file containing at most 131072 bytes of
nonempty UTF-8/LF research text with no BOM or NUL. The caller must review the
note for secrets, private data, unsupported claims and excessive quotations before
submission. C0 does not sanitize those. There are no attachments, replacement
writes, URLs fetched from the note, or repo changes.

```bash
robotelier c0 ingest --endpoint "$C0_ENDPOINT" --space-id "$C0_SPACE_ID" \
  --text-file "$REVIEWED_NOTE" --title 'Reviewed research note' \
  --idempotency-key "$NOTE_WRITE_KEY"

robotelier c0 readback --endpoint "$C0_ENDPOINT" --space-id "$C0_SPACE_ID" \
  --version-id "$C0_VERSION_ID" --text-file "$REVIEWED_NOTE"
```

Ingest defaults to `text/markdown`; use `--media-type text/plain` if appropriate.
It calls `POST /api/v1/sources/ingest-text?space_id=…` once, then, only on a usable
202 receipt, calls `GET /api/v1/source-versions/{version_id}/full-document?space_id=…`
once, with the receipt's version UUID. The exact-version route must return HTTP
200 and the complete `body` must equal the submitted UTF-8 text including
whitespace. A queued receipt, stable source ID, search hit, or matching text from
a different version is not verification. The CLI has a ten-second per-request
alarm and bounded response reads, with no redirects, proxy or automatic retries.
It emits a JSON receipt with phase, outcome and upstream status (when available),
input text SHA-256, space and any usable source/version IDs, but not the note,
authorization token or server response/error text. Exit 0 means `verified`; every
other outcome is nonzero.

## Hold and reconcile

- Save the operation key, exact arguments and unchanged reviewed input before
  submitting; retain the receipt in operator-controlled storage. If ingest has
  a version UUID but verification fails (including 404, incomplete or timeout),
  inspect extraction and run **readback**, not ingest. A missing read does not
  establish absence. On denial correct authority through the operator; on a
  mismatch or HTTP 410 (`superseded`), hold and inspect, never compare the newest
  body under the old identity.
- If the write may have happened but no usable receipt survived (`write_unknown`),
  inspect saved results in the same instance and selected space. C0 documents
  replay for this specific text-ingest operation: reconcile once with the same
  actor, endpoint, space, key, and byte-identical input and parameters only after
  confirming the installed contract supports it. If any of these are uncertain,
  hold for operator reconciliation. Do not issue a new key to resolve a lost
  receipt. A conflict or stale replay is not permission to insert again.
- This is verification of the currently readable exact version and body, not
  semantic review, evidence-chunk validation, indexing readiness, retention of
  historical bodies, or global exactly-once ingestion. No deployed-instance
  schema, auth, extraction or replay behavior has been tested by this slice.

## Follow-on slices (not implemented)

1. Move daily source/evidence, claim and cursor handling into C0 incrementally;
   require verified readback before acknowledging checkpoints.
2. Retrieve weekly evidence by exact revision and preserve transcript and audio
   metadata; keep rendered audio transient.
3. Run serialized native Hermes daily/weekly schedules under `pm-robotelier`. The
   preserved GitHub workflows keep their legacy behavior and are not the scheduler
   for this C0 path.
4. After a controlled live fixture proves scope, ingest, extraction, exact
   readback and reconciliation, use isolated backfill and an explicit cutover.
5. Only then remove operational dependencies on Git as canonical storage; retain
   publication and provenance history as required.

[reference]: https://github.com/Stell0/ns8-czero/blob/7100a426671a193a939553074dd9daf44b9c66c5/docs/reference.md
[text-ingest contract]: https://github.com/Stell0/ns8-czero/blob/7100a426671a193a939553074dd9daf44b9c66c5/docs/history/README.md#am1-bounded-text-ingestion
[current documents contract]: https://github.com/Stell0/ns8-czero/blob/7100a426671a193a939553074dd9daf44b9c66c5/docs/full-documents.md
