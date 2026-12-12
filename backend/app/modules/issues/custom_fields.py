from datetime import date
import math
from typing import Any, Optional
from urllib.parse import urlparse
import uuid
from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.modules.issues.history import record_issue_history
from app.modules.issues.models import CustomFieldDefinition, Issue, IssueCustomFieldValue
from app.modules.issues.schemas import (
    CustomFieldDefinitionCreateRequest,
    CustomFieldDefinitionRead,
    CustomFieldDefinitionUpdateRequest,
    IssueCustomFieldValueRead,
)
from app.modules.notifications.audit import record_audit_event
from app.modules.projects.dependencies import ProjectContext


def extract_field_value(defn: CustomFieldDefinition, val: Optional[IssueCustomFieldValue]) -> Any:
    if val is None:
        return None
    ft = defn.field_type
    if ft in ("TEXT", "SINGLE_SELECT", "URL"):
        return val.value_text
    if ft == "NUMBER":
        return val.value_number
    if ft == "DATE":
        return val.value_date.isoformat() if val.value_date else None
    if ft == "BOOLEAN":
        return val.value_boolean
    if ft == "MULTI_SELECT":
        return val.value_json
    return None


def validate_and_normalize_custom_value(defn: CustomFieldDefinition, raw: Any) -> dict[str, Any]:
    """Validate incoming value strictly against CustomFieldDefinition type & options."""
    cleared = {
        "value_text": None,
        "value_number": None,
        "value_date": None,
        "value_boolean": None,
        "value_json": None,
    }
    if raw is None or raw == "" or (isinstance(raw, list) and len(raw) == 0):
        if defn.is_required:
            raise AppError(
                f"Custom field '{defn.name}' is required",
                code="custom_field_required",
            )
        return cleared

    ft = defn.field_type
    opts = list((defn.options_json or {}).get("options", []))

    if ft == "TEXT":
        if not isinstance(raw, str):
            raise AppError(f"Field '{defn.field_key}' requires a text string", code="invalid_custom_field_value")
        text_val = raw.strip()
        if not text_val:
            if defn.is_required:
                raise AppError(f"Custom field '{defn.name}' is required", code="custom_field_required")
            return cleared
        if len(text_val) > 5000:
            raise AppError(f"Field '{defn.field_key}' exceeds 5000 characters", code="invalid_custom_field_value")
        return {**cleared, "value_text": text_val}

    if ft == "NUMBER":
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise AppError(f"Field '{defn.field_key}' requires a numeric value", code="invalid_custom_field_value")
        num = float(raw)
        if not math.isfinite(num):
            raise AppError(f"Field '{defn.field_key}' must be finite", code="invalid_custom_field_value")
        return {**cleared, "value_number": num}

    if ft == "DATE":
        if isinstance(raw, date):
            parsed = raw
        elif isinstance(raw, str):
            try:
                parsed = date.fromisoformat(raw.strip())
            except ValueError as exc:
                raise AppError(
                    f"Field '{defn.field_key}' requires ISO date YYYY-MM-DD",
                    code="invalid_custom_field_value",
                ) from exc
        else:
            raise AppError(
                f"Field '{defn.field_key}' requires ISO date YYYY-MM-DD",
                code="invalid_custom_field_value",
            )
        return {**cleared, "value_date": parsed}

    if ft == "BOOLEAN":
        if not isinstance(raw, bool):
            raise AppError(f"Field '{defn.field_key}' requires a boolean", code="invalid_custom_field_value")
        return {**cleared, "value_boolean": raw}

    if ft == "SINGLE_SELECT":
        if not isinstance(raw, str) or raw not in opts:
            raise AppError(
                f"Field '{defn.field_key}' must be one of: {', '.join(opts)}",
                code="invalid_custom_field_option",
            )
        return {**cleared, "value_text": raw}

    if ft == "MULTI_SELECT":
        if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
            raise AppError(
                f"Field '{defn.field_key}' requires a list of strings",
                code="invalid_custom_field_value",
            )
        deduped = list(dict.fromkeys(raw))
        invalid = [x for x in deduped if x not in opts]
        if invalid:
            raise AppError(
                f"Invalid option(s) for '{defn.field_key}': {', '.join(invalid)}",
                code="invalid_custom_field_option",
            )
        return {**cleared, "value_json": deduped}

    if ft == "URL":
        if not isinstance(raw, str):
            raise AppError(f"Field '{defn.field_key}' requires a URL string", code="invalid_custom_field_value")
        u = raw.strip()
        if len(u) > 2048:
            raise AppError(f"Field '{defn.field_key}' URL exceeds 2048 characters", code="invalid_custom_field_value")
        parsed_url = urlparse(u)
        if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
            raise AppError(
                f"Field '{defn.field_key}' must be a valid http(s) URL",
                code="invalid_custom_field_url",
            )
        return {**cleared, "value_text": u}

    raise AppError(f"Unsupported custom field type '{ft}'", code="invalid_custom_field_type")


