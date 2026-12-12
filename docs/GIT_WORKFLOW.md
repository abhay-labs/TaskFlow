# TaskFlow — Team Git Workflow & Release Governance

## 1. Repository & Branching Conventions
- **Primary branch:** `main` (always green; every commit passes backend, frontend, and security tests).
- **Feature / Stage branches:**
  - `feat/stage5-attachments-notifications`
  - `fix/auth-invitation-expiry`
  - `docs/update-api-spec`
- **Stage tags:** Tag every verified milestone completion cleanly (e.g., `git tag -a v0.4.0-stage4 -m "Stage 4 Agile Boards"`).

## 2. Daily Safe Git Commands
```powershell
Set-Location E:\taskflow

# Check status and current branch
git status
git branch -vv

# Create a feature branch from clean main
git checkout main
git pull --ff-only origin main
git checkout -b feat/my-feature

# Review changes before staging
git diff
```

## 3. Commit Conventions
Use Conventional Commits with explicit stage/module scope:
- `feat(stage5): implement attachment management`
- `fix(auth): correct invitation authorization`
- `security(rls): harden bootstrap verification`
- `docs(stage5): update implementation documentation`

## 4. Mandatory Pre-Push Gate for Every Stage or Feature
Never push automatically after small intermediate edits or unreviewed code. Before every `git push`:
1. Complete the scoped feature implementation.
2. Run full automated backend tests (`python -m pytest -v`) and frontend checks (`npx tsc --noEmit`, `npx vite build`, `npx vitest run`).
3. Review security-sensitive changes (auth, RLS, RBAC, invitations, object storage, SMTP).
4. Run `git status` and `git diff --cached` to confirm `.env`, logs, dumps, and secrets are NOT staged.
5. Commit cleanly (`git commit -m "..."`) and push (`git push origin <branch>`).
6. Record the exact commit hash in the stage report.

## 5. Pull Requests & Merge Conflicts
1. Push your feature branch: `git push -u origin feat/my-feature`.
2. Open a Pull Request into `main` on GitHub, verify CI/test outputs, and review the diff.
3. To sync updates cleanly without rewriting shared history:
   ```powershell
   git fetch origin
   git merge origin/main
   # Resolve conflicts in marked files, run tests again, then:
   git add <resolved-files>
   git commit -m "chore: resolve merge conflicts with main"
   ```
4. **Prohibited on shared branches:** Never run `git push --force`, `git push --mirror`, `git reset --hard` on unpushed commits you intend to keep, or `git clean -fd` blindly.
