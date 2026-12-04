---
name: resource-paths
description: Use this skill when adding, reorganizing, or repairing Python access to repository-owned resource files so paths work independently of the current working directory. Apply it when code uses fragile relative paths, notebooks fail from another launch directory, a project needs a root resources hierarchy, or resource lookups should be centralized through resources.py. Do not use it for temporary files, caches, logs, user uploads, configuration discovery, or non-Python path APIs.
---

# Resource paths

Centralize access to repository-owned files through one `resources.py` helper.
Keep the change focused on resource paths; preserve unrelated filesystem behavior.

## Procedure

1. Inspect the repository before editing:
   - Locate the repository root and Python package or module boundaries.
   - Find existing `resources.py` helpers and `resources/` directories.
   - Search Python files and notebooks for paths to repository-owned resources.
   - Read the project's supported Python version and test commands.
2. Select one importable `resources.py`.
   - If one already exists, inspect, reuse, and repair it as needed. Do not load
     the bundled template.
   - If none exists, choose a location already importable by every caller being
     migrated, then read `assets/resources.py` and copy its template there.
   - Do not create multiple helpers to accommodate different callers.
3. Ensure this hierarchy exists at the repository root:

   ```text
   resources/
   |-- external/   # Data from third-party sources
   |-- interim/    # Intermediate transformed data
   |-- processed/  # Final canonical data sets for modeling
   `-- raw/        # Original immutable data dumps
   ```

   Preserve all existing files and directories. Do not move or delete data unless
   the user explicitly requested that migration.
4. Configure the selected helper.
   - When creating it from `assets/resources.py`, replace
     `<relative-path-to-repository-root>` with the normalized relative path from
     the helper's directory to the repository root. For example, use `"./"` for a
     helper at the root and `"../"` for a helper one directory below it. Do not
     leave the placeholder in the completed file.
   - When reusing an existing helper, preserve its public API and make only the
     changes required for cwd-independent access to the root `resources/`
     directory.

   If the project supports Python older than 3.10, replace `str | None` with
   `Optional[str]` and import `Optional` from `typing`. Otherwise preserve the API
   and implementation in the bundled template.
5. Migrate relevant callers to import and use `get_path`.
   - Pass paths relative to `resources/`, such as
     `get_path("raw/customers.csv")`.
   - Preserve each caller's read/write behavior and resource category.
   - Do not rewrite temporary paths, caches, logs, uploads, configuration
     discovery, arbitrary user paths, or paths outside the repository resources.
   - For notebooks, use the project's established import setup. Do not add ad hoc
     `sys.path` mutations unless that is already the repository convention.
6. Verify the result with deterministic tools:
   - Confirm all four resource directories exist at the repository root.
   - Import the helper and verify that representative paths are absolute and
     resolve beneath the root `resources/` directory.
   - Run the check from a working directory outside the repository when practical.
   - Run the smallest existing tests that cover changed callers.
   - Search again for stale hardcoded resource paths in the edited scope.

## Stop conditions

Stop and report the ambiguity instead of guessing when:

- More than one repository or resource root could be authoritative.
- Moving or deleting existing data would be required.
- Callers cannot share one importable helper without changing package structure.
- A path may be user-controlled or environment-specific rather than
  repository-owned.

Do not claim completion when a verification command failed. Report the failed
command and its actionable error.
