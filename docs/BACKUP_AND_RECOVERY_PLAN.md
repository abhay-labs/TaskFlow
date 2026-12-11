# TaskFlow — Backup and Recovery Plan

## 1. Target Objectives (Not Yet Achieved Until Proven by Drills)
- **Target RPO:** `<= 15 minutes` (via PostgreSQL WAL archiving + Hot Standby streaming replication).
- **Target RTO:** `< 30 minutes` for Hot Standby promotion; `< 2 hours` for full cold host rebuild.

> **Verification Policy:** These RPO and RTO figures are **target objectives only**. They must **not** be reported as achieved until actual automated backup restoration and primary-to-standby failover drills have been executed and the measured timings are recorded below.

## 2. Encrypted Backup Scope
1. **PostgreSQL (Primary + Standby):**
   - Continuous WAL shipping + daily `02:00 UTC` encrypted `pg_dump -Fc` / physical base backup (`age` or GPG AES-256) pushed to off-host storage.
2. **MinIO Private Attachments:**
   - Bucket versioning enabled (`mc version enable`) + nightly encrypted mirror to off-host storage.
3. **Configuration & Secrets:**
   - Version-controlled compose/Nginx configs; secrets stored in vault separately from DB archives.

## 3. Drill & Measurement Log
| Drill Date | Scenario | Measured RPO | Measured RTO | Outcome & Notes |
| :--- | :--- | :---: | :---: | :--- |
| *Pending Stage 8* | Encrypted `pg_dump` + WAL restore drill | *TBD* | *TBD* | Not yet executed |
| *Pending Stage 8* | PostgreSQL Primary → Standby failover drill | *TBD* | *TBD* | Not yet executed |
