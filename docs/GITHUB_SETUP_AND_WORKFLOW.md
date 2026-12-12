# TaskFlow — GitHub Setup, Public Safety & Push Guide

## 1. Configured Remote
- **Repository URL:** `https://github.com/abhay-labs/TaskFlow.git`
- **Remote Name:** `origin`
- **Primary Branch:** `main`
- **Authentication:** Use **Git Credential Manager (GCM)** or an authenticated GitHub CLI (`gh auth login`) session. **Never embed Personal Access Tokens in remote URLs, scripts, or environment files.**

Verify remote configuration:
```powershell
Set-Location E:\taskflow
git remote -v
git ls-remote origin
```

## 2. Secret Protection & `.gitignore` Hygiene
Before pushing any commit—especially while the repository visibility is **PUBLIC**—confirm:
1. `.env` and `.env.*.local` are ignored by [.gitignore](file:///E:/taskflow/.gitignore) and absent from `git ls-files`.
2. Real Gmail App Passwords (`SMTP_PASSWORD`), production `JWT_SECRET_KEY`s, cloud access keys, SSL private keys, and DB dumps are stored only in untracked secret stores or `.env`.
3. Only sanitized placeholder templates exist in [.env.example](file:///E:/taskflow/.env.example) and [.env.production.example](file:///E:/taskflow/.env.production.example).
4. Remember: Removing a secret from a newer commit does **not** erase it from past Git history (`git log`). If any real secret is ever committed, rotate it immediately and rewrite history using `git filter-repo` before making a repo public.

### Pre-Push Secret Scan Check
```powershell
git grep -n -E "AIza|AKIA|ghp_|xoxb-|BEGIN PRIVATE KEY|SMTP_PASSWORD=.+" -- ":!*.example"
```

## 3. Visibility Decision Before First Push
- **Private Repository (Recommended for proprietary/internal enterprise builds):** Switch visibility in GitHub Settings -> General -> Change visibility -> Make private before running `git push -u origin main`.
- **Public Repository:** Confirm no proprietary business configs or sensitive credentials exist in history, then push cleanly:
```powershell
git push -u origin main
```

## 4. Pushing Future Approved Stages
```powershell
git status
git diff
git add <verified-files>
git commit -m "feat(stage5): attachments collaboration notifications and workers"
git push origin main
git log -1 --oneline
```
