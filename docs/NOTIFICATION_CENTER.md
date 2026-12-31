# Notification Center (Phase 8.3)

Code: `src/quantlab/assistant/notifications.py`; API `/api/v1/notifications[...]`; frontend
`web/src/components/NotificationsBell.tsx` (topbar bell + dropdown).

## Scope

**In-app only** — no email, Slack, DingTalk, WebSocket push or browser notifications.
Notifications are persisted in `assistant.sqlite:notifications` and surfaced through the
topbar bell badge + dropdown and the `notification_created` event.

## Types

`TASK_COMPLETED`, `TASK_FAILED`, `USER_INPUT_REQUIRED`, `DATA_QUALITY_WARNING`,
`DAILY_PIPELINE_FAILED`, `FORWARD_EVALUATED`, `RESEARCH_COMPLETED`, `BACKUP_FAILED`
(zh/en labels available). Action-needed types (`USER_INPUT_REQUIRED`, `TASK_FAILED`,
`DAILY_PIPELINE_FAILED`, `BACKUP_FAILED`) set `requires_action=1` and are visually
highlighted (left warning bar + badge + amber unread badge).

## Behaviour

* **Dedupe**: unique `dedupe_key` (e.g. `job:<id>:succeeded`, `job:<id>:waiting:<step>`,
  `plan:<id>:waiting`); repeated state changes never create duplicates.
* **No noisy ordinary success**: `notify_job_state` only notifies on `FAILED`
  (`TASK_FAILED`), `WAITING_FOR_USER`/`BLOCKED` (`USER_INPUT_REQUIRED`) and completed
  research/backtest/autonomous jobs (`RESEARCH_COMPLETED`). Ordinary report-generation
  success is silent. Plan creation emits `USER_INPUT_REQUIRED`; deciding a plan
  (EXECUTE/MODIFY/CANCEL) resolves its waiting notification (`resolved_at` set, unread and
  action counts exclude resolved items), and terminal job states
  (`SUCCEEDED`/`CANCELLED`/`INTERRUPTED`/`FAILED`) resolve matching waiting/blocked
  notifications before any terminal notification is created. Plan execution also sets a
  job-completion notification on success. The UI shows a resolved state instead of a stale
  pending action highlight; resolved items use neutral type/status badges (e.g.
  `计划确认 · 已处理`). For legacy rows created before lifecycle resolution whose linked plan
  is already EXECUTED/MODIFIED/CANCELLED, `list_notifications` derives resolved state,
  non-action flag and reworded body at read time **without writing the database** (the
  legacy WAITING_FOR_USER message header similarly shows the decided plan badge).
* **API**: `GET /notifications?unread_only=&limit=` → `{items, unread_count, total,
  unread_action_count, in_app_only: true, channels: ["in_app"]}`;
  `POST /notifications/{id}/read`; `POST /notifications/read-all`.
* **UI**: bell with unread count (amber when action items exist), all/unread filter, mark
  read/all read, click navigates to `action_url` (job detail, workspace session/plan with
  focus highlight, report) and marks read; Escape/outside closes; in-app-only footer. The
  popover fits a 390 px viewport (mobile fixed positioning) and shows resolved items
  without an action highlight. `?session_id=&plan_id=` deep links open the workspace
  target directly. Polling refreshes
  unread count every 15 s and after turn/job events; refresh button in dropdown.
* Tests: backend plan-flow + dedupe + read/read-all + resolution on EXECUTE/MODIFY/CANCEL
  and terminal job states; E2E checks plan-flow notification, deep-link action navigation,
  resolved decision, mark-all-read, and mobile popover bounds; screenshots 14 and 28.
