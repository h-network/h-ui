# Web attachment actions

## Scope and fixed actions

Attachments are explicit gateway actions for the single-agent and office connections. They are never exposed as a general HTTP proxy, and the browser never chooses an upstream URL, path, header, or envelope kind. The gateway owns validation, quota accounting, admission identity, safe response projection, and cleanup.

The proposed browser API is:

| Action | Request | Result |
|---|---|---|
| `POST /api/connections/{id}/attachments` | Raw bytes, required `Content-Length`, `Content-Type`, and a filename header. Standard session cookie, `X-H-UI-CSRF`, exact same-origin checks. | `201 {attachment_id,filename,mime_type,size_bytes,expires_at}`; gateway-scoped opaque ID. |
| `DELETE /api/connections/{id}/attachments/{attachment_id}` | Empty body; same write protections. | `200 {deleted:attachment_id}`; idempotent local cleanup only. |
| `GET /api/connections/{id}/attachments/{attachment_id}` | Authenticated session and owned attachment reference. | Raw bytes with a sanitized `Content-Disposition: attachment`, validated content type, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`. |

Route names are proposed. Upload and download are separate fixed operations. Upload requires an active browser session and the same CSRF and Origin checks as other writes. Download resolves only IDs visible in that session's state or projected history. Unknown, expired, cross-session, and unowned IDs return the same not-found response.

## Upload, ownership, and admission

Hard decoded size is 10 MiB, minimum one byte. Reject missing, malformed, duplicate, negative, or over-limit `Content-Length` before reading; recheck while reading and abort/remove the spool file on length mismatch, disconnect, or deadline. Never trust browser size. MIME is a bounded `type/subtype` token with parameters stripped; reject malformed values, default absent MIME to `application/octet-stream`, and do not treat syntax validation as file-format verification. Accept only UTF-8 basenames: reject path separators, controls, empty/dot names, leading dot/dash, surrounding whitespace, and names over 200 UTF-8 bytes.

This is the only request allowed above the normal 160 KiB JSON limit. Give it isolated limits: two active uploads per session, four process-wide, 30-second inactivity and 120-second total deadlines, and a 64 KiB copy buffer. Return 429 on saturation before creating a backend object. Use a private 0700 spool directory and exclusive/no-follow 0600 files. Count and hash incrementally. Never put bytes, base64, or paths in logs, errors, traces, event journals, snapshots, or durable state.

Maintain a session-private table of at most 16 pending uploads. Expiry is 900 seconds or the backend's earlier expiry. Track opaque gateway ID, safe metadata, owner, backend reference, timestamps, and state; never journal bytes or secrets. Claim 1–4 distinct IDs atomically before upstream I/O. Stale, claimed, expired, or cross-session IDs fail without sending. Release claims only after a definitive pre-admission rejection; ambiguous results stay unavailable pending status reconciliation or expiry.

The browser sends upload IDs through the fixed send action with its revision and fresh 32-hex `dedup_key`. Single-agent mode submits backend `attachment_ids` (1–4) with the prompt or as a file-only request. Idempotency follows text-run rules: never re-upload or repeat after timeout, disconnect, conflict, or uncertain admission. Busy does not consume backend pending files; a new deliberate action is allowed only after a definitive refusal. Status recovery reads the original run and never resubmits.

## Backend handling

**Single-agent connection.** Discover `limits.attachment_bytes`, `attachments`, `attachment_pending`, and `attachment_ttl_s` during capability discovery. Require usable, correctly typed limits and clamp them to the gateway ceiling: at most 10 MiB per file, four files per submission, 16 pending uploads, and 900 seconds. Stage an upload through the backend's raw-byte upload route, with the sanitized filename encoded as a query value and the validated MIME header. Stream the incoming body upstream in bounded chunks while enforcing declared and actual length. Keep only the backend's returned opaque attachment ID and safe metadata. A lost upload response is uncertain: do not repeat it, retain no claimed backend ID, and allow the local staged object to expire/clean up. A successful upload can be discarded with the backend's delete action when the user explicitly removes it or on gateway cleanup while unclaimed. At submit, pass the saved backend IDs as `attachment_ids` in display order. Outgoing file references in run results and history are projected as metadata; browser downloads use a fixed backend attachment fetch and a gateway-owned authorization check.

**Office connection.** Capability discovery must confirm the attachment grant, message kind permission, per-target `attachments` action, and `supports_attachments`; use the smallest valid advertised `limits.attachment_bytes` and the gateway 10 MiB ceiling. There is no staged backend ID for the envelope path. Keep each pending upload in the private bounded spool until its fixed send action. The REST v2 envelope carries one `Attachment` payload with `filename`, `mime_type`, `content_base64`, and optional `caption`; validate the closed schema and decoded length. Do not construct a second whole-file byte string or base64 string. Instead, stream the spool into a fixed-length JSON request encoder that emits metadata and base64 in 3-byte-aligned chunks, with a bounded output buffer and exact `Content-Length`; the maximum encoded payload is known from the already checked file size. If the transport cannot stream request bodies, build a private 0600 bounded spool for the serialized envelope (maximum about 14 MiB plus fixed framing), then send that file once. Never use an unbounded in-memory read. One envelope is one attachment admission and one idempotency key. A group of multiple office attachments is not an atomic multi-file send: dispatch only through explicit per-file actions, in order, and surface each admission separately. A lost response remains uncertain and is never retried. Correlate replies and delivery checks using the existing ownership/custody rules; never treat an envelope acknowledgement as proof that the target consumed the file.

Office mailbox `Attachment` messages are validated against the closed payload shape, strict base64, sanitized basename, MIME grammar, and decoded cap before projection. Do not display or persist base64. Downloadable inbound files are copied once to a private 0600 spool and tied to the receiving browser session and verified message. If a body exceeds limits or fails validation, emit a bounded `attachment_error` metadata event and no download action. Neither mode exposes a path or arbitrary envelope to the browser.

## Results, download, and cleanup

Project attachment metadata through run terminal results, status checks, and history exchanges using only `{attachment_id,filename,mime_type,size_bytes,direction}`. `direction` is `in` or `out`. Project the fixed `attachment_error` enum separately when present; do not turn it into user-controlled markup. Validate the entire metadata record, ID syntax, direction, MIME, filename, and size before exposing it. Omit malformed rows. Do not infer successful file output from a filename in assistant text.

Downloads always use `Content-Disposition: attachment`, keeping file content outside the application DOM. Apply `nosniff`, `no-store`, frame denial, and existing CSP headers. URLs remain same-origin, session-bound, and short-lived. Show only filename, MIME, byte count, direction, expiry, and safe error text. No inline preview is supported. Revoke temporary object URLs after download.

Use aggregate spool quotas of 32 MiB per session and 128 MiB process-wide, including copied inbound files. Reject before crossing either. Reconcile advertised pending quota with the 16-entry gateway table; the lower limit wins. Expiry, discard, logout, session expiry, connection removal, shutdown, or definitive upload failure closes descriptors and unlinks owned files. Startup removes only stale private spool files passing ownership, type, link-count, and age checks. Never delete backend files claimed by a run. Backend pending files expire at their advertised TTL; ambiguous cleanup is not retried.

## Test plan and approval boundary

Use scripted single-agent and office fixtures with fake browser requests. Cover length failures, early EOF, timeout/disconnect, filename and MIME validation, 10 MiB boundary, concurrency/quota, 16 pending items and expiry, session isolation, spool permissions/cleanup, invalid capability limits, 1–4 distinct IDs, both upstream encodings, no payload leakage, busy/definitive/uncertain outcomes without retry, metadata and error projection, CSRF/Origin, authorized download headers/bytes, history and terminal results, and shutdown during upload.

Before implementation, confirm the route names, quotas, office multi-file behavior, and whether server-side MIME inspection is required. The design assumes MIME syntax validation only and keeps all file content unpreviewed in the browser. No code change is included in this design step.
