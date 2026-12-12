# TaskFlow — Issue Hierarchy, Validation & Relationship Rules

## 1. Parent-Child Hierarchy (`issues.parent_id`)
Supported Stage 3 issue types: `EPIC`, `STORY`, `TASK`, `BUG`, `SUBTASK`.

| Child Type | Parent Requirement | Allowed Parent Types | Notes |
| :--- | :--- | :--- | :--- |
| `EPIC` | Must NOT have parent (`parent_id IS NULL`) | None | Top-level initiative/container. Guests cannot create EPICs (`403`). |
| `STORY` | Optional | `EPIC` only | Cannot have `STORY`, `TASK`, `BUG`, or `SUBTASK` as parent. |
| `TASK` | Optional | `EPIC` only | Cannot have `STORY`, `TASK`, `BUG`, or `SUBTASK` as parent. |
| `BUG` | Optional | `EPIC` only | Cannot have `STORY`, `TASK`, `BUG`, or `SUBTASK` as parent. |
| `SUBTASK` | **Required** (`parent_id IS NOT NULL`) | `STORY`, `TASK`, `BUG` | Cannot attach under `EPIC` or another `SUBTASK`. |

### Additional Hierarchy Integrity Checks
1. **Same Tenant & Same Project:** `parent.organization_id == child.organization_id` AND `parent.project_id == child.project_id` (`400 cross_project_hierarchy_denied` otherwise).
2. **Active Parent Only:** Cannot attach child issues under an archived or deleted parent (`400 parent_issue_archived`).
3. **Self-Parenting Blocked:** Enforced both in backend service validation (`400 self_parent_forbidden`) and PostgreSQL `CHECK (parent_id IS NULL OR parent_id <> id)`.
4. **Cycle Prevention:** Updating `parent_id` iteratively walks ancestor pointers with a visited set (`409 hierarchy_cycle_detected`).
5. **Type Change Child Compatibility:** Changing a parent issue's `issue_type` checks every existing active child and rejects incompatible transitions (`400 invalid_issue_hierarchy`).

## 2. Non-Hierarchical Issue Relationships (`issue_links`)
Supported semantic link types: `BLOCKS`, `IS_BLOCKED_BY`, `RELATES_TO`, `DUPLICATES`, `IS_DUPLICATED_BY`.

- **Canonical Storage:** Only one canonical row is stored per relationship pair to eliminate contradictory reciprocal records:
  - `B IS_BLOCKED_BY A` is normalized to `(source=A, target=B, link_type='BLOCKS')`.
  - `B IS_DUPLICATED_BY A` is normalized to `(source=A, target=B, link_type='DUPLICATES')`.
  - `A RELATES_TO B` is ordered canonically by `min(A, B) -> max(A, B)`.
- **Perspective Read:** `GET /issues/{id}/links` renders inbound `BLOCKS` as `IS_BLOCKED_BY` and inbound `DUPLICATES` as `IS_DUPLICATED_BY`.
- **Security:** Caller must hold `project:view` on **both** source and target issues; Guests never see linked issues in unauthorized projects.
