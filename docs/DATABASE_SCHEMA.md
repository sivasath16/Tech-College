# Database schema

*16 tables, generated from the SQLAlchemy models by `python -m scripts.export_db_docs`; do not edit by hand. Setup and backup instructions are in [DATABASE.md](DATABASE.md).*

## Relationships

```mermaid
erDiagram
    applications ||--o{ application_events : "application_id"
    applications ||--o{ interviews : "application_id"
    applications ||--o{ offer_letters : "application_id"
    jobs ||--o{ applications : "job_id"
    placement_drives ||--o{ drive_registrations : "drive_id"
    recruiters ||--o{ jobs : "recruiter_id"
    students ||--o{ applications : "student_id"
    students ||--o{ drive_registrations : "student_id"
    students ||--o{ student_documents : "student_id"
    users ||--o{ analytics_outputs : "uploaded_by"
    users ||--o{ announcements : "created_by"
    users ||--o{ audit_logs : "admin_id"
    users ||--o{ jobs : "verified_by"
    users ||--o{ notifications : "user_id"
    users ||--o{ recruiters : "user_id"
    users ||--o{ recruiters : "verified_by"
    users ||--o{ students : "user_id"
```

## Enumerated types

| Type | Values |
|---|---|
| `application_status` | APPLIED, SHORTLISTED, INTERVIEW_SCHEDULED, INTERVIEWED, SELECTED, REJECTED |
| `email_status` | PENDING, SENT, SKIPPED, FAILED |
| `job_type` | JOB, INTERNSHIP |
| `notification_kind` | NEW_JOB, NEW_DRIVE, APPLICATION_STATUS, INTERVIEW, INTERVIEW_REMINDER, DRIVE_REMINDER, OFFER, JOB_REVIEW, APPLICATION |
| `offer_status` | PENDING, ISSUED, ACCEPTED, DECLINED |
| `placement_status` | PLACED, NOT_PLACED |
| `registration_status` | REGISTERED, PRESENT, ABSENT |
| `role` | STUDENT, RECRUITER, ADMIN |
| `verification_status` | PENDING, APPROVED, REJECTED |

## `analytics_outputs`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `title` | varchar(200) | no |  |  |
| `description` | text | yes |  |  |
| `source` | varchar(200) | no |  |  |
| `approved_by` | varchar(150) | no |  |  |
| `metrics` | jsonb | no |  |  |
| `uploaded_by` | integer | no |  | → `users.id` |
| `created_at` | datetime | no | `now()` |  |

## `announcements`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `title` | varchar(200) | no |  |  |
| `body` | text | no |  |  |
| `created_by` | integer | yes |  | → `users.id` |
| `created_at` | datetime | no | `now()` |  |

## `application_events`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `application_id` | integer | no |  | → `applications.id` (on delete cascade), indexed |
| `from_status` | enum `application_status` | yes |  |  |
| `to_status` | enum `application_status` | no |  |  |
| `actor` | varchar(20) | no |  |  |
| `note` | varchar(255) | yes |  |  |
| `created_at` | datetime | no | `now()` |  |

## `applications`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `student_id` | integer | no |  | → `students.id` (on delete cascade), indexed |
| `job_id` | integer | no |  | → `jobs.id` (on delete cascade), indexed |
| `status` | enum `application_status` | no | `ApplicationStatus.APPLIED` |  |
| `applied_at` | datetime | no | `now()` |  |
| `updated_at` | datetime | no | `now()` |  |

- unique `uq_application_student_job` on (student_id, job_id)

## `audit_logs`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `admin_id` | integer | no |  | → `users.id` |
| `action` | varchar(100) | no |  |  |
| `entity_type` | varchar(50) | no |  |  |
| `entity_id` | integer | yes |  |  |
| `details` | jsonb | yes |  |  |
| `ip_address` | varchar(45) | yes |  |  |
| `created_at` | datetime | no | `now()` | indexed |

- **append-only**: triggers reject UPDATE, DELETE and TRUNCATE (installed by `create_all` and by migration `c7e4a9d21f10`)

## `drive_registrations`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `drive_id` | integer | no |  | → `placement_drives.id` (on delete cascade), indexed |
| `student_id` | integer | no |  | → `students.id` (on delete cascade), indexed |
| `status` | enum `registration_status` | no | `RegistrationStatus.REGISTERED` |  |
| `registered_at` | datetime | no | `now()` |  |
| `marked_at` | datetime | yes |  |  |

- unique `uq_drive_registration` on (drive_id, student_id)

## `interviews`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `application_id` | integer | no |  | → `applications.id` (on delete cascade), indexed |
| `scheduled_at` | datetime | no |  |  |
| `mode` | varchar(30) | no |  |  |
| `location` | varchar(200) | no |  |  |
| `notes` | text | yes |  |  |

