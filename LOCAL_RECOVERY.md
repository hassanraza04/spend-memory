# Spend Memory local recovery

Moved and cleaned on November 18, 2026.

The project folder measured 1,899,908 KiB before cleanup and
501,528 KiB after cleanup, including the local Git backup.
Removed 152 generated directories. Verified 4,310 retained project files
by checksum. No existing tracked project files changed.

## Where to work

Open `/Users/hassan/Documents/spend-memory` as the project folder.
This is the original repository. It includes all local commits, 11 linked
worktrees, local databases, source files, and project notes.

The old path was `/Users/hassan/Documents/Codex/spend-memory`.
That path now holds a symbolic link to the new folder. It is not a second copy.
Old Codex chats can still resolve it. Use the new Documents folder for new work.
Git worktree links were repaired to use the new paths directly.

The dated handoff notes are now in the local recovery directory:

- `.local-recovery/SPEND_MEMORY_HANDOFF_2026-08-24.md` (local only)
- `.local-recovery/START_NEW_SPEND_MEMORY_CHAT.md` (local only)
- `.local-recovery/spend-memory-main-ruleset.json` (local only)

Their old locations now link to these files. Any old absolute paths written
inside the notes still refer to the previous location. Use this guide for the
current location.

## What was removed

Only Node dependencies, Python virtual environments, local uv cache files,
Next.js build output, and Python tool caches were selected.
Generated caches in the linked worktrees were included.

The complete directory list, allocated sizes, and installed Python package
versions are in
`.local-recovery/cleanup-inventory.json` (local only).
The inventory records the measured space after cleanup too.

Source, manifests, lockfiles, local statements, databases, Docker volumes,
browser profiles, and worktree branches were retained.
Docker images and other projects' dependencies were not cleaned.

## Run the app again

The supported app setup uses Docker Desktop. From the new project folder:

```bash
cd /Users/hassan/Documents/spend-memory
docker compose up --build -d
docker compose ps
```

Open `http://127.0.0.1:3000`. The default Compose project name remains
`spend-memory`, so its existing default named volume remains the same.
If you previously chose a custom Compose project name, use that same name.
No Docker resources were removed during cleanup.

Use `docker compose down` to stop the app while keeping its data.
Do not use `docker compose down --volumes` or `make clean-demo` if you need
to preserve local statements and transaction data.

## Restore source development dependencies

Use Python 3.12 and `uv`. The root package manifest specifies pnpm 11.9.0.
Use a Node version supported by that pnpm release. Install only what you need.
Internet access to package registries is required.

```bash
cd /Users/hassan/Documents/spend-memory
uv sync --locked --python 3.12 --group dev
pnpm install --frozen-lockfile
pnpm dev:web
```

In another terminal, to start the API outside Docker:

```bash
cd /Users/hassan/Documents/spend-memory
uv run uvicorn app.main:app --app-dir apps/api --host 127.0.0.1 --port 8000
```

Use the project's documented environment settings for your local data paths.
Each linked worktree needs its own dependencies when resumed.
The root `pnpm-lock.yaml` and `uv.lock` are tracked by Git.
The Python lockfile passed an offline validation before cleanup.
No dependencies were reinstalled and no application test or build result is
claimed by this cleanup. See `README.md` for the normal project checks.

## GitHub backup

Repository: [hassanraza04/spend-memory](https://github.com/hassanraza04/spend-memory).

At the start of cleanup, the local checkout was on `main` at
`1f29e1ec78a39829993d0bdc8bfdbf40a4df0924`.
GitHub was checked on the cleanup date. Local `main` was 11 commits ahead
of `origin/main`, with no commits behind. Those 11 commits were not reachable
from the fetched remote branches.

All 11 commits were retained in the moved repository and the local Git bundle.
They are also published with this guide on the GitHub backup branch
`codex/local-recovery-2026-11-18`. The local working folder uses that branch.
GitHub `main` was left unchanged.

To recover this local version, including the 11 commits and this guide:

```bash
git clone --branch codex/local-recovery-2026-11-18 https://github.com/hassanraza04/spend-memory.git spend-memory
cd spend-memory
```

For the exact local committed version, use the verified bundle:

```bash
git clone --branch main /Users/hassan/Documents/spend-memory/.local-recovery/all-local-refs.bundle /path/to/spend-memory-recovered
```

After cloning a bundle, its `origin` refers to the bundle file. Set the GitHub
remote explicitly before any future fetch or push:

```bash
git remote set-url origin https://github.com/hassanraza04/spend-memory.git
```

The bundle contains committed Git content. It does not contain personal
statements, ignored files, Docker volume data, or this new guide.
Keep a private off-machine backup for local financial data and the bundle.
The `.local-recovery` directory is excluded using `.git/info/exclude`.
It contains the relocation record and checksums of retained project files.

This guide is published on the backup branch. The inventories, Git bundle,
and local notes stay on this computer. No local financial data was uploaded
during this cleanup.

For future cleanup, remove only generated directories listed in the inventory
after stopping development servers. Keep `.git`, source files, lockfiles,
configuration, local databases, statements, and Docker volumes.
Avoid `git clean -fdx` because it can delete ignored local data and secrets.
