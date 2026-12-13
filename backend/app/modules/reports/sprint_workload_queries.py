from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Literal, Optional
import uuid
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.exceptions import ForbiddenError, NotFoundError
from app.core.permissions import OrgPermission, ProjectPermission, org_role_has_permission
from app.modules.auth.models import User
from app.modules.boards.models import Board
from app.modules.boards.service import BoardService
from app.modules.issues.models import Issue, IssueHistory, IssueLink
from app.modules.organizations.dependencies import OrganizationContext
from app.modules.projects.dependencies import load_project_context
from app.modules.reports.queries import (
    PRIORITY_ORDER,
    _ensure_utc,
    fetch_filtered_issue_rows,
    get_accessible_projects,
    load_workflow_status_maps,
    resolve_authorized_team_member_ids,
    resolve_status_meta,
)
from app.modules.reports.schemas import (
    AssigneeWorkloadItem,
    AssigneeWorkloadReportRead,
    PriorityDistributionItem,
    ReportFilterParams,
    SprintBurndownPoint,
    SprintBurndownReportRead,
    SprintProgressReportRead,
    SprintVelocityItem,
    SprintVelocityReportRead,
    TeamWorkloadItem,
    TeamWorkloadReportRead,
)
from app.modules.sprints.models import Sprint, SprintIssue
from app.modules.teams.models import Team, TeamMember


async def _load_board_checked(
    db: AsyncSession, org_ctx: OrganizationContext, board_id: uuid.UUID
):
    board = (
        await db.execute(
            select(Board)
            .options(selectinload(Board.memberships))
            .where(Board.id == board_id, Board.organization_id == org_ctx.organization.id)
        )
    ).scalar_one_or_none()
    if board is None:
        raise NotFoundError("Board not found", code="board_not_found")
    pctx = await load_project_context(org_ctx, board.project_id, db, ProjectPermission.VIEW_REPORTS)
    await BoardService(db).assert_board_access(pctx, board)
    return board, pctx


async def _load_sprint_and_board_checked(
    db: AsyncSession, org_ctx: OrganizationContext, sprint_id: uuid.UUID
):
    sprint = (
        await db.execute(
            select(Sprint).where(
                Sprint.id == sprint_id,
                Sprint.organization_id == org_ctx.organization.id,
            )
        )
    ).scalar_one_or_none()
    if sprint is None:
        raise NotFoundError("Sprint not found", code="sprint_not_found")
    board, pctx = await _load_board_checked(db, org_ctx, sprint.board_id)
    return sprint, board, pctx


def _dedupe_sprint_snapshots(snaps: list[SprintIssue]) -> list[SprintIssue]:
    # Preserve deterministic latest snapshot record per issue_id to avoid double-counting.
    by_issue: dict[uuid.UUID, SprintIssue] = {}
    for sn in sorted(snaps, key=lambda s: _ensure_utc(s.added_at)):
        by_issue[sn.issue_id] = sn
    return list(by_issue.values())