## `jobs`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `recruiter_id` | integer | no |  | → `recruiters.id` (on delete cascade), indexed |
| `title` | varchar(200) | no |  |  |
| `job_type` | enum `job_type` | no | `JobType.JOB` |  |
| `description` | text | no |  |  |
| `location` | varchar(150) | no |  |  |
| `salary` | varchar(100) | yes |  |  |
| `required_skills` | array | no |  |  |
| `min_cgpa` | numeric(4, 2) | no | `0` |  |
| `eligible_departments` | array | no | `{}` |  |
| `deadline` | date | no |  |  |
| `is_active` | boolean | no | `True` |  |
| `verification_status` | enum `verification_status` | no | `VerificationStatus.PENDING` |  |
| `rejection_reason` | text | yes |  |  |
| `verified_by` | integer | yes |  | → `users.id` |
| `created_at` | datetime | no | `now()` |  |

- check `ck_jobs_min_cgpa`: `min_cgpa >= 0 AND min_cgpa <= 10`

## `notifications`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `user_id` | integer | no |  | → `users.id` (on delete cascade), indexed |
| `kind` | enum `notification_kind` | no |  |  |
| `title` | varchar(200) | no |  |  |
| `message` | text | no |  |  |
| `is_read` | boolean | no | `False` |  |
| `email_status` | enum `email_status` | no | `EmailStatus.SKIPPED` |  |
| `dedupe_key` | varchar(100) | yes |  |  |
| `created_at` | datetime | no | `now()` |  |

- unique `uq_notification_dedupe` on (user_id, dedupe_key)

## `offer_letters`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `application_id` | integer | no |  | → `applications.id` (on delete cascade), unique |
| `status` | enum `offer_status` | no | `OfferStatus.PENDING` |  |
| `package` | varchar(100) | yes |  |  |
| `joining_date` | date | yes |  |  |
| `file_path` | varchar(255) | yes |  |  |
| `updated_at` | datetime | no | `now()` |  |

## `otp_verifications`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `mobile` | varchar(15) | no |  | indexed |
| `code_hash` | varchar(64) | no |  |  |
| `expires_at` | datetime | no |  |  |
| `attempts` | integer | no | `0` |  |
| `verified` | boolean | no | `False` |  |
| `consumed` | boolean | no | `False` |  |
| `created_at` | datetime | no | `now()` |  |

## `placement_drives`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `title` | varchar(200) | no |  |  |
| `company_name` | varchar(200) | no |  |  |
| `description` | text | no |  |  |
| `venue` | varchar(200) | no |  |  |
| `drive_date` | datetime | no |  |  |
| `min_cgpa` | numeric(4, 2) | no | `0` |  |
| `departments` | array | no |  |  |
| `created_at` | datetime | no | `now()` |  |

- check `ck_drives_min_cgpa`: `min_cgpa >= 0 AND min_cgpa <= 10`

## `recruiters`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `user_id` | integer | no |  | → `users.id` (on delete cascade), unique |
| `company_name` | varchar(200) | no |  |  |
| `contact_person` | varchar(150) | no |  |  |
| `phone` | varchar(15) | no |  |  |
| `company_profile` | text | no |  |  |
| `logo_path` | varchar(255) | yes |  |  |
| `verification_status` | enum `verification_status` | no | `VerificationStatus.PENDING` |  |
| `rejection_reason` | text | yes |  |  |
| `verified_by` | integer | yes |  | → `users.id` |

## `student_documents`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `student_id` | integer | no |  | → `students.id` (on delete cascade), indexed |
| `title` | varchar(150) | no |  |  |
| `original_name` | varchar(255) | no |  |  |
| `path` | varchar(255) | no |  |  |
| `created_at` | datetime | no | `now()` |  |

## `students`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `user_id` | integer | no |  | → `users.id` (on delete cascade), unique |
| `college_id` | varchar(50) | no |  | unique |
| `full_name` | varchar(150) | no |  |  |
| `mobile` | varchar(15) | no |  |  |
| `department` | varchar(100) | no |  |  |
| `tenth_percent` | numeric(5, 2) | no |  |  |
| `twelfth_percent` | numeric(5, 2) | no |  |  |
| `degree_cgpa` | numeric(4, 2) | no |  |  |
| `skills` | array | no |  |  |
| `certifications` | text | yes |  |  |
| `resume_path` | varchar(255) | yes |  |  |
| `placement_status` | enum `placement_status` | no | `PlacementStatus.NOT_PLACED` |  |
| `is_verified` | boolean | no | `False` |  |

- check `ck_students_cgpa`: `degree_cgpa >= 0 AND degree_cgpa <= 10`
- check `ck_students_tenth`: `tenth_percent >= 0 AND tenth_percent <= 100`
- check `ck_students_twelfth`: `twelfth_percent >= 0 AND twelfth_percent <= 100`

## `users`

| Column | Type | Null | Default | Notes |
|---|---|---|---|---|
| `id` | integer | no |  | primary key |
| `email` | varchar(255) | no |  | unique |
| `password_hash` | varchar(255) | no |  |  |
| `role` | enum `role` | no |  |  |
| `is_active` | boolean | no | `False` |  |
| `token_version` | integer | no | `0` |  |
| `failed_logins` | integer | no | `0` |  |
| `locked_until` | datetime | yes |  |  |
| `created_at` | datetime | no | `now()` |  |
