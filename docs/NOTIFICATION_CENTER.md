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
  success is silent. Plan creation emits `USER_INPUT_REQUIRED`; plan execution marks the
  waiting notification read and sets a job-completion notification on success.
* **API**: `GET /notifications?unread_only=&limit=` → `{items, unread_count, total,
  unread_action_count, in_app_only: true, channels: ["in_app"]}`;
  `POST /notifications/{id}/read`; `POST /notifications/read-all`.
* **UI**: bell with unread count (amber when action items exist), all/unread filter, mark
  read/all read, click navigates to `action_url` (job detail, assistant session/plan,
  report) and marks read; Escape/outside closes; in-app-only footer. Polling refreshes
  unread count every 15 s and after turn/job events; refresh button in dropdown.
* Tests: backend plan-flow + dedupe + read/read-all; E2E research plan flow checks
  `研究完成` notification and mark-all-read clears badge; notifications screenshot captured.