class CustomFieldService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    @staticmethod
    def _to_read(defn: CustomFieldDefinition) -> CustomFieldDefinitionRead:
        return CustomFieldDefinitionRead(
            id=defn.id,
            organization_id=defn.organization_id,
            project_id=defn.project_id,
            name=defn.name,
            field_key=defn.field_key,
            field_type=defn.field_type,
            description=defn.description,
            is_required=defn.is_required,
            options=list((defn.options_json or {}).get("options", [])),
            is_archived=defn.is_archived,
            created_at=defn.created_at,
            updated_at=defn.updated_at,
        )

    @staticmethod
    def _clean_options(field_type: str, options: list[str]) -> list[str]:
        if field_type in ("SINGLE_SELECT", "MULTI_SELECT"):
            cleaned = [o.strip() for o in options if o and o.strip()]
            cleaned = list(dict.fromkeys(cleaned))
            if not cleaned:
                raise AppError(
                    f"{field_type} requires at least one option",
                    code="custom_field_options_required",
                )
            return cleaned
        return []

    async def list_definitions(
        self, pctx: ProjectContext, *, include_archived: bool = False
    ) -> list[CustomFieldDefinitionRead]:
        stmt = select(CustomFieldDefinition).where(CustomFieldDefinition.project_id == pctx.project.id)
        if not include_archived:
            stmt = stmt.where(CustomFieldDefinition.is_archived.is_(False))
        rows = (await self.db.execute(stmt.order_by(CustomFieldDefinition.created_at.asc()))).scalars().all()
        return [self._to_read(r) for r in rows]

    async def create_definition(
        self,
        pctx: ProjectContext,
        payload: CustomFieldDefinitionCreateRequest,
        request: Optional[Request] = None,
    ) -> CustomFieldDefinitionRead:
        if pctx.project.is_archived:
            raise AppError("Archived project cannot be modified", code="project_archived")

        dup = (
            await self.db.execute(
                select(CustomFieldDefinition).where(
                    CustomFieldDefinition.project_id == pctx.project.id,
                    CustomFieldDefinition.field_key == payload.field_key,
                )
            )
        ).scalar_one_or_none()
        if dup is not None:
            raise ConflictError("Custom field key already exists in this project", code="custom_field_key_exists")

        opts = self._clean_options(payload.field_type, payload.options)
        defn = CustomFieldDefinition(
            organization_id=pctx.org_ctx.organization.id,
            project_id=pctx.project.id,
            name=payload.name.strip(),
            field_key=payload.field_key,
            field_type=payload.field_type,
            description=payload.description.strip() if payload.description else None,
            is_required=payload.is_required,
            options_json={"options": opts} if opts else {},
            created_by_id=pctx.org_ctx.user.id,
        )
        self.db.add(defn)
        await self.db.flush()
        await record_audit_event(
            self.db,
            action="CUSTOM_FIELD_CREATED",
            resource_type="custom_field_definition",
            resource_id=str(defn.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id), "field_key": defn.field_key, "field_type": defn.field_type},
        )
        out = self._to_read(defn)
        await self.db.commit()
        return out

    async def update_definition(
        self,
        pctx: ProjectContext,
        field_id: uuid.UUID,
        payload: CustomFieldDefinitionUpdateRequest,
        request: Optional[Request] = None,
    ) -> CustomFieldDefinitionRead:
        if pctx.project.is_archived:
            raise AppError("Archived project cannot be modified", code="project_archived")
        defn = (
            await self.db.execute(
                select(CustomFieldDefinition).where(
                    CustomFieldDefinition.id == field_id,
                    CustomFieldDefinition.project_id == pctx.project.id,
                )
            )
        ).scalar_one_or_none()
        if defn is None:
            raise NotFoundError("Custom field definition not found", code="custom_field_not_found")

        value_count = int(
            (
                await self.db.execute(
                    select(func.count(IssueCustomFieldValue.id)).where(
                        IssueCustomFieldValue.field_id == defn.id
                    )
                )
            ).scalar_one()
        )
        if payload.field_type is not None and payload.field_type != defn.field_type:
            if value_count > 0:
                raise ConflictError(
                    "Cannot change custom field type when existing issue values are stored",
                    code="custom_field_type_locked",
                )
            defn.field_type = payload.field_type

        if payload.name is not None:
            defn.name = payload.name.strip()
        if "description" in payload.model_fields_set:
            defn.description = payload.description.strip() if payload.description else None
        if payload.is_required is not None:
            defn.is_required = payload.is_required
        if payload.is_archived is not None:
            defn.is_archived = payload.is_archived
        if payload.options is not None:
            cleaned = self._clean_options(defn.field_type, payload.options)
            defn.options_json = {"options": cleaned} if cleaned else {}

        await record_audit_event(
            self.db,
            action="CUSTOM_FIELD_UPDATED",
            resource_type="custom_field_definition",
            resource_id=str(defn.id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id), "field_key": defn.field_key},
        )
        out = self._to_read(defn)
        await self.db.commit()
        return out

    async def delete_definition(
        self,
        pctx: ProjectContext,
        field_id: uuid.UUID,
        request: Optional[Request] = None,
    ) -> dict[str, str]:
        if pctx.project.is_archived:
            raise AppError("Archived project cannot be modified", code="project_archived")
        defn = (
            await self.db.execute(
                select(CustomFieldDefinition).where(
                    CustomFieldDefinition.id == field_id,
                    CustomFieldDefinition.project_id == pctx.project.id,
                )
            )
        ).scalar_one_or_none()
        if defn is None:
            raise NotFoundError("Custom field definition not found", code="custom_field_not_found")

        value_count = int(
            (
                await self.db.execute(
                    select(func.count(IssueCustomFieldValue.id)).where(
                        IssueCustomFieldValue.field_id == defn.id
                    )
                )
            ).scalar_one()
        )
        if value_count > 0:
            defn.is_archived = True
            msg = "Custom field archived because existing issues reference it"
            action = "CUSTOM_FIELD_ARCHIVED"
        else:
            await self.db.delete(defn)
            msg = "Custom field deleted"
            action = "CUSTOM_FIELD_DELETED"

        await record_audit_event(
            self.db,
            action=action,
            resource_type="custom_field_definition",
            resource_id=str(field_id),
            organization_id=pctx.org_ctx.organization.id,
            actor_id=pctx.org_ctx.user.id,
            request=request,
            metadata={"project_id": str(pctx.project.id)},
        )
        await self.db.commit()
        return {"message": msg}

    async def apply_values_in_transaction(
        self,
        *,
        issue: Issue,
        values_by_key: dict[str, Any],
        actor_id: uuid.UUID,
        enforce_all_required: bool = False,
        record_history: bool = True,
    ) -> list[IssueCustomFieldValueRead]:
        defs = (
            await self.db.execute(
                select(CustomFieldDefinition)
                .where(
                    CustomFieldDefinition.project_id == issue.project_id,
                    CustomFieldDefinition.is_archived.is_(False),
                )
                .order_by(CustomFieldDefinition.created_at.asc())
            )
        ).scalars().all()
        def_by_key = {d.field_key: d for d in defs}

        unknown_keys = [k for k in values_by_key.keys() if k not in def_by_key]
        if unknown_keys:
            raise AppError(
                f"Unknown or archived custom field key(s): {', '.join(unknown_keys)}",
                code="unknown_custom_field",
            )

        existing_rows = (
            await self.db.execute(
                select(IssueCustomFieldValue).where(IssueCustomFieldValue.issue_id == issue.id)
            )
        ).scalars().all()
        existing_by_fid = {r.field_id: r for r in existing_rows}

        if enforce_all_required:
            for d in defs:
                if d.is_required:
                    if d.field_key not in values_by_key:
                        if d.id not in existing_by_fid or extract_field_value(d, existing_by_fid[d.id]) is None:
                            raise AppError(
                                f"Custom field '{d.name}' is required",
                                code="custom_field_required",
                            )

        for key, raw in values_by_key.items():
            defn = def_by_key[key]
            normalized = validate_and_normalize_custom_value(defn, raw)
            old_row = existing_by_fid.get(defn.id)
            old_val = extract_field_value(defn, old_row)

            if all(v is None for v in normalized.values()):
                if old_row is not None:
                    await self.db.delete(old_row)
                    existing_by_fid.pop(defn.id, None)
                    if record_history and old_val is not None:
                        await record_issue_history(
                            self.db,
                            organization_id=issue.organization_id,
                            project_id=issue.project_id,
                            issue_id=issue.id,
                            actor_id=actor_id,
                            event_type="CUSTOM_FIELD_CHANGED",
                            field_name=f"custom_field:{defn.field_key}",
                            old_value=str(old_val),
                            new_value=None,
                        )
                continue

            if old_row is None:
                row = IssueCustomFieldValue(
                    organization_id=issue.organization_id,
                    project_id=issue.project_id,
                    issue_id=issue.id,
                    field_id=defn.id,
                    **normalized,
                )
                self.db.add(row)
                existing_by_fid[defn.id] = row
            else:
                for col, col_val in normalized.items():
                    setattr(old_row, col, col_val)
                row = old_row

            new_val = extract_field_value(defn, row)
            if record_history and old_val != new_val:
                await record_issue_history(
                    self.db,
                    organization_id=issue.organization_id,
                    project_id=issue.project_id,
                    issue_id=issue.id,
                    actor_id=actor_id,
                    event_type="CUSTOM_FIELD_CHANGED",
                    field_name=f"custom_field:{defn.field_key}",
                    old_value=str(old_val) if old_val is not None else None,
                    new_value=str(new_val) if new_val is not None else None,
                )

        await self.db.flush()
        return [
            IssueCustomFieldValueRead(
                field_id=d.id,
                field_key=d.field_key,
                field_name=d.name,
                field_type=d.field_type,
                is_required=d.is_required,
                value=extract_field_value(d, existing_by_fid.get(d.id)),
            )
            for d in defs
        ]
