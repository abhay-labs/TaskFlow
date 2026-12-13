import hashlib
import json
import logging
from typing import Any, Optional
import uuid
from app.database.redis import get_redis

logger = logging.getLogger("taskflow.reports.cache")

REPORT_CACHE_TTL_SECONDS = 60
SPRINT_REPORT_CACHE_TTL_SECONDS = 120


class ReportsCache:
    """Tenant-safe Redis cache with per-org/per-project generation invalidation and strict RBAC partitioning."""

    @staticmethod
    def org_perm_gen_key(organization_id: uuid.UUID) -> str:
        return f"taskflow:reports:gen:v2:org:{organization_id}:perm"

    @staticmethod
    def org_data_gen_key(organization_id: uuid.UUID) -> str:
        return f"taskflow:reports:gen:v2:org:{organization_id}:data"

    @staticmethod
    def project_gen_key(organization_id: uuid.UUID, project_id: uuid.UUID) -> str:
        return f"taskflow:reports:gen:v2:org:{organization_id}:proj:{project_id}"

    @staticmethod
    def build_access_fingerprint(
        *,
        user_id: uuid.UUID,
        org_role: Optional[str],
        is_superadmin: bool,
        project_role: Optional[str] = None,
    ) -> str:
        # Org admins/owners/superadmins share one non-private-restricted view inside the org.
        # Regular members and guests may have distinct private project / board memberships, so isolate per user.
        if is_superadmin or org_role in {"ORG_OWNER", "ORG_ADMIN"}:
            return f"privileged:{org_role or 'SUPER_ADMIN'}"
        if project_role == "GUEST" or org_role == "GUEST":
            return f"guest:{user_id}"
        return f"member:{user_id}:{org_role or 'MEMBER'}:{project_role or 'NONE'}"

    @classmethod
    async def get_generation_token(
        cls,
        *,
        organization_id: uuid.UUID,
        project_id: Optional[uuid.UUID] = None,
        include_org_data: bool = False,
    ) -> Optional[str]:
        """Fetch current Redis generation token; returns None when Redis is unreachable (fail-safe bypass)."""
        try:
            client = await get_redis()
            if project_id is not None:
                keys = [
                    cls.org_perm_gen_key(organization_id),
                    cls.project_gen_key(organization_id, project_id),
                ]
                if include_org_data:
                    keys.append(cls.org_data_gen_key(organization_id))
                vals = await client.mget(keys)
                perm_v = int(vals[0] or 0)
                proj_v = int(vals[1] or 0)
                if include_org_data:
                    data_v = int(vals[2] or 0)
                    return f"op{perm_v}_od{data_v}_pr{proj_v}"
                return f"op{perm_v}_pr{proj_v}"

            vals = await client.mget(
                [cls.org_perm_gen_key(organization_id), cls.org_data_gen_key(organization_id)]
            )
            perm_v = int(vals[0] or 0)
            data_v = int(vals[1] or 0)
            return f"op{perm_v}_od{data_v}"
        except Exception as exc:
            logger.debug("Report generation lookup failed (bypassing cache): %s", type(exc).__name__)
            return None

    @classmethod
    async def invalidate_org_reports(
        cls,
        organization_id: uuid.UUID,
        *,
        permissions_changed: bool = False,
    ) -> None:
        """Advance org generation counters after committed org/team/membership mutations."""
        try:
            client = await get_redis()
            await client.incr(cls.org_data_gen_key(organization_id))
            if permissions_changed:
                await client.incr(cls.org_perm_gen_key(organization_id))
        except Exception as exc:
            logger.warning("Org report cache invalidation skipped: %s", type(exc).__name__)

    @classmethod
    async def invalidate_project_reports(
        cls,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
    ) -> None:
        """Advance project + org-rollup generation counters without touching sibling projects."""
        try:
            client = await get_redis()
            await client.incr(cls.project_gen_key(organization_id, project_id))
            await client.incr(cls.org_data_gen_key(organization_id))
        except Exception as exc:
            logger.warning("Project report cache invalidation skipped: %s", type(exc).__name__)

    @staticmethod
    def build_key(
        *,
        organization_id: uuid.UUID,
        scope_id: str,
        report_name: str,
        access_fingerprint: str,
        params_dict: dict[str, Any],
        generation: str = "0",
    ) -> str:
        canonical = json.dumps(params_dict, sort_keys=True, separators=(",", ":"), default=str)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]
        return (
            f"taskflow:reports:v2:{organization_id}:{scope_id}:{report_name}"
            f":{access_fingerprint}:g={generation}:{digest}"
        )

    @staticmethod
    async def get_json(key: str) -> Optional[str]:
        try:
            client = await get_redis()
            return await client.get(key)
        except Exception as exc:
            logger.debug("Report cache read skipped: %s", type(exc).__name__)
            return None

    @staticmethod
    async def set_json(key: str, payload_json: str, *, ttl_seconds: int = REPORT_CACHE_TTL_SECONDS) -> None:
        try:
            client = await get_redis()
            await client.setex(key, ttl_seconds, payload_json)
        except Exception as exc:
            logger.debug("Report cache write skipped: %s", type(exc).__name__)
