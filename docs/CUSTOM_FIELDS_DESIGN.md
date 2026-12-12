# TaskFlow — Stage 3 Custom Fields Design

## 1. Schema Design
- **`custom_field_definitions`**: Normalized per-project field registry `(id, organization_id, project_id, name, field_key, field_type, description, is_required, options_json, is_archived, created_by_id, created_at, updated_at)` with `UNIQUE(project_id, field_key)` and snake_case key enforcement (`^[a-z][a-z0-9_]{1,63}$`).
- **`issue_custom_field_values`**: Normalized `(issue_id, field_id)` table storing strictly typed columns rather than unvalidated client JSON blobs:
  - `TEXT` -> `value_text` (max 5,000 chars)
  - `NUMBER` -> `value_number` (finite `float`, booleans rejected)
  - `DATE` -> `value_date` (`YYYY-MM-DD`)
  - `BOOLEAN` -> `value_boolean` (strict `bool`)
  - `SINGLE_SELECT` -> `value_text` (validated against `options_json["options"]`)
  - `MULTI_SELECT` -> `value_json` (deduplicated list of strings, all validated against `options_json["options"]`)
  - `URL` -> `value_text` (`urllib.parse.urlparse` requiring `http`/`https` scheme and non-empty `netloc`, max 2,048 chars — blocks `javascript:` payloads)

## 2. Integrity & Migration Safety
- **Required Field Enforcement:** On issue creation (`POST .../issues`), missing required active fields fail (`400 custom_field_required`). On `PUT /issues/{id}/custom-fields`, clearing a required field to `null` / `""` / `[]` is rejected.
- **No Silent Type Corruption:** Attempting `PATCH /custom-fields/{id}` to change `field_type` once any row exists in `issue_custom_field_values` is blocked (`409 custom_field_type_locked`).
- **Safe Deletion:** `DELETE /custom-fields/{id}` archives definitions referenced by existing issue values (`is_archived = true`) and hard-deletes unused definitions cleanly.
