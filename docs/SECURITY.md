# Security controls (Phase 8)

What protects the portal, where it lives in the code, and which test proves it. Tests are in `backend/tests/`.

## Authentication
| Control | Implementation | Tests |
|---|---|---|
| Passwords hashed with bcrypt (cost 12), never returned by the API | `core/security.py` | `test_secrets_never_leave_the_api` |
| Password rule: 8-64 chars, upper + lower case + digit | `is_strong_password` | `test_registration_input_validation`, `test_change_password_validation` |
| Account lock after 5 failed sign-ins for 15 minutes (`LOGIN_MAX_ATTEMPTS`, `LOGIN_LOCKOUT_MINUTES`); counted atomically in the database so it holds across workers | `routers/auth.py` `login` | `test_account_locks_after_repeated_failures...`, `test_lock_expires_and_success_resets_the_counter` |
| Same response and timing for unknown email and wrong password | `burn_password_check` | `test_unknown_email_and_wrong_password_look_identical` |
| OTP requests limited per mobile (5/hour); OTP guesses limited per code (5) | `send_otp`, `verify_otp` | `test_otp_requests_are_limited_per_mobile`, `test_otp_guessing_is_capped` |
| OTP can be used for one registration only | `OtpVerification.consumed` | `test_otp_cannot_be_reused_for_a_second_registration` |
| Signed JWT (HS256) with `sub`, `role`, `ver`, `iat`, `exp` required; unsigned (`alg: none`), wrong-key, expired and incomplete tokens rejected | `decode_access_token`, `deps.get_current_user` | `test_forged_expired_and_malformed_tokens_are_rejected` |
| Token is rejected if the account is deactivated, its role changed, or its password changed (`token_version`) | `deps.get_current_user` | `test_token_stops_working_when_account_is_deactivated_or_role_changes`, `test_change_password_signs_out_other_sessions...` |
| Change password: needs the current password, signs out every other session, lock-out applies to guessing | `POST /auth/change-password` | `test_change_password_*` |

## Authorisation
- Every endpoint requires a role through `require_roles`. `test_every_route_enforces_authentication_and_role` reads the
  OpenAPI document, so **every** route, including new ones, is called anonymously (must be 401) and with each wrong role
  (must be 403). A new public route fails the build until it is added to the allow-list on purpose.
- Ownership checks return 404 (not 403) so IDs cannot be probed: a student sees only their own applications, offers,
  documents and notifications; a recruiter only the applicants of their own jobs
  (`test_recruiters_are_isolated_from_each_other`, `test_students_cannot_touch_each_others_applications_or_offers`).
- Mass assignment is blocked: request models list the accepted fields; role, approval state, placement status and file
  paths cannot be set by a client (`test_registration_cannot_choose_role_or_approval`, `test_profile_update_ignores_privileged_fields`).
- Recruiters stay locked out until an admin approves them, and job postings stay hidden until verified.

## File handling (resumes, certificates, offer letters, logos)
| Control | Implementation |
|---|---|
| Stored outside the web root under random names (`uuid4.ext`); the client's file name is never used for a path | `services.save_document`, `save_logo` |
| Allowed type per upload (resume PDF/DOCX, certificate PDF/PNG/JPG, offer letter PDF, logo PNG/JPG/WebP), extension decided by declared type **and** magic bytes, size limit 5 MB (logos 2 MB) | `DOC_MAGIC`, `DOC_CONTENT_TYPES` |
| PDFs with JavaScript, launch actions, embedded files or auto-open actions are refused; Word files must be real `.docx` packages without macros/ActiveX and must not expand beyond 50 MB (zip bomb) | `services.reject_active_content` |
| Downloads only through authenticated endpoints, always `Content-Disposition: attachment`, `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`; download names sanitised (no path parts, quotes, CR/LF) | `services.private_file`, `safe_filename` |
| Stored path must resolve inside the upload folder; a missing file is a clean 404 | `private_file` |
| Only `/media/logos` is public. Path-traversal attempts return 404 | `main.py` |
| Replaced or deleted files are removed from disk | `delete_file` |
| Whole request body capped at 8 MB (also when streamed without `Content-Length`) | `middleware.py` |

Tests: `tests/test_phase8_files.py` (34 cases).

## Audit logging
`audit_logs` records who, what, which record, details and client IP for: recruiter and job decisions, student
activation and placement changes, drives, attendance, announcements, placement confirmation, analytics import/removal,
reminder runs, **report exports**, **admin viewing a student's resume**, and admin sign-ins, failed sign-ins, lock-outs
and password changes. The entry is written in the same transaction as the action, so a failed action leaves no entry.
The table is **append-only**: a database trigger rejects `UPDATE`, `DELETE` and `TRUNCATE`. The Admin dashboard has an
Audit Log page with filters by action, entity, admin, and date range. Tests: `tests/test_phase8_audit.py`.

## Transport and browser hardening
- Headers on every API response: `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
  `Permissions-Policy`, `Content-Security-Policy: default-src 'none'`, `Cache-Control: no-store`; HSTS in production.
- CORS limited to the configured origins, methods `GET POST PUT PATCH DELETE`, headers `Authorization, Content-Type`.
- Validation errors list the field and the problem but never echo the submitted value (which could be a password).
- Unhandled errors return `{"detail": "Internal server error"}`; details go to the server log only.
- Database constraint failures map to 409 (conflict) or 422 (value not allowed), never a stack trace.
- Search wildcards (`%`, `_`) are treated literally; all queries are parameterised through SQLAlchemy.
- Request strings are trimmed and NUL characters rejected before they reach PostgreSQL.
- Email uses verified TLS (STARTTLS or implicit TLS).
- The API refuses to start in production with default secrets (see `docs/DEPLOYMENT.md`).

## Known limitations and recommended follow-ups
- The mock SMS OTP is logged on the server; connect an SMS gateway before public launch.
- Failed-login lock-outs can be used to lock a victim's account for 15 minutes (a standard trade-off). Admin lock-outs are audited.
- PDF scanning is a heuristic; scripts hidden in compressed object streams are not detected. Add antivirus scanning (for example ClamAV) for production.
- No self-service "forgot password" flow yet (it needs a real email service); an admin must reset a forgotten password in the database.
- Per-IP rate limiting for the whole API should be done at the reverse proxy (nginx `limit_req`).
- Email sending failures are not retried automatically.
