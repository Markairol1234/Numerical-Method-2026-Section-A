# Creating the GitHub repository and uploading STABILIX

Nothing has been committed or pushed. Complete the **[TEAM TO CONFIRM]** items in `docs/` first.

## 1. Before uploading
- Complete `docs/CONTRIBUTION_STATEMENT.md`.
- Decide the licence, and confirm that the AISC/RISA data files may be redistributed (see `PACKAGE_NOTES.md`).
- The repository must be **private** until AISC/RISA data licensing is clarified (both files are required at runtime).

## 2. Create the repository (web)
1. On github.com, choose **New repository**.
2. Name it, for example, `STABILIX`. Choose **Private**, and do **not** add a README, .gitignore or licence (the package already has them).
3. Click **Create repository** and copy its URL.

## 3. Push the package (PowerShell, in this folder)
```powershell
cd "$env:USERPROFILE\Desktop\STABILIX_GITHUB_SUBMISSION"
git init
git add .
git status              # review: no __pycache__, no _____1g, no _backups, no .zip files
git commit -m "STABILIX final project submission"
git branch -M main
git remote add origin <your-repository-url>
git push -u origin main
```
Largest committed files: poster PNG (8.2 MB), demo model JSON (12.2 MB), Blender file (7.3 MB), all under GitHub's 100 MB limit. The total is about 53 MB (364 files).

## 4. Compiled application (on hold)
**Do not publish a Release yet.** `Stabilix App.zip` bundles parsed standards text and the AISC/RISA data files, whose redistribution is unconfirmed (see `PACKAGE_NOTES.md`). Once licensing is cleared:
1. In the (private) repository, go to **Releases → Draft a new release**, tag `v1.1`.
2. Attach `Stabilix App.zip` (about 106 MB). Release assets may be up to 2 GB.
3. In the release notes, state: *academic review only; bridge numerical results withheld; validation PASS 913/913 is for small benchmark models only.*

## 5. Share with the instructor
Settings → Collaborators → add the instructor's GitHub account, or submit the repository link as the course requires.