async def compute_sprint_velocity(
    db: AsyncSession,
    org_ctx: OrganizationContext,
    board_id: uuid.UUID,
    *,
    limit: int = 10,
    include_active: bool = True,
) -> SprintVelocityReportRead:
    board, pctx = await _load_board_checked(db, org_ctx, board_id)
    statuses = ["COMPLETED", "ACTIVE"] if include_active else ["COMPLETED"]
    sprints = list(
        (
            await db.execute(
                select(Sprint)
                .where(
                    Sprint.organization_id == org_ctx.organization.id,
                    Sprint.board_id == board.id,
                    Sprint.status.in_(statuses),
                )
                .order_by(Sprint.started_at.desc().nullslast(), Sprint.created_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    sprints.reverse()  # chronological order

    if not sprints:
        return SprintVelocityReportRead(
            board_id=board.id,
            board_name=board.name,
            project_id=pctx.project.id,
            completed_sprints_count=0,
            average_velocity_points=0.0,
            average_velocity_issues=0.0,
            items=[],
        )

    sprint_ids = [s.id for s in sprints]
    snaps_all = list(
        (
            await db.execute(
                select(SprintIssue).where(
                    SprintIssue.organization_id == org_ctx.organization.id,
                    SprintIssue.sprint_id.in_(sprint_ids),
                )
            )
        )
        .scalars()
        .all()
    )
    snaps_by_sprint: dict[uuid.UUID, list[SprintIssue]] = defaultdict(list)
    all_issue_ids: set[uuid.UUID] = set()
    for sn in snaps_all:
        snaps_by_sprint[sn.sprint_id].append(sn)
        all_issue_ids.add(sn.issue_id)

    # Load live issues referenced by ACTIVE sprints (or fallback for un-snapshotted completed rows)
    live_issues_rows = (
        (
            await db.execute(
                select(
                    Issue.id,
                    Issue.sprint_id,
                    Issue.status,
                    Issue.status_id,
                    Issue.story_points,
                    Issue.deleted_at,
                    Issue.is_archived,
                ).where(
                    Issue.organization_id == org_ctx.organization.id,
                    Issue.project_id == pctx.project.id,
                    (Issue.id.in_(all_issue_ids) if all_issue_ids else Issue.sprint_id.in_(sprint_ids))
                    | Issue.sprint_id.in_(sprint_ids),
                )
            )
        ).all()
    )
    live_by_id = {r.id: r for r in live_issues_rows}
    by_id, by_proj_key, _ip, _dn = await load_workflow_status_maps(
        db, org_ctx.organization.id, [pctx.project.id]
    )

    items: list[SprintVelocityItem] = []
    completed_pts_samples: list[float] = []
    completed_iss_samples: list[int] = []

    for sp in sprints:
        deduped = _dedupe_sprint_snapshots(snaps_by_sprint.get(sp.id, []))
        started_utc = _ensure_utc(sp.started_at) if sp.started_at else None

        committed_issues = 0
        completed_issues = 0
        planned_points = 0.0
        total_scope_points = 0.0
        completed_points = 0.0
        unestimated_issues = 0
        scope_added = 0
        scope_removed = 0

        seen_issue_ids: set[uuid.UUID] = set()
        for sn in deduped:
            seen_issue_ids.add(sn.issue_id)
            live = live_by_id.get(sn.issue_id)
            if live is not None and live.deleted_at is not None:
                continue
            added_utc = _ensure_utc(sn.added_at)
            was_added_after_start = bool(started_utc and added_utc > started_utc + timedelta(minutes=1))

            if sn.removed_at is not None:
                scope_removed += 1
                # If removed mid-sprint after start, it still counted as part of initial commitment
                if started_utc and added_utc <= started_utc + timedelta(minutes=1):
                    pts_snap = float(
                        sn.story_points_snapshot
                        if sn.story_points_snapshot is not None
                        else (live.story_points if live else 0.0) or 0.0
                    )
                    planned_points += pts_snap
                continue

            if was_added_after_start:
                scope_added += 1

            pts = (
                sn.story_points_snapshot
                if sp.status == "COMPLETED" and sn.story_points_snapshot is not None
                else (live.story_points if live is not None else sn.story_points_snapshot)
            )
            pts_val = float(pts or 0.0)
            if pts is None:
                unestimated_issues += 1

            committed_issues += 1
            total_scope_points += pts_val
            if not was_added_after_start:
                planned_points += pts_val

            if sp.status == "COMPLETED":
                is_done = sn.outcome_category == "DONE"
            else:
                if live is not None and not live.is_archived:
                    _sk, _sn, cat, _c, _p = resolve_status_meta(
                        project_id=pctx.project.id,
                        status_id=live.status_id,
                        status_key=live.status,
                        by_id=by_id,
                        by_proj_key=by_proj_key,
                    )
                    is_done = cat == "DONE"
                else:
                    is_done = False

            if is_done:
                completed_issues += 1
                completed_points += pts_val

        # Include any active-sprint issue assigned directly via Issue.sprint_id missing a SprintIssue row
        if sp.status == "ACTIVE":
            for live in live_issues_rows:
                if (
                    live.sprint_id == sp.id
                    and live.id not in seen_issue_ids
                    and live.deleted_at is None
                    and not live.is_archived
                ):
                    committed_issues += 1
                    pts_val = float(live.story_points or 0.0)
                    if live.story_points is None:
                        unestimated_issues += 1
                    total_scope_points += pts_val
                    planned_points += pts_val
                    _sk, _sn, cat, _c, _p = resolve_status_meta(
                        project_id=pctx.project.id,
                        status_id=live.status_id,
                        status_key=live.status,
                        by_id=by_id,
                        by_proj_key=by_proj_key,
                    )
                    if cat == "DONE":
                        completed_issues += 1
                        completed_points += pts_val

        comp_pct = (
            round((completed_points / total_scope_points) * 100.0, 2)
            if total_scope_points > 0
            else (round((completed_issues / committed_issues) * 100.0, 2) if committed_issues > 0 else 0.0)
        )
        items.append(
            SprintVelocityItem(
                sprint_id=sp.id,
                sprint_name=sp.name,
                status=sp.status,
                start_date=sp.start_date,
                end_date=sp.end_date,
                started_at=sp.started_at,
                completed_at=sp.completed_at,
                committed_issues=committed_issues,
                completed_issues=completed_issues,
                planned_points=round(planned_points, 2),
                committed_points=round(total_scope_points, 2),
                completed_points=round(completed_points, 2),
                unestimated_issues=unestimated_issues,
                scope_added_issues=scope_added,
                scope_removed_issues=scope_removed,
                completion_percent=comp_pct,
            )
        )
        if sp.status == "COMPLETED":
            completed_pts_samples.append(completed_points)
            completed_iss_samples.append(completed_issues)

    n_done = len(completed_pts_samples)
    return SprintVelocityReportRead(
        board_id=board.id,
        board_name=board.name,
        project_id=pctx.project.id,
        completed_sprints_count=n_done,
        average_velocity_points=round(sum(completed_pts_samples) / n_done, 2) if n_done > 0 else 0.0,
        average_velocity_issues=round(sum(completed_iss_samples) / n_done, 2) if n_done > 0 else 0.0,
        items=items,
    )


async def compute_sprint_burndown(
    db: AsyncSession,
    org_ctx: OrganizationContext,
    sprint_id: uuid.UUID,
) -> SprintBurndownReportRead:
    sprint, board, pctx = await _load_sprint_and_board_checked(db, org_ctx, sprint_id)
    snaps = _dedupe_sprint_snapshots(
        list(
            (
                await db.execute(
                    select(SprintIssue).where(
                        SprintIssue.organization_id == org_ctx.organization.id,
                        SprintIssue.sprint_id == sprint.id,
                    )
                )
            )
            .scalars()
            .all()
        )
    )
    issue_ids = {s.issue_id for s in snaps}

    # Include live issues currently in sprint if un-snapshotted
    live_rows = (
        await db.execute(
            select(
                Issue.id,
                Issue.sprint_id,
                Issue.status,
                Issue.status_id,
                Issue.story_points,
                Issue.created_at,
                Issue.deleted_at,
                Issue.is_archived,
            ).where(
                Issue.organization_id == org_ctx.organization.id,
                Issue.project_id == pctx.project.id,
                (Issue.id.in_(issue_ids) if issue_ids else Issue.sprint_id == sprint.id)
                | (Issue.sprint_id == sprint.id),
            )
        )
    ).all()
    live_by_id = {r.id: r for r in live_rows}
    for r in live_rows:
        if r.sprint_id == sprint.id and r.deleted_at is None:
            issue_ids.add(r.id)

    by_id, by_proj_key, _ip, _dn = await load_workflow_status_maps(
        db, org_ctx.organization.id, [pctx.project.id]
    )

    if sprint.status == "PLANNED" or sprint.started_at is None:
        # Do not fabricate burn history before a sprint actually starts
        active_snaps = [s for s in snaps if s.removed_at is None]
        pts = 0.0
        cnt = 0
        seen = set()
        for sn in active_snaps:
            live = live_by_id.get(sn.issue_id)
            if live and live.deleted_at is not None:
                continue
            seen.add(sn.issue_id)
            cnt += 1
            pts += float(
                (live.story_points if live else sn.story_points_snapshot) or 0.0
            )
        for r in live_rows:
            if r.sprint_id == sprint.id and r.id not in seen and r.deleted_at is None:
                cnt += 1
                pts += float(r.story_points or 0.0)
        return SprintBurndownReportRead(
            sprint_id=sprint.id,
            sprint_name=sprint.name,
            sprint_status=sprint.status,
            board_id=board.id,
            board_name=board.name,
            start_date=sprint.start_date,
            end_date=sprint.end_date,
            is_started=False,
            initial_points=round(pts, 2),
            initial_issues=cnt,
            remaining_points=round(pts, 2),
            remaining_issues=cnt,
            series=[],
        )

    start_utc = _ensure_utc(sprint.started_at)
    start_day = sprint.start_date or start_utc.date()
    end_day_planned = sprint.end_date or (start_day + timedelta(days=13))
    today_utc = datetime.now(timezone.utc).date()
    if sprint.status == "COMPLETED" and sprint.completed_at is not None:
        actual_last_day = max(start_day, _ensure_utc(sprint.completed_at).date())
    elif sprint.status == "CANCELLED" and sprint.cancelled_at is not None:
        actual_last_day = max(start_day, _ensure_utc(sprint.cancelled_at).date())
    else:
        actual_last_day = max(start_day, min(today_utc, end_day_planned))
    chart_last_day = max(actual_last_day, end_day_planned)

    # Fetch chronological STATUS_CHANGED history for all candidate sprint issues
    hist_by_issue: dict[uuid.UUID, list[tuple[datetime, Optional[str], Optional[str]]]] = defaultdict(list)
    if issue_ids:
        hist_rows = (
            await db.execute(
                select(
                    IssueHistory.issue_id,
                    IssueHistory.created_at,
                    IssueHistory.old_value,
                    IssueHistory.new_value,
                )
                .where(
                    IssueHistory.organization_id == org_ctx.organization.id,
                    IssueHistory.issue_id.in_(issue_ids),
                    IssueHistory.event_type == "STATUS_CHANGED",
                )
                .order_by(IssueHistory.created_at.asc())
            )
        ).all()
        for iid, ts, old_v, new_v in hist_rows:
            hist_by_issue[iid].append((_ensure_utc(ts), old_v, new_v))

    def _status_at(iid: uuid.UUID, as_of: datetime) -> str:
        live = live_by_id.get(iid)
        events = hist_by_issue.get(iid, [])
        status_key: Optional[str] = None
        for ts, old_v, new_v in events:
            if ts <= as_of:
                status_key = new_v
            else:
                if status_key is None and old_v:
                    status_key = old_v
                break
        if status_key is None:
            status_key = live.status if live is not None else "OPEN"
        _sk, _sn, category, _c, _p = resolve_status_meta(
            project_id=pctx.project.id,
            status_id=None,
            status_key=status_key,
            by_id=by_id,
            by_proj_key=by_proj_key,
        )
        return category

    # Normalize membership intervals per issue
    members: list[dict[str, Any]] = []
    seen_ids: set[uuid.UUID] = set()
    for sn in snaps:
        live = live_by_id.get(sn.issue_id)
        if live is not None and live.deleted_at is not None:
            continue
        seen_ids.add(sn.issue_id)
        pts_val = float(
            sn.story_points_snapshot
            if sn.story_points_snapshot is not None
            else (live.story_points if live else 0.0) or 0.0
        )
        members.append(
            {
                "issue_id": sn.issue_id,
                "added_at": _ensure_utc(sn.added_at),
                "removed_at": _ensure_utc(sn.removed_at) if sn.removed_at else None,
                "points": pts_val,
            }
        )
    for r in live_rows:
        if r.sprint_id == sprint.id and r.id not in seen_ids and r.deleted_at is None:
            members.append(
                {
                    "issue_id": r.id,
                    "added_at": min(_ensure_utc(r.created_at), start_utc),
                    "removed_at": None,
                    "points": float(r.story_points or 0.0),
                }
            )

    # Initial commitment at start_utc (+60s grace for start_sprint snapshot creation)
    start_cutoff = start_utc + timedelta(seconds=60)
    init_members = [
        m
        for m in members
        if m["added_at"] <= start_cutoff and (m["removed_at"] is None or m["removed_at"] > start_cutoff)
    ]
    initial_points = round(sum(m["points"] for m in init_members), 2)
    initial_issues = len(init_members)

    total_span_days = max(1, (end_day_planned - start_day).days)
    series: list[SprintBurndownPoint] = []

    cur_day = start_day
    latest_remaining_pts = initial_points
    latest_remaining_cnt = initial_issues
    while cur_day <= chart_last_day:
        elapsed_idx = (cur_day - start_day).days
        ideal_ratio = max(0.0, 1.0 - (elapsed_idx / total_span_days))
        ideal_pts = round(initial_points * ideal_ratio, 2)
        ideal_cnt = round(initial_issues * ideal_ratio, 2)

        if cur_day <= actual_last_day:
            day_start_dt = datetime.combine(cur_day, time.min, tzinfo=timezone.utc)
            day_end_dt = datetime.combine(cur_day, time.max, tzinfo=timezone.utc)
            rem_pts = 0.0
            rem_cnt = 0
            done_today = 0
            added_today = 0
            removed_today = 0

            for m in members:
                if day_start_dt <= m["added_at"] <= day_end_dt and m["added_at"] > start_cutoff:
                    added_today += 1
                if m["removed_at"] and day_start_dt <= m["removed_at"] <= day_end_dt:
                    removed_today += 1
                in_sprint_eod = m["added_at"] <= day_end_dt and (
                    m["removed_at"] is None or m["removed_at"] > day_end_dt
                )
                if not in_sprint_eod:
                    continue
                cat_eod = _status_at(m["issue_id"], day_end_dt)
                if cat_eod != "DONE":
                    rem_pts += m["points"]
                    rem_cnt += 1
                else:
                    # Check if transitioned to DONE during this day
                    for ts, _ov, _nv in hist_by_issue.get(m["issue_id"], []):
                        if day_start_dt <= ts <= day_end_dt:
                            if _status_at(m["issue_id"], ts) == "DONE":
                                done_today += 1
                                break

            latest_remaining_pts = round(rem_pts, 2)
            latest_remaining_cnt = rem_cnt
            series.append(
                SprintBurndownPoint(
                    day=cur_day,
                    ideal_remaining_points=ideal_pts,
                    actual_remaining_points=latest_remaining_pts,
                    ideal_remaining_issues=ideal_cnt,
                    actual_remaining_issues=rem_cnt,
                    scope_added_issues=added_today,
                    scope_removed_issues=removed_today,
                    completed_on_day=done_today,
                )
            )
        else:
            # Future planned days carry ideal curve only (actual_remaining stays None)
            series.append(
                SprintBurndownPoint(
                    day=cur_day,
                    ideal_remaining_points=ideal_pts,
                    actual_remaining_points=None,
                    ideal_remaining_issues=ideal_cnt,
                    actual_remaining_issues=None,
                    scope_added_issues=0,
                    scope_removed_issues=0,
                    completed_on_day=0,
                )
            )
        cur_day += timedelta(days=1)

    return SprintBurndownReportRead(
        sprint_id=sprint.id,
        sprint_name=sprint.name,
        sprint_status=sprint.status,
        board_id=board.id,
        board_name=board.name,
        start_date=sprint.start_date,
        end_date=sprint.end_date,
        is_started=True,
        initial_points=initial_points,
        initial_issues=initial_issues,
        remaining_points=latest_remaining_pts,
        remaining_issues=latest_remaining_cnt,
        series=series,
    )


async def compute_sprint_progress(
    db: AsyncSession,
    org_ctx: OrganizationContext,
    sprint_id: uuid.UUID,
) -> SprintProgressReportRead:
    sprint, board, pctx = await _load_sprint_and_board_checked(db, org_ctx, sprint_id)
    snaps = _dedupe_sprint_snapshots(
        list(
            (
                await db.execute(
                    select(SprintIssue).where(
                        SprintIssue.organization_id == org_ctx.organization.id,
                        SprintIssue.sprint_id == sprint.id,
                    )
                )
            )
            .scalars()
            .all()
        )
    )
    by_id, by_proj_key, _ip, _dn = await load_workflow_status_maps(
        db, org_ctx.organization.id, [pctx.project.id]
    )

    started_utc = _ensure_utc(sprint.started_at) if sprint.started_at else None
    scope_added = 0
    scope_removed = 0
    active_ids: set[uuid.UUID] = set()
    snap_by_id: dict[uuid.UUID, SprintIssue] = {}

    for sn in snaps:
        if sn.removed_at is not None:
            scope_removed += 1
            continue
        if started_utc and _ensure_utc(sn.added_at) > started_utc + timedelta(minutes=1):
            scope_added += 1
        active_ids.add(sn.issue_id)
        snap_by_id[sn.issue_id] = sn

    live_rows = (
        await db.execute(
            select(Issue).where(
                Issue.organization_id == org_ctx.organization.id,
                Issue.project_id == pctx.project.id,
                Issue.deleted_at.is_(None),
                (Issue.id.in_(active_ids) if active_ids else Issue.sprint_id == sprint.id)
                | (Issue.sprint_id == sprint.id),
            )
        )
    ).scalars().all()
    live_by_id = {r.id: r for r in live_rows}

    all_member_ids = set(active_ids) | {r.id for r in live_rows if r.sprint_id == sprint.id}

    # Find blocked issues via BLOCKS links where blocker is not DONE
    blocked_ids: set[uuid.UUID] = set()
    if all_member_ids:
        link_rows = (
            await db.execute(
                select(IssueLink.source_issue_id, IssueLink.target_issue_id, IssueLink.link_type).where(
                    IssueLink.organization_id == org_ctx.organization.id,
                    IssueLink.target_issue_id.in_(all_member_ids)
                    | IssueLink.source_issue_id.in_(all_member_ids),
                    IssueLink.link_type.in_(["BLOCKS", "IS_BLOCKED_BY"]),
                )
            )
        ).all()
        blocker_ids_to_check: set[uuid.UUID] = set()
        candidate_pairs: list[tuple[uuid.UUID, uuid.UUID]] = []
        for src, tgt, ltype in link_rows:
            if ltype == "BLOCKS" and tgt in all_member_ids:
                candidate_pairs.append((tgt, src))
                blocker_ids_to_check.add(src)
            elif ltype == "IS_BLOCKED_BY" and src in all_member_ids:
                candidate_pairs.append((src, tgt))
                blocker_ids_to_check.add(tgt)
        if blocker_ids_to_check:
            blocker_rows = (
                await db.execute(
                    select(Issue.id, Issue.project_id, Issue.status, Issue.status_id).where(
                        Issue.organization_id == org_ctx.organization.id,
                        Issue.id.in_(blocker_ids_to_check),
                        Issue.deleted_at.is_(None),
                    )
                )
            ).all()
            blocker_done = set()
            for bid, bpid, bst, bstid in blocker_rows:
                _sk, _sn, bcat, _c, _p = resolve_status_meta(
                    project_id=bpid,
                    status_id=bstid,
                    status_key=bst,
                    by_id=by_id,
                    by_proj_key=by_proj_key,
                )
                if bcat == "DONE":
                    blocker_done.add(bid)
            for issue_id_b, blocker_id in candidate_pairs:
                if blocker_id not in blocker_done:
                    blocked_ids.add(issue_id_b)

    todo_c = 0
    ip_c = 0
    done_c = 0
    total_pts = 0.0
    done_pts = 0.0
    prio_counts: dict[str, dict[str, Any]] = {
        p: {"total": 0, "open": 0, "done": 0, "points": 0.0} for p in PRIORITY_ORDER
    }

    total_c = 0
    for iid in all_member_ids:
        live = live_by_id.get(iid)
        sn = snap_by_id.get(iid)
        if live is None and sn is None:
            continue
        if live is not None and (live.deleted_at is not None or live.is_archived):
            if sprint.status != "COMPLETED":
                continue

        total_c += 1
        if sprint.status == "COMPLETED" and sn is not None and sn.outcome_category is not None:
            cat = sn.outcome_category
            pts = float(sn.story_points_snapshot or 0.0)
            prio = live.priority if live else "MEDIUM"
        elif live is not None:
            _sk, _sn, cat, _c, _p = resolve_status_meta(
                project_id=pctx.project.id,
                status_id=live.status_id,
                status_key=live.status,
                by_id=by_id,
                by_proj_key=by_proj_key,
            )
            pts = float(live.story_points or 0.0)
            prio = live.priority
        else:
            cat = "TO_DO"
            pts = 0.0
            prio = "MEDIUM"

        total_pts += pts
        p_key = prio if prio in prio_counts else "MEDIUM"
        prio_counts[p_key]["total"] += 1
        prio_counts[p_key]["points"] += pts
        if cat == "DONE":
            done_c += 1
            done_pts += pts
            prio_counts[p_key]["done"] += 1
        else:
            prio_counts[p_key]["open"] += 1
            if cat == "IN_PROGRESS":
                ip_c += 1
            else:
                todo_c += 1

    today_utc = datetime.now(timezone.utc).date()
    days_elapsed = 0
    days_remaining = 0
    is_overdue = False
    if sprint.start_date is not None:
        days_elapsed = max(0, (today_utc - sprint.start_date).days)
    if sprint.end_date is not None and sprint.status == "ACTIVE":
        days_remaining = max(0, (sprint.end_date - today_utc).days)
        is_overdue = today_utc > sprint.end_date

    prio_items = [
        PriorityDistributionItem(
            priority=p,
            total_count=prio_counts[p]["total"],
            open_count=prio_counts[p]["open"],
            done_count=prio_counts[p]["done"],
            story_points=round(prio_counts[p]["points"], 2),
            percent=round((prio_counts[p]["total"] / total_c) * 100.0, 2) if total_c > 0 else 0.0,
        )
        for p in PRIORITY_ORDER
    ]

    return SprintProgressReportRead(
        sprint_id=sprint.id,
        sprint_name=sprint.name,
        sprint_status=sprint.status,
        board_id=board.id,
        board_name=board.name,
        goal=sprint.goal,
        start_date=sprint.start_date,
        end_date=sprint.end_date,
        is_overdue=is_overdue,
        days_elapsed=days_elapsed,
        days_remaining=days_remaining,
        total_issues=total_c,
        todo_issues=todo_c,
        in_progress_issues=ip_c,
        done_issues=done_c,
        blocked_issues=len(blocked_ids),
        total_story_points=round(total_pts, 2),
        completed_story_points=round(done_pts, 2),
        remaining_story_points=round(max(0.0, total_pts - done_pts), 2),
        completion_percent=round((done_c / total_c) * 100.0, 2) if total_c > 0 else 0.0,
        points_completion_percent=round((done_pts / total_pts) * 100.0, 2) if total_pts > 0 else 0.0,
        priority_breakdown=prio_items,
        scope_added_count=scope_added,
        scope_removed_count=scope_removed,
    )


async def compute_team_workload(
    db: AsyncSession,
    org_ctx: OrganizationContext,
    filters: ReportFilterParams,
) -> TeamWorkloadReportRead:
    assert filters.date_from is not None and filters.date_to is not None
    org_id = org_ctx.organization.id
    role = org_ctx.membership.role if org_ctx.membership else None
    if not org_ctx.user.is_superadmin and not (
        role and org_role_has_permission(role, OrgPermission.VIEW_DIRECTORY)
    ):
        raise ForbiddenError(
            "Directory visibility is required for team workload reports",
            code="insufficient_org_permission",
        )

    teams_stmt = (
        select(Team)
        .options(selectinload(Team.members))
        .where(
            Team.organization_id == org_id,
            Team.deleted_at.is_(None),
            Team.is_archived.is_(False),
        )
        .order_by(Team.name.asc())
    )
    if filters.team_id is not None:
        teams_stmt = teams_stmt.where(Team.id == filters.team_id)
    teams = list((await db.execute(teams_stmt)).scalars().all())

    projects = await get_accessible_projects(
        db,
        org_ctx,
        filter_project_id=filters.project_id,
        include_archived=filters.include_archived,
    )
    project_ids = [p.id for p in projects]
    by_id, by_proj_key, _ip, _dn = await load_workflow_status_maps(db, org_id, project_ids)
    rows = await fetch_filtered_issue_rows(
        db, organization_id=org_id, project_ids=project_ids, filters=filters
    )

    today_utc = datetime.now(timezone.utc).date()
    start_dt = filters.start_dt
    end_dt = filters.end_dt

    # Index issues by assignee_id for fast multi-team aggregation
    by_user: dict[uuid.UUID, list[tuple[Any, str]]] = defaultdict(list)
    org_distinct_open = 0
    for row in rows:
        _sk, _sn, cat, _c, _p = resolve_status_meta(
            project_id=row.project_id,
            status_id=row.status_id,
            status_key=row.status,
            by_id=by_id,
            by_proj_key=by_proj_key,
        )
        if cat != "DONE":
            org_distinct_open += 1
        if row.assignee_id is not None:
            by_user[row.assignee_id].append((row, cat))

    items: list[TeamWorkloadItem] = []
    for team in teams:
        member_ids = {m.user_id for m in (team.members or [])}
        open_c = 0
        ip_c = 0
        done_range = 0
        overdue_c = 0
        open_pts = 0.0
        high_prio = 0
        prio_map = {p: 0 for p in PRIORITY_ORDER}

        for uid in member_ids:
            for row, cat in by_user.get(uid, []):
                prio = row.priority if row.priority in prio_map else "MEDIUM"
                if cat == "DONE":
                    if row.resolved_at and start_dt <= _ensure_utc(row.resolved_at) <= end_dt:
                        done_range += 1
                else:
                    open_c += 1
                    open_pts += float(row.story_points or 0.0)
                    prio_map[prio] += 1
                    if cat == "IN_PROGRESS":
                        ip_c += 1
                    if row.due_date is not None and row.due_date < today_utc:
                        overdue_c += 1
                    if prio in {"HIGH", "HIGHEST"}:
                        high_prio += 1

        items.append(
            TeamWorkloadItem(
                team_id=team.id,
                team_name=team.name,
                department=team.department,
                member_count=len(member_ids),
                open_issues=open_c,
                in_progress_issues=ip_c,
                done_in_range_issues=done_range,
                overdue_issues=overdue_c,
                open_story_points=round(open_pts, 2),
                high_priority_issues=high_prio,
                priority_counts=prio_map,
            )
        )

    return TeamWorkloadReportRead(
        organization_id=org_id,
        date_from=filters.date_from,
        date_to=filters.date_to,
        org_distinct_open_issues=org_distinct_open,
        items=items,
    )


async def compute_assignee_workload(
    db: AsyncSession,
    org_ctx: OrganizationContext,
    filters: ReportFilterParams,
    *,
    project_id: Optional[uuid.UUID] = None,
    hide_emails: bool = False,
) -> AssigneeWorkloadReportRead:
    assert filters.date_from is not None and filters.date_to is not None
    org_id = org_ctx.organization.id
    scope: Literal["organization", "project"] = "project" if project_id is not None else "organization"

    if project_id is not None:
        pctx = await load_project_context(org_ctx, project_id, db, ProjectPermission.VIEW_REPORTS)
        project_ids = [pctx.project.id]
        hide_emails = hide_emails or (pctx.effective_role == "GUEST")
    else:
        projects = await get_accessible_projects(
            db,
            org_ctx,
            filter_project_id=filters.project_id,
            include_archived=filters.include_archived,
        )
        project_ids = [p.id for p in projects]

    # Optional team filter (only allowed for callers with directory visibility)
    team_member_filter = await resolve_authorized_team_member_ids(db, org_ctx, filters.team_id)

    by_id, by_proj_key, _ip, _dn = await load_workflow_status_maps(db, org_id, project_ids)
    if not project_ids:
        return AssigneeWorkloadReportRead(
            scope=scope,
            date_from=filters.date_from,
            date_to=filters.date_to,
            total_open_issues=0,
            unassigned_open_issues=0,
            items=[],
        )

    # Fetch extended fields including time estimates
    stmt = select(
        Issue.id,
        Issue.project_id,
        Issue.status,
        Issue.status_id,
        Issue.priority,
        Issue.assignee_id,
        Issue.story_points,
        Issue.due_date,
        Issue.resolved_at,
        Issue.original_estimate_minutes,
        Issue.remaining_estimate_minutes,
    ).where(
        Issue.organization_id == org_id,
        Issue.project_id.in_(project_ids),
        Issue.deleted_at.is_(None),
    )
    if not filters.include_archived:
        stmt = stmt.where(Issue.is_archived.is_(False))
    if filters.issue_type is not None:
        stmt = stmt.where(Issue.issue_type == filters.issue_type)
    if filters.priority is not None:
        stmt = stmt.where(Issue.priority == filters.priority)
    if filters.assignee_id is not None:
        stmt = stmt.where(Issue.assignee_id == filters.assignee_id)
    if team_member_filter is not None:
        if not team_member_filter:
            rows = []
        else:
            stmt = stmt.where(Issue.assignee_id.in_(team_member_filter))
            rows = list((await db.execute(stmt)).all())
    else:
        rows = list((await db.execute(stmt)).all())

    today_utc = datetime.now(timezone.utc).date()
    start_dt = filters.start_dt
    end_dt = filters.end_dt

    buckets: dict[Optional[uuid.UUID], dict[str, Any]] = {}
    assignee_ids: set[uuid.UUID] = set()
    total_open = 0
    unassigned_open = 0

    for row in rows:
        _sk, _sn, cat, _c, _p = resolve_status_meta(
            project_id=row.project_id,
            status_id=row.status_id,
            status_key=row.status,
            by_id=by_id,
            by_proj_key=by_proj_key,
        )
        aid = row.assignee_id
        if aid is not None:
            assignee_ids.add(aid)
        b = buckets.get(aid)
        if b is None:
            b = {
                "total": 0,
                "todo": 0,
                "ip": 0,
                "done_range": 0,
                "overdue": 0,
                "open_pts": 0.0,
                "est_min": 0,
                "rem_min": 0,
                "prio": {p: 0 for p in PRIORITY_ORDER},
            }
            buckets[aid] = b

        b["total"] += 1
        prio = row.priority if row.priority in b["prio"] else "MEDIUM"
        if cat == "DONE":
            if row.resolved_at and start_dt <= _ensure_utc(row.resolved_at) <= end_dt:
                b["done_range"] += 1
        else:
            total_open += 1
            if aid is None:
                unassigned_open += 1
            b["open_pts"] += float(row.story_points or 0.0)
            b["est_min"] += int(row.original_estimate_minutes or 0)
            b["rem_min"] += int(row.remaining_estimate_minutes or 0)
            b["prio"][prio] += 1
            if cat == "IN_PROGRESS":
                b["ip"] += 1
            else:
                b["todo"] += 1
            if row.due_date is not None and row.due_date < today_utc:
                b["overdue"] += 1

    users_by_id: dict[uuid.UUID, User] = {}
    if assignee_ids:
        u_rows = (
            await db.execute(select(User).where(User.id.in_(assignee_ids)))
        ).scalars().all()
        users_by_id = {u.id: u for u in u_rows}

    items: list[AssigneeWorkloadItem] = []
    for aid, b in buckets.items():
        user = users_by_id.get(aid) if aid is not None else None
        open_count = b["todo"] + b["ip"]
        items.append(
            AssigneeWorkloadItem(
                assignee_id=aid,
                full_name=user.full_name if user else ("Unassigned" if aid is None else "Unknown User"),
                email=None if (hide_emails or user is None) else user.email,
                is_unassigned=(aid is None),
                total_assigned=b["total"],
                todo_issues=b["todo"],
                in_progress_issues=b["ip"],
                open_issues=open_count,
                done_in_range_issues=b["done_range"],
                overdue_issues=b["overdue"],
                open_story_points=round(b["open_pts"], 2),
                estimated_minutes=b["est_min"],
                remaining_minutes=b["rem_min"],
                priority_counts=b["prio"],
            )
        )

    items.sort(key=lambda item: (item.is_unassigned, -item.open_issues, item.full_name.lower()))
    return AssigneeWorkloadReportRead(
        scope=scope,
        date_from=filters.date_from,
        date_to=filters.date_to,
        total_open_issues=total_open,
        unassigned_open_issues=unassigned_open,
        items=items,
    )
