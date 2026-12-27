# Git history cleanup — owner procedure, not executed

**Do not rewrite or push from the development checkout.** Its index and working files are different: the existing staged cleanup is not a complete release, and an ordinary clone or mirror does not include unstaged or untracked work. Revocation and rotation come first; rewriting Git does not revoke a credential or erase forks or copies.

## Preferred experimental release: a clean new repository

After rotation and owner approval, import **only** the approved source inventory into an empty private repository or offline staging directory, with no existing `.git` directory. Verify the planned source tree and any uploaded archives, inspect the first commit (after approval), enable secret scanning and push protection where available, and test a fresh clone. Make it public only after approving its visibility change. This avoids carrying historical blobs, old PR refs, or previously tracked media into the new repository. Keep the old repository private or otherwise restricted while exposure is investigated.

## If the existing repository must be cleaned

1. Freeze writes and coordinate with collaborators. Confirm the exact remote and current heads/tags directly with the owner. Capture ref names and old OIDs privately, including branches and tags not present in the development checkout. Save any working-tree changes selected for publication separately. Store a restricted, preferably encrypted mirror backup outside the workspace. Do not upload or share that backup: it intentionally retains exposed material.
2. In a **different fresh mirror** of the verified remote, use a current `git-filter-repo` with `--sensitive-data-removal`. Start by excluding the historical paths below; extend the deny list using redacted scan findings and historical names. The historical example is explicitly included because it also carried the matched historical value. Restore only the sanitized current example in the subsequently approved source commit.

   ```sh
   # Example only: run in the disposable mirror after explicit rewrite approval.
   git filter-repo --sensitive-data-removal --invert-paths \
     --path backend/.env --path backend/.env.example \
     --path frontend/node_modules/ --path frontend/dist/ --path tmp/ \
     --path docs/screenshots/ --path dejavu_ops_pitch.mp4 --path dejavu_ops_pitch.pptx \
     --path-glob '*.pyc' --path-glob '*.pyo'
   ```

   Path exclusion is not a value-based sweep. If redacted scanning identifies other copies, exclude those paths too, or use a separately reviewed, access-controlled replacement file located outside Git. Never paste live or retired secrets into shell history, command arguments, issue comments, CI configuration, or logs. Check tags and commit messages as well as file contents. Keep the ref map private.
3. **Before any push**, compare expected refs and exact candidate content. Run `gitleaks git . --log-opts='--all --full-history' --redact=100` and an independent in-memory equality scan for each historical credential value. Confirm excluded paths do not occur on **any** intended ref; check packed refs, tags, LFS objects, archives and previously published release assets separately. A clean scan of the worktree is not a clean scan of reachable history. Recheck build/test from a fresh local clone and re-sign tags if needed.
4. Require separate approval for the remote replacement, naming the exact remote and every ref to be updated or removed. Do not use a blanket force push or mirror push. Use explicit refspecs and an explicit per-ref `--force-with-lease=<ref>:<old-oid>` against the captured remote state; stop on a lease failure or any unreviewed ref. Coordinate branch-protection changes and restore them immediately after the approved operation.
5. Ask GitHub Support about stale PR refs and cached objects where appropriate; a push cannot rewrite forks or copies held by others. Remove or replace old assets and CI artifacts only with authorization. Have collaborators re-clone rather than merge old history back. Compare a fresh remote clone with the approved inventory and rerun redacted scans before making any release public.

See [CREDENTIAL_ROTATION_GUIDE.md](CREDENTIAL_ROTATION_GUIDE.md). This procedure neither authorizes nor performs a commit, rewrite, push, deletion, or visibility change.
