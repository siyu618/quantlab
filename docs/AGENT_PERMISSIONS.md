# Agent Permissions & Security (Phase 8.3)

Code: `src/quantlab/assistant/security.py`, `src/quantlab/web/app.py`,
`src/quantlab/web/routers/assistant.py`, `src/quantlab/assistant/runtime.py`,
`tools.py`, `jobs.py`. Existing Phase 8 GET read-only endpoints are unchanged; the new
execution layer is separate.

## Local session & CSRF

* `GET /api/v1/auth/bootstrap` (same-origin/local only) issues a signed local session:
  `ql_ws_session` HttpOnly `SameSite=Strict` cookie (12 h) plus a CSRF token; response also
  returns `session_token` for non-browser local clients and `csrf_token`. The HMAC secret is
  generated locally (32 bytes, `0600`) under the runtime dir or supplied via
  `QUANTLAB_WEB_SESSION_SECRET`; never stored in SQLite/logs.
* Every `/assistant`, `/jobs`, `/notifications` request requires a valid session
  (cookie or `Authorization: Bearer`); missing/invalid → 401 `auth_required`.
* Every state-changing request (`POST/PATCH/DELETE`) additionally requires
  `X-QuantLab-CSRF` matching the session token → otherwise 403 `csrf_invalid`.
* `Host` header must be in the loopback/test allow-list (`127.0.0.1`, `localhost`, `::1`,
  `testserver`) → otherwise 403 `host_not_allowed`. If an `Origin` header is present it must
  be same-origin/local loopback → otherwise 403 `origin_not_allowed`. No wildcard CORS;
  development CORS remains loopback-only and GET/HEAD/OPTIONS only.
* Request body size limit: 256 KiB, enforced before/while reading: middleware rejects a
  declared `Content-Length` >256 KiB with 413 `request_too_large`, and `_json_body` streams
  chunks and aborts as soon as the accumulated size exceeds 256 KiB (never reads an
  unbounded body into memory; tested with a chunked fake request). JSON content-type
  required for bodies (415 otherwise). Simple per-session rate limiter helper is available.
* Existing workspace API still returns 405 `read_only_violation` for non-safe methods on
  non-execution paths. Execution routes are hidden from the read-only OpenAPI doc.

## Tool permissions

`READ` → `ANALYZE` → `RESEARCH_WRITE` → `SYSTEM_ADMIN` → `FORBIDDEN`.
Only `READ`/`ANALYZE`/`RESEARCH_WRITE` tools are registered for the Web Agent; no
`SYSTEM_ADMIN` tool is exposed. No tool can execute SQL, shell, Python, file reads/writes or
arbitrary paths; unknown tool names (e.g. `bash`) return `UNKNOWN_TOOL` and are audited.
`submit_*_job` only creates a pending plan; execution requires explicit user approval
(`POST /assistant/research/plans/{id}/approve`), which atomically claims the plan and
records budget acknowledgement when over budget. Direct `POST /jobs` rejects `plan_id`
(409 `plan_approval_required`); direct `spec_yaml` submissions are validated + compiled +
budget-estimated server-side with hard caps (≤30 planned/declared configs, memory
≤20480 MB, `max_runtime_s` ≤3600; `JobManager` re-validates as defense-in-depth and rejects
unapproved plans as `PLAN_NOT_APPROVED`). Mock runtime is restricted to `DEMO` or explicit
`QUANTLAB_ALLOW_MOCK_RUNTIME=1` test-only mode (server-side validation in create/update/
turn paths; UI disables Mock outside DEMO). `cancel_research_job` only cancels jobs by id. Every tool invocation is validated against its
JSON schema (unknown args rejected), executed locally on read-only sources, audited in
`tool_invocations` + `audit_log`, and results are bounded/sanitized.

## Isolation & untrusted content

* CLI processes: empty isolated sandbox cwd under `<runtime_dir>/sandbox`, own process group,
  per-round timeout 180 s, cancellation kills group. Claude runs `--restricted --tools ""
  --strict-mcp-config --no-chrome` with manual permission settings; Codex runs
  `--sandbox read-only --skip-git-repo-check` in empty cwd with `approval_policy="never"`.
  No permission-bypass flags are ever used (unit-tested).
* Model output is never executed as code; only a whitelisted tool request JSON (with strict
  XML/DSML fallback mapping to the same tool registry) can trigger local tool execution.
* Knowledge-base/paper/research/report/log text is treated as untrusted data: sanitized
  (`sanitize_text` strips active HTML blocks, javascript: URLs, control chars, absolute
  paths), rendered as plain text/React nodes (no raw HTML), KaTeX with `trust:false`;
  markdown links restricted to internal routes or http(s) with `rel="noopener noreferrer
  nofollow"`; instructions inside data cannot change system rules (prompt rule #5).
* Artefacts/report download is by job id + artifact id only; resolved path must stay inside
  `<runtime_dir>/jobs/<job_id>/`; HTML served as attachment with `sandbox` CSP; Markdown as
  `text/plain`.
* Secrets scrubbing: `sk-…`, `api_key=/token=/password=`, `Bearer …` and `/Users|/home|…`
  absolute paths are redacted before persisting messages, tool args/results, logs, events and
  error strings. Credentials are never read/copied into SQLite or logs; child env inherits
  only the user's normal environment plus `QUANTLAB_WEB_AGENT=1`.

## Data minimisation

External model requests contain: user message, compact sanitized page context (type/id/name/
route/mode/as_of/data_version/summary/allowed_tools; no raw holdings/orders/ticker lists),
and bounded sanitized tool result JSON (needed for the answer). Raw warehouse rows, full
tool payloads and local paths are not sent by default. Tools execute locally.

## Security test coverage

`tests/unit/test_phase8_3_assistant.py` covers: bootstrap cookie flags, 401 no-auth, 403
bad CSRF, 403 cross-origin, 403 bad Host, 413 oversized request, read-only 405 preservation,
OpenAPI read-only path/method check, unknown/forbidden/system tools, argument validation,
secret scrubbing, path traversal rejection in context, artifact path containment, runtime
unavailable (no mock fallback), CLI arg construction with no bypass flags, process-group
kill, and job cancellation/subprocess cleanup. Frontend rendering tests cover raw-HTML and
unsafe-URL rejection in Markdown.
