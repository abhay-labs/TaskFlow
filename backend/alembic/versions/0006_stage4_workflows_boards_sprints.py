"""Stage 4: Workflow engine, Kanban boards, Scrum sprints (max 1 active sprint constraint), issue ordering, and RLS.

Revision ID: 0006_stage4_workflows_boards_sprints
Revises: 0005_stage3_projects_issues
Create Date: 2026-12-12 13:35:00
"""
from typing import Sequence, Union
import uuid
from alembic import op
import sqlalchemy as sa

revision: str = "0006_stage4_agile_boards"
down_revision: Union[str, None] = "0005_stage3_projects_issues"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STAGE4_RLS_TABLES = [
    "workflows",
    "workflow_statuses",
    "workflow_transitions",
    "boards",
    "board_columns",
    "board_memberships",
    "sprints",
    "sprint_issues",
]


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    # 1. Workflows, Statuses, Transitions
    op.create_table(
        "workflows",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_workflows_org_id", "workflows", ["organization_id"])
    op.create_index("ix_workflows_project_id", "workflows", ["project_id"])
    op.create_index("ix_workflows_org_project", "workflows", ["organization_id", "project_id", "is_archived"])

    op.create_table(
        "workflow_statuses",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("workflow_id", sa.Uuid(as_uuid=True), sa.ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("status_key", sa.String(length=40), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False, server_default="TO_DO"),
        sa.Column("color", sa.String(length=20), nullable=False, server_default="#64748b"),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_initial", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workflow_id", "status_key", name="uq_workflow_status_key"),
    )
    op.create_index("ix_workflow_statuses_org_id", "workflow_statuses", ["organization_id"])
    op.create_index("ix_workflow_statuses_wf_id", "workflow_statuses", ["workflow_id"])
    op.create_index("ix_workflow_statuses_wf_pos", "workflow_statuses", ["workflow_id", "position"])

    op.create_table(
        "workflow_transitions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("workflow_id", sa.Uuid(as_uuid=True), sa.ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("from_status_id", sa.Uuid(as_uuid=True), sa.ForeignKey("workflow_statuses.id", ondelete="CASCADE"), nullable=True),
        sa.Column("to_status_id", sa.Uuid(as_uuid=True), sa.ForeignKey("workflow_statuses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("allowed_roles_json", sa.JSON(), nullable=False),
        sa.Column("required_fields_json", sa.JSON(), nullable=False),
        sa.Column("conditions_json", sa.JSON(), nullable=False),
        sa.Column("validation_message", sa.String(length=255), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_workflow_transitions_org_id", "workflow_transitions", ["organization_id"])
    op.create_index("ix_workflow_transitions_wf_id", "workflow_transitions", ["workflow_id"])
    op.create_index("ix_workflow_transitions_wf", "workflow_transitions", ["workflow_id", "from_status_id", "to_status_id"])

    # 2. Boards, Columns, Memberships
    op.create_table(
        "boards",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("board_type", sa.String(length=20), nullable=False, server_default="KANBAN"),
        sa.Column("workflow_id", sa.Uuid(as_uuid=True), sa.ForeignKey("workflows.id", ondelete="SET NULL"), nullable=True),
        sa.Column("visibility", sa.String(length=20), nullable=False, server_default="PROJECT"),
        sa.Column("filter_config_json", sa.JSON(), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_boards_org_id", "boards", ["organization_id"])
    op.create_index("ix_boards_project_id", "boards", ["project_id"])
    op.create_index("ix_boards_org_project", "boards", ["organization_id", "project_id", "is_archived"])

    op.create_table(
        "board_columns",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("board_id", sa.Uuid(as_uuid=True), sa.ForeignKey("boards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("wip_limit", sa.Integer(), nullable=True),
        sa.Column("status_ids_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("wip_limit IS NULL OR wip_limit > 0", name="ck_board_col_wip_pos"),
    )
    op.create_index("ix_board_columns_org_id", "board_columns", ["organization_id"])
    op.create_index("ix_board_columns_board_id", "board_columns", ["board_id"])
    op.create_index("ix_board_columns_board_pos", "board_columns", ["board_id", "position"])

    op.create_table(
        "board_memberships",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("board_id", sa.Uuid(as_uuid=True), sa.ForeignKey("boards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False, server_default="EDITOR"),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("board_id", "user_id", name="uq_board_membership_user"),
    )
    op.create_index("ix_board_memberships_org_id", "board_memberships", ["organization_id"])
    op.create_index("ix_board_memberships_board_id", "board_memberships", ["board_id"])
    op.create_index("ix_board_memberships_user_id", "board_memberships", ["user_id"])

    # 3. Sprints & Sprint History
    op.create_table(
        "sprints",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("board_id", sa.Uuid(as_uuid=True), sa.ForeignKey("boards.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("goal", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PLANNED"),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_sprints_org_id", "sprints", ["organization_id"])
    op.create_index("ix_sprints_project_id", "sprints", ["project_id"])
    op.create_index("ix_sprints_board_id", "sprints", ["board_id"])
    op.create_index("ix_sprints_org_board_status", "sprints", ["organization_id", "board_id", "status"])

    op.create_table(
        "sprint_issues",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sprint_id", sa.Uuid(as_uuid=True), sa.ForeignKey("sprints.id", ondelete="CASCADE"), nullable=False),
        sa.Column("issue_id", sa.Uuid(as_uuid=True), sa.ForeignKey("issues.id", ondelete="CASCADE"), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome_status_key", sa.String(length=40), nullable=True),
        sa.Column("outcome_category", sa.String(length=20), nullable=True),
        sa.Column("story_points_snapshot", sa.Float(), nullable=True),
        sa.UniqueConstraint("sprint_id", "issue_id", name="uq_sprint_issue_pair"),
    )
    op.create_index("ix_sprint_issues_org_id", "sprint_issues", ["organization_id"])
    op.create_index("ix_sprint_issues_sprint_id", "sprint_issues", ["sprint_id"])
    op.create_index("ix_sprint_issues_issue_id", "sprint_issues", ["issue_id"])
    op.create_index("ix_sprint_issues_org_sprint", "sprint_issues", ["organization_id", "sprint_id"])

    # 4. Extend `projects` & `issues` tables safely via batch_alter_table
    with op.batch_alter_table("projects") as batch_op:
        batch_op.add_column(sa.Column("default_workflow_id", sa.Uuid(as_uuid=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_projects_default_workflow_id", "workflows", ["default_workflow_id"], ["id"], ondelete="SET NULL"
        )

    with op.batch_alter_table("issues") as batch_op:
        batch_op.alter_column("status", type_=sa.String(length=40), existing_type=sa.String(length=20))
        batch_op.add_column(sa.Column("status_id", sa.Uuid(as_uuid=True), nullable=True))
        batch_op.add_column(sa.Column("sprint_id", sa.Uuid(as_uuid=True), nullable=True))
        batch_op.add_column(sa.Column("story_points", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("rank_order", sa.Float(), nullable=False, server_default="1000.0"))
        batch_op.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
        batch_op.create_foreign_key(
            "fk_issues_status_id", "workflow_statuses", ["status_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_foreign_key(
            "fk_issues_sprint_id", "sprints", ["sprint_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_check_constraint("ck_issues_story_points_nonneg", "story_points IS NULL OR story_points >= 0")

    op.create_index("ix_issues_status_id", "issues", ["status_id"])
    op.create_index("ix_issues_sprint_id", "issues", ["sprint_id"])
    op.create_index("ix_issues_project_sprint_rank", "issues", ["project_id", "sprint_id", "rank_order"])

    if dialect != "postgresql":
        return

    # 5. Concurrency & Uniqueness Partial Indexes (ADR-004: Maximum 1 ACTIVE sprint per Scrum board)
    op.execute(
        """
        CREATE UNIQUE INDEX uq_sprints_one_active_per_board
        ON public.sprints (board_id)
        WHERE status = 'ACTIVE';
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX uq_workflows_one_default_per_project
        ON public.workflows (project_id)
        WHERE is_default = true AND is_archived = false;
        """
    )

    # 6. Enable & FORCE fail-closed PostgreSQL Row-Level Security on ALL 8 new tenant tables
    for tbl in STAGE4_RLS_TABLES:
        op.execute(f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE public.{tbl} FORCE ROW LEVEL SECURITY;")
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON public.{tbl};")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON public.{tbl}
            USING (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid)
            WITH CHECK (organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid);
            """
        )
        op.execute(f"REVOKE ALL ON TABLE public.{tbl} FROM PUBLIC, taskflow_superadmin;")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.{tbl} TO taskflow_app;")

    # 7. Safely migrate any existing Stage 3 projects & issues into default workflows + Kanban boards
    existing_projects = bind.execute(
        sa.text("SELECT id, organization_id, key, name, created_by_id FROM public.projects WHERE deleted_at IS NULL")
    ).fetchall()
    all_roles_json = '["PROJECT_ADMIN", "PROJECT_LEAD", "DEVELOPER"]'
    for pid, org_id, pkey, pname, created_by_id in existing_projects:
        wf_id = uuid.uuid4()
        bind.execute(
            sa.text(
                "INSERT INTO public.workflows (id, organization_id, project_id, name, description, is_default, is_archived, created_by_id, created_at, updated_at) "
                "VALUES (:id, :org_id, :pid, :name, 'Default migrated Stage 3 workflow', true, false, :cb, timezone('utc', now()), timezone('utc', now()))"
            ),
            {"id": wf_id, "org_id": org_id, "pid": pid, "name": f"{pkey} Default Workflow", "cb": created_by_id},
        )
        st_defs = [
            (uuid.uuid4(), "Open", "OPEN", "TO_DO", "#64748b", 0, True),
            (uuid.uuid4(), "In Progress", "IN_PROGRESS", "IN_PROGRESS", "#0284c7", 1, False),
            (uuid.uuid4(), "Resolved", "RESOLVED", "DONE", "#10b981", 2, False),
            (uuid.uuid4(), "Closed", "CLOSED", "DONE", "#4f46e5", 3, False),
        ]
        st_map = {}
        for sid, sname, skey, scat, scol, spos, sinit in st_defs:
            st_map[skey] = sid
            bind.execute(
                sa.text(
                    "INSERT INTO public.workflow_statuses (id, organization_id, workflow_id, name, status_key, category, color, position, is_initial, created_at, updated_at) "
                    "VALUES (:id, :org_id, :wf_id, :name, :skey, :cat, :col, :pos, :init, timezone('utc', now()), timezone('utc', now()))"
                ),
                {"id": sid, "org_id": org_id, "wf_id": wf_id, "name": sname, "skey": skey, "cat": scat, "col": scol, "pos": spos, "init": sinit},
            )
        # Global-from-any transitions into each default status so Stage 3 statuses transition cleanly
        for idx, (tname, to_key) in enumerate(
            [("Reopen", "OPEN"), ("Start Progress", "IN_PROGRESS"), ("Resolve", "RESOLVED"), ("Close", "CLOSED")]
        ):
            bind.execute(
                sa.text(
                    "INSERT INTO public.workflow_transitions (id, organization_id, workflow_id, name, from_status_id, to_status_id, allowed_roles_json, required_fields_json, conditions_json, position, created_at, updated_at) "
                    "VALUES (:id, :org_id, :wf_id, :tname, NULL, :to_id, CAST(:roles AS json), '[]'::json, '{}'::json, :pos, timezone('utc', now()), timezone('utc', now()))"
                ),
                {"id": uuid.uuid4(), "org_id": org_id, "wf_id": wf_id, "tname": tname, "to_id": st_map[to_key], "roles": all_roles_json, "pos": idx},
            )

        bind.execute(
            sa.text("UPDATE public.projects SET default_workflow_id = :wf_id WHERE id = :pid"),
            {"wf_id": wf_id, "pid": pid},
        )
        for skey, sid in st_map.items():
            bind.execute(
                sa.text(
                    "UPDATE public.issues SET status_id = :sid, rank_order = issue_number * 1000.0 "
                    "WHERE project_id = :pid AND status = :skey"
                ),
                {"sid": sid, "pid": pid, "skey": skey},
            )

        board_id = uuid.uuid4()
        bind.execute(
            sa.text(
                "INSERT INTO public.boards (id, organization_id, project_id, name, description, board_type, workflow_id, visibility, filter_config_json, is_default, is_archived, created_by_id, created_at, updated_at) "
                "VALUES (:id, :org_id, :pid, :bname, 'Default project Kanban board', 'KANBAN', :wf_id, 'PROJECT', '{}'::json, true, false, :cb, timezone('utc', now()), timezone('utc', now()))"
            ),
            {"id": board_id, "org_id": org_id, "pid": pid, "bname": f"{pname} Kanban Board", "wf_id": wf_id, "cb": created_by_id},
        )
        for pos, (cname, skeys) in enumerate(
            [("To Do", ["OPEN"]), ("In Progress", ["IN_PROGRESS"]), ("Done", ["RESOLVED", "CLOSED"])]
        ):
            import json
            bind.execute(
                sa.text(
                    "INSERT INTO public.board_columns (id, organization_id, board_id, name, position, wip_limit, status_ids_json, created_at, updated_at) "
                    "VALUES (:id, :org_id, :bid, :cname, :pos, NULL, CAST(:sids AS json), timezone('utc', now()), timezone('utc', now()))"
                ),
                {"id": uuid.uuid4(), "org_id": org_id, "bid": board_id, "cname": cname, "pos": pos, "sids": json.dumps([str(st_map[k]) for k in skeys])},
            )


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "postgresql":
        op.execute("DROP INDEX IF EXISTS public.uq_workflows_one_default_per_project;")
        op.execute("DROP INDEX IF EXISTS public.uq_sprints_one_active_per_board;")

    op.drop_index("ix_issues_project_sprint_rank", table_name="issues")
    op.drop_index("ix_issues_sprint_id", table_name="issues")
    op.drop_index("ix_issues_status_id", table_name="issues")
    with op.batch_alter_table("issues") as batch_op:
        batch_op.drop_constraint("ck_issues_story_points_nonneg", type_="check")
        batch_op.drop_constraint("fk_issues_sprint_id", type_="foreignkey")
        batch_op.drop_constraint("fk_issues_status_id", type_="foreignkey")
        batch_op.drop_column("version")
        batch_op.drop_column("rank_order")
        batch_op.drop_column("story_points")
        batch_op.drop_column("sprint_id")
        batch_op.drop_column("status_id")
        batch_op.alter_column("status", type_=sa.String(length=20), existing_type=sa.String(length=40))

    with op.batch_alter_table("projects") as batch_op:
        batch_op.drop_constraint("fk_projects_default_workflow_id", type_="foreignkey")
        batch_op.drop_column("default_workflow_id")

    op.drop_table("sprint_issues")
    op.drop_table("sprints")
    op.drop_table("board_memberships")
    op.drop_table("board_columns")
    op.drop_table("boards")
    op.drop_table("workflow_transitions")
    op.drop_table("workflow_statuses")
    op.drop_table("workflows")
