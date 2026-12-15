# Phase 4.6.2 — AI workflow reliability patch

Apply over Phase 4.6.1. Stop Flask, back up any independently modified files, extract this patch into the project directory, then run `python app.py`. Hard-refresh the browser. No database schema or dependency changes.

- Sanitized Gemini error messages distinguish quota, permission, request, model, timeout and invalid-response failures. No raw API errors, keys or prompts are displayed.
- Gemini request timeout increased to 120 seconds. No automatic retry loops for quota errors.
- Format Notes (No AI) provides a preview with consistent bullets and spacing without altering substantive text. If Gemini rewriting fails, a local formatting preview is offered and the error is identified. A changed vehicle side still blocks AI rewrites.
- Detach/restore reviewed photo checklist without adding the same notes twice. Restore is available only for the same vehicle context and selected side, within the current form session.
- If a reviewed photo checklist is attached, use it for Stage 1, avoiding a redundant Gemini inspection call. The estimator still receives written notes; additional notes-only work not supported by the checklist is unchecked for manual review. No-photo estimates still use the Gemini notes inspection.
- No AI draft is applied automatically. Changing repair details invalidates a stale draft.

Tests: Python compilation, JS syntax, simulated quota errors (including no raw secret disclosure), local formatting, reused evidence (two calls instead of three in the normal priced draft), browser detach/restore, existing migration and calculation regression checks. Live Gemini and full Flask server not tested in this environment.
