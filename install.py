#!/usr/bin/env python3
"""Install the Antigravity plugin bundle or the project-local .agents files."""

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
from typing import Optional


ROOT = Path(__file__).resolve().parent
NAME = "advisor-auto-skill"
BUNDLE = (
    "plugin.json", "README.md", "README.zh-CN.md", "assets",
    "agents", "rules", "skills", "LICENSE",
)
WORKSPACE = {
    "agents/planner.md": "agents/planner.md",
    "skills/research-advisor/SKILL.md": "skills/research-advisor/SKILL.md",
    "skills/research-advisor/references/reviewer.md":
        "skills/research-advisor/references/reviewer.md",
    "rules/paper-figures.md": "rules/AGENTS.md",
}
RULE_HEADER = b"---\ntrigger: always_on\n---\n\n"


class InstallError(Exception):
    pass


def path_stat(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def check_directory_path(path):
    """Inspect raw components before normalizing, including before any '..'."""
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        info = path_stat(current)
        if info is not None and not stat.S_ISDIR(info.st_mode):
            raise InstallError(f"Expected a real directory (no symlinks): {current}")


def identity(info):
    return info.st_dev, info.st_ino


def check_destination(path, source_dirs):
    check_directory_path(path)
    for directory in (path, *path.parents):
        info = path_stat(directory)
        if info is not None and identity(info) in source_dirs:
            raise InstallError(f"Destination aliases a source directory: {directory}")


def check_target(path, source_dirs):
    absolute = path.expanduser().absolute()
    check_directory_path(absolute)
    # Also inspect components produced by collapsing '..' after missing paths.
    dest = Path(os.path.normpath(absolute))
    check_directory_path(dest)
    if dest == ROOT or ROOT in dest.parents or dest in ROOT.parents:
        raise InstallError(f"Destination overlaps the source repository: {dest}")
    check_destination(dest, source_dirs)
    info = path_stat(dest)
    if info is not None and any(identity(info) == identity(p.stat()) for p in ROOT.parents):
        raise InstallError(f"Destination aliases a directory containing the source repository: {dest}")
    return dest


def source_layout(runtime):
    # Check ancestors before reading any leaf, including workspace-mode sources
    # whose parent directories are not themselves copied.
    check_directory_path(ROOT)
    dirs = {identity(ROOT.stat())}
    inodes = set(dirs)

    def visit(path):
        info = path_stat(path)
        if info is None or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            raise InstallError(f"Missing, symlinked, or non-regular source entry: {path}")
        inodes.add(identity(info))
        if stat.S_ISDIR(info.st_mode):
            dirs.add(identity(info))
            for child in path.iterdir():
                visit(child)

    for src in runtime.values():
        check_directory_path(src.parent)
        for parent in src.parents:
            if parent == ROOT:
                break
            dirs.add(identity(parent.stat()))
        visit(src)
    return inodes | dirs, dirs


def file_record(data, mode):
    return {"type": "file", "sha256": hashlib.sha256(data).hexdigest(), "mode": mode}


def inventory(path, *, source_inodes=None, allowed_link=None, file_only=False):
    """Record an owned entry without following any destination symlink."""
    info = path_stat(path)
    if info is None:
        return None
    inode = identity(info)
    if source_inodes is not None and inode in source_inodes:
        raise InstallError(f"Destination aliases a source entry: {path}")
    if stat.S_ISLNK(info.st_mode):
        if allowed_link is not None and os.readlink(path) == str(allowed_link):
            if path_stat(allowed_link) is not None:
                return {"type": "link", "target": str(allowed_link)}
        raise InstallError(f"Unexpected or dangling symlink: {path}")
    if stat.S_ISREG(info.st_mode):
        if source_inodes is not None and info.st_nlink > 1:
            raise InstallError(f"Destination has multiple hard links: {path}")
        return file_record(path.read_bytes(), stat.S_IMODE(info.st_mode))
    if stat.S_ISDIR(info.st_mode) and not file_only:
        return {
            "type": "directory",
            "entries": {
                child.name: inventory(child, source_inodes=source_inodes)
                for child in sorted(path.iterdir())
            },
        }
    raise InstallError(f"Unexpected filesystem entry: {path}")


def read_manifest(path, mode, present, force):
    if not present:
        return {}, set()
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if (
            not isinstance(manifest, dict)
            or manifest.get("owner") != NAME
            or manifest.get("mode") != mode
            or manifest.get("version") != 1
            or not isinstance(manifest.get("entries"), dict)
            or not isinstance(manifest.get("directories"), list)
            or not all(isinstance(entry, str) for entry in manifest["directories"])
        ):
            raise ValueError
    except (UnicodeError, ValueError):
        if not force:
            raise InstallError(f"Unrecognized ownership manifest: {path}; use --force") from None
        return {}, set()
    return manifest["entries"], set(manifest["directories"])


def write_new(path, data):
    with path.open("xb") as file:
        file.write(data)


def require_writable(path):
    while path_stat(path) is None:
        path = path.parent
    if not os.access(path, os.W_OK | os.X_OK):
        raise InstallError(f"Cannot write to directory: {path}")


def preflight_remove(path, record):
    require_writable(path.parent)
    if record["type"] == "directory":
        for name, entry in record["entries"].items():
            preflight_remove(path / name, entry)


@dataclass
class Change:
    dest: Path
    src: Path
    actual: Optional[dict]
    wanted: Optional[dict]
    data: Optional[bytes] = None


def destination_record(dest, src, plugin, source_inodes):
    return inventory(
        dest,
        source_inodes=source_inodes,
        allowed_link=src if plugin else None,
        file_only=not plugin or not src.is_dir(),
    )


def transaction_parent(root, prune):
    staging_parent = root.parent if root in prune else root
    while path_stat(staging_parent) is None:
        staging_parent = staging_parent.parent
    require_writable(staging_parent)
    return staging_parent


def clean_staging(staging):
    check_directory_path(staging)
    try:
        shutil.rmtree(staging)
    except PermissionError:
        # A staged copy can inherit read-only directory permissions.
        for path, dirs, _ in os.walk(staging, followlinks=False):
            for name in dirs:
                directory = Path(path) / name
                info = path_stat(directory)
                if info is not None and stat.S_ISDIR(info.st_mode):
                    directory.chmod(stat.S_IMODE(info.st_mode) | stat.S_IRWXU)
        shutil.rmtree(staging)


def apply(root, runtime, plugin, plan, expected, meta, old_meta, meta_data, change_meta, prune):
    _, source_dirs = source_layout(runtime)
    check_target(root, source_dirs)
    staging_parent = transaction_parent(root, prune)
    staging = Path(tempfile.mkdtemp(prefix=f".{NAME}-", dir=staging_parent))
    undo = []
    keep_backups = False

    def move(src, dest):
        os.replace(src, dest)
        undo.append((dest, src))

    def make_parents(path):
        if path_stat(path) is None:
            make_parents(path.parent)
            path.mkdir()
            undo.append((path, None))

    try:
        # Prepare every replacement and the manifest before moving live entries.
        for index, entry in enumerate(plan):
            if entry.wanted is None:
                continue
            staged = staging / f"new-{index}"
            kind = entry.wanted["type"]
            if kind == "link":
                staged.symlink_to(entry.src, target_is_directory=entry.src.is_dir())
            elif entry.data is not None:
                write_new(staged, entry.data)
                staged.chmod(entry.wanted["mode"])
            elif kind == "directory":
                shutil.copytree(entry.src, staged, symlinks=True)
            else:
                shutil.copy2(entry.src, staged, follow_symlinks=False)
            if inventory(staged, allowed_link=entry.src if plugin else None) != entry.wanted:
                raise InstallError(f"Source changed while staging: {entry.src}")

        staged_meta = staging / "new-manifest"
        if change_meta and meta_data is not None:
            write_new(staged_meta, meta_data)

        # Do not rely on preflight observations after staging and copying.
        source_inodes, source_dirs = source_layout(runtime)
        check_target(root, source_dirs)
        changing = {entry.dest for entry in plan}
        for dest, src, actual in expected:
            if dest in changing:
                continue
            check_destination(dest.parent, source_dirs)
            if destination_record(dest, src, plugin, source_inodes) != actual:
                raise InstallError(f"Destination changed after preflight: {dest}")
        if inventory(meta, source_inodes=source_inodes, file_only=True) != old_meta:
            raise InstallError(f"Ownership manifest changed after preflight: {meta}")

        for index, entry in enumerate(plan):
            dest = entry.dest
            check_destination(dest.parent, source_dirs)
            if destination_record(dest, entry.src, plugin, source_inodes) != entry.actual:
                raise InstallError(f"Destination changed during apply: {dest}")
            if entry.actual is not None:
                move(dest, staging / f"old-{index}")
            if entry.wanted is not None:
                make_parents(dest.parent)
                move(staging / f"new-{index}", dest)

        if change_meta:
            check_destination(meta.parent, source_dirs)
            if inventory(meta, source_inodes=source_inodes, file_only=True) != old_meta:
                raise InstallError(f"Ownership manifest changed during apply: {meta}")
            if meta_data is None:
                move(meta, staging / "old-manifest")
            elif old_meta is None:
                make_parents(meta.parent)
                move(staged_meta, meta)
            else:
                # Keep the old manifest visible up to the atomic replacement.
                backup = staging / "old-manifest"
                os.link(meta, backup, follow_symlinks=False)
                os.replace(staged_meta, meta)
                undo.append((backup, meta))

        for index, directory in enumerate(prune):
            check_destination(directory, source_dirs)
            if any(directory.iterdir()):
                raise InstallError(f"Directory is no longer empty: {directory}")
            move(directory, staging / f"empty-{index}")

    except BaseException as error:
        rollback_errors = []
        for current, previous in reversed(undo):
            try:
                check_directory_path(current.parent)
                if previous is None:
                    current.rmdir()
                else:
                    check_directory_path(previous.parent)
                    os.replace(current, previous)
            except (OSError, InstallError) as rollback_error:
                rollback_errors.append(str(rollback_error))
        if rollback_errors:
            keep_backups = True
            raise InstallError(
                f"{error}; rollback incomplete; backups retained in {staging}: "
                + "; ".join(rollback_errors)
            ) from error
        raise
    finally:
        if not keep_backups:
            try:
                clean_staging(staging)
            except (OSError, InstallError) as error:
                raise InstallError(f"Could not clean transaction directory {staging}: {error}") from error


def install(args):
    plugin = args.mode == "plugin"
    runtime = {name: ROOT / name for name in BUNDLE} if plugin else {
        name: ROOT / relative for name, relative in WORKSPACE.items()
    }
    source_inodes, source_dirs = source_layout(runtime)
    root = check_target(
        (args.plugins_dir or Path("~/.gemini/config/plugins")) / NAME
        if plugin else (args.target or Path(".")) / ".agents",
        source_dirs,
    )

    meta = root / ("install_meta.json" if plugin else ".advisor-auto-skill-manifest.json")
    old_meta = inventory(meta, source_inodes=source_inodes, file_only=True)
    owned, recorded_dirs = read_manifest(meta, args.mode, old_meta is not None, args.force)
    # Only these directories can be removed, regardless of manifest contents.
    managed_dirs = {root}
    if not plugin:
        for name in runtime:
            managed_dirs.update(p for p in (root / name).parents if root in p.parents)
    for directory in sorted(managed_dirs):
        check_destination(directory, source_dirs)
    existing_dirs = {p for p in managed_dirs if path_stat(p) is not None}
    cleanup = {p for p in managed_dirs if p.relative_to(root).as_posix() in recorded_dirs}
    plan = []
    expected = []
    desired = {}

    for name, src in runtime.items():
        dest = root / name
        actual = destination_record(dest, src, plugin, source_inodes)
        expected.append((dest, src, actual))
        if actual is not None and actual != owned.get(name) and not args.force:
            reason = "Locally modified or missing permission baseline" if name in owned else "Unmanaged"
            raise InstallError(f"{reason} entry: {dest}; use --force")
        data = None
        if args.uninstall:
            wanted = None
        elif args.link:
            wanted = {"type": "link", "target": str(src)}
        elif plugin:
            wanted = inventory(src)
        else:
            data = src.read_bytes()
            if name == "rules/paper-figures.md":
                data = RULE_HEADER + data
            wanted = file_record(data, stat.S_IMODE(src.stat().st_mode))
        if wanted is not None:
            desired[name] = wanted
        if actual != wanted:
            if actual is not None:
                preflight_remove(dest, actual)
            if wanted is not None:
                require_writable(dest.parent)
            plan.append(Change(dest, src, actual, wanted, data))

    if args.uninstall:
        meta_data = None
        change_meta = old_meta is not None
        # Predict empty managed directories bottom-up without touching unrelated
        # entries, and check all removals before performing any of them.
        removed = {entry.dest for entry in plan}
        if change_meta:
            removed.add(meta)
        prune = []
        for directory in sorted(cleanup & existing_dirs, key=lambda p: (-len(p.parts), p)):
            if all(child in removed for child in directory.iterdir()):
                require_writable(directory.parent)
                prune.append(directory)
                removed.add(directory)
    else:
        meta_data = (json.dumps({
            "owner": NAME,
            "mode": args.mode,
            "version": 1,
            "entries": desired,
            "directories": sorted(p.relative_to(root).as_posix()
                                  for p in cleanup | (managed_dirs - existing_dirs)),
        }, indent=2, sort_keys=True) + "\n").encode("utf-8")
        change_meta = old_meta is None or meta.read_bytes() != meta_data
        prune = []
    if change_meta:
        require_writable(meta.parent)
    if not (plan or change_meta or prune):
        print("No changes needed.")
        return
    transaction_parent(root, prune)

    prefix = "Would " if args.dry_run else ""
    for entry in plan:
        if entry.actual is not None:
            print(f"{prefix}remove {entry.dest}")
        if entry.wanted is not None:
            print(f"{prefix}install {entry.dest}" + (f" -> {entry.src}" if args.link else ""))
    if change_meta:
        action = "remove" if args.uninstall else "write"
        print(f"{prefix}{action} {meta}")
    for directory in prune:
        print(f"{prefix}remove empty directory {directory}")
    if not args.dry_run:
        apply(root, runtime, plugin, plan, expected, meta, old_meta, meta_data, change_meta, prune)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("plugin", "workspace"), default="plugin")
    parser.add_argument("--plugins-dir", type=Path, help="alternate global plugin directory")
    transfer = parser.add_mutually_exclusive_group()
    transfer.add_argument("--copy", action="store_true", help="copy the plugin bundle (default)")
    transfer.add_argument("--link", action="store_true", help="link each plugin entry to this checkout")
    parser.add_argument("--target", type=Path, help="workspace project directory (default: .)")
    parser.add_argument("--uninstall", action="store_true", help="remove installed entries")
    parser.add_argument("--force", action="store_true", help="replace or remove conflicting entries")
    parser.add_argument("--dry-run", action="store_true", help="preview without writing anything")
    args = parser.parse_args()
    if args.mode == "plugin" and args.target is not None:
        parser.error("--target is only available in workspace mode")
    if args.mode == "workspace" and (args.plugins_dir is not None or args.copy or args.link):
        parser.error("--plugins-dir, --copy and --link are only available in plugin mode")
    try:
        install(args)
    except (InstallError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
