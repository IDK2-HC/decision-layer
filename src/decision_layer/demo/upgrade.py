"""Upgrade generated demo files without replacing user definitions."""

from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import tempfile
import tomllib

import yaml

from ..project import PROJECT_FILE, Project
from ..project_scaffold import init_project


# Complete file-set fingerprints of the editable Python starters in 0.1.0a18.
_A18_STARTER_HASHES = {
    "ols": "4e42dd67079a599750cdfd34172962ecd13253a6c82445e500b0062626ff2b1f",
    "matching": "7c8e417d85b9f973e74ce1a4b6357e76a3f5e7d8cfe0ec38bd9d5a359fa555cd",
}


def _file_hashes(folder: Path):
    if folder.is_symlink():
        return None
    hashes = {}
    for path in folder.rglob("*"):
        if path.is_symlink():
            return None
        if path.is_file() and "__pycache__" not in path.relative_to(folder).parts:
            hashes[path.relative_to(folder).as_posix()] = sha256(
                path.read_bytes()
            ).hexdigest()
    return hashes


def _layout_v1_starters(assets):
    return json.loads(assets.joinpath("layout-v1-starters.json").read_text())


def upgrade_stock_python_starters(project: Project, assets):
    """Replace byte-for-byte stock Methods and retain their original sources."""
    backup = project.root / ".decision-layer/python-starters-sdk"
    if backup.is_symlink():
        raise ValueError("Sample Method backups must stay inside the project.")
    if project.methods_dir.is_symlink():
        return
    v1 = _layout_v1_starters(assets)
    kinds = []
    for kind, a18_hash in _A18_STARTER_HASHES.items():
        folder = project.methods_dir / kind
        original = backup / kind
        if (
            not folder.is_dir()
            or folder.is_symlink()
            or original.exists()
            or original.is_symlink()
        ):
            continue
        hashes = _file_hashes(folder)
        v1_hashes = {
            name.removeprefix(f"{kind}/"): digest
            for name, digest in v1.items()
            if name.startswith(f"{kind}/")
        }
        if hashes and (
            hashes == v1_hashes
            or sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
            == a18_hash
        ):
            kinds.append(kind)
    if not kinds:
        return
    if backup.exists() and not backup.is_dir():
        raise ValueError(f"Sample Method backup is not a directory: {backup}")

    with tempfile.TemporaryDirectory(
        prefix=".starter-upgrade-", dir=backup.parent
    ) as folder:
        staged = init_project(Path(folder) / "project", project.config.name)
        new_backup = not backup.exists()
        backup.mkdir(exist_ok=True)
        moved = []
        try:
            for kind in kinds:
                target = project.methods_dir / kind
                original = backup / kind
                target.replace(original)
                moved.append((original, target))
                (staged.methods_dir / kind).replace(target)
        except Exception:
            for original, target in reversed(moved):
                if target.exists():
                    shutil.rmtree(target)
                original.replace(target)
            if new_backup:
                backup.rmdir()
            raise
    print(
        f"Updated sample Methods: {', '.join(kinds)}. Previous files: {backup}.",
        flush=True,
    )


def _stock_metadata(path: Path, name: str) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    try:
        metadata = tomllib.loads(path.read_text())
        dependencies = metadata["project"]["dependencies"]
        if len(dependencies) != 1 or not re.fullmatch(
            r"decision-layer\[stats\]==[A-Za-z0-9.]+", dependencies[0]
        ):
            return False
        return metadata == {
            "build-system": {
                "requires": ["hatchling"],
                "build-backend": "hatchling.build",
            },
            "project": {
                "name": f"{name}-methods",
                "version": "0.1.0",
                "requires-python": ">=3.11",
                "dependencies": dependencies,
            },
            "tool": {"hatch": {"build": {"targets": {"wheel": {"packages": [name]}}}}},
        }
    except (ValueError, KeyError, TypeError):
        return False


def upgrade_empty_demo(project: Project) -> Project:
    """Called only after the demo ownership marker has been verified."""
    config_path = project.root / PROJECT_FILE
    if config_path.is_symlink():
        raise ValueError("Sample project configuration must not be a symlink.")
    config = yaml.safe_load(config_path.read_text())
    # Explicit settings, including a deliberate empty project, are authoritative.
    if "include_builtin_methods" in config:
        return project
    entries = project.methods_dir.rglob("*")
    if any(
        p.is_symlink()
        or (p.is_file() and p.name != "__init__.py" and "__pycache__" not in p.parts)
        for p in entries
    ):
        return project
    kinds = ("metric_lookup", "drilldown", "ols", "matching")
    if any((project.methods_dir / kind).exists() for kind in kinds):
        return project
    metadata_path = project.root / "pyproject.toml"
    originals = {config_path: config_path.read_bytes()}
    if _stock_metadata(metadata_path, project.config.name):
        originals[metadata_path] = metadata_path.read_bytes()
    created = []
    with tempfile.TemporaryDirectory(
        prefix=".starter-upgrade-", dir=project.root
    ) as folder:
        staged = init_project(Path(folder) / "project", project.config.name)
        try:
            for kind in kinds:
                destination = project.methods_dir / kind
                destination.mkdir()
                created.append(destination)
                shutil.copytree(
                    staged.methods_dir / kind, destination, dirs_exist_ok=True
                )
            if metadata_path in originals:
                content = (staged.root / "pyproject.toml").read_text()
                if project.config.config_version == 1:
                    content = content.replace(
                        'packages = ["methods"]',
                        f'packages = ["{project.config.name}"]',
                    )
                metadata_path.write_text(content)
            new_config = Path(folder) / PROJECT_FILE
            new_config.write_text(
                yaml.safe_dump(
                    {**config, "include_builtin_methods": False}, sort_keys=False
                )
            )
            new_config.replace(config_path)
        except Exception:
            for path, content in originals.items():
                path.write_bytes(content)
            for path in created:
                shutil.rmtree(path)
            raise
    return Project.find(project.root)


def upgrade_stock_layout(project, assets, asset_pairs):
    """Flatten an untouched a9 demo; custom projects keep their original layout."""
    import copy
    from ..project_scaffold import default_project_name

    root = project.root
    backup = root / ".decision-layer/layout-v1"
    package = root / project.config.name
    config_path = root / PROJECT_FILE
    if (
        project.config.config_version != 1
        or project.config.name != "sample_shop"
        or project.config.include_builtin_methods is not False
        or backup.exists()
        or (root / "methods").exists()
    ):
        return project
    marker = root / ".decision-layer/demo-dataset.json"
    if (
        not marker.is_file()
        or json.loads(marker.read_text()).get("dataset") != "complete-journey"
    ):
        return project
    if (
        not package.is_dir()
        or package.is_symlink()
        or not (package / "__init__.py").is_file()
        or any(
            p.name not in {"methods", "__init__.py", "__pycache__"}
            for p in package.iterdir()
        )
        or (package / "__init__.py").read_bytes() != b""
    ):
        return project
    if _file_hashes(project.methods_dir) != _layout_v1_starters(assets):
        return project
    for relative, source in asset_pairs:
        path = root / relative
        if (
            path.is_symlink()
            or not path.is_file()
            or path.read_bytes() != assets.joinpath(source).read_bytes()
        ):
            return project
    asset_paths = {relative for relative, source in asset_pairs}
    for path in (root / "journey").rglob("*"):
        if path.is_symlink() or (
            path.is_file()
            and "__pycache__" not in path.parts
            and path.relative_to(root).as_posix() not in asset_paths
        ):
            return project
    metadata_path = root / "pyproject.toml"
    if metadata_path.is_symlink() or not metadata_path.is_file():
        return project
    previous_metadata = tomllib.loads(metadata_path.read_text())
    dependencies = previous_metadata.get("project", {}).get("dependencies", [])
    if len(dependencies) != 1 or not re.fullmatch(
        r"decision-layer\[stats,mcp\]==[A-Za-z0-9.]+", dependencies[0]
    ):
        return project
    moved = []
    with tempfile.TemporaryDirectory(
        prefix=".layout-upgrade-", dir=root / ".decision-layer"
    ) as folder:
        staged = init_project(Path(folder) / "project", default_project_name(root))
        expected_metadata = copy.deepcopy(
            tomllib.loads((staged.root / "pyproject.toml").read_text())
        )
        expected_metadata["project"].update(
            name=project.config.name + "-methods", dependencies=dependencies
        )
        expected_metadata["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] = [
            project.config.name
        ]
        if previous_metadata != expected_metadata:
            return project
        new_readme = (staged.root / "README.md").read_text()
        old_readme = new_readme.replace(
            "# " + staged.config.name + "\n", "# " + project.config.name + "\n", 1
        ).replace(
            "Edit Skills and Python calculations in `methods/`. Reusable procedures live in `recipes/`.\n",
            f"Skill and Python definitions live in `{project.config.name}/methods/` files.\n",
        )
        readme = root / "README.md"
        replace_readme = (
            readme.is_file()
            and not readme.is_symlink()
            and readme.read_text() == old_readme
        )
        backup.mkdir()

        def move(source, destination):
            source.replace(destination)
            moved.append((source, destination))

        try:
            move(project.methods_dir, root / "methods")
            move(package, backup / "package")
            for path in (
                root / "compose.yaml",
                root / "journey",
                config_path,
                metadata_path,
            ):
                move(path, backup / path.name)
            for path in (config_path, metadata_path):
                path.write_bytes((staged.root / path.name).read_bytes())
            if replace_readme:
                move(readme, backup / "README.md")
                readme.write_text(new_readme)
        except Exception:
            for source, destination in reversed(moved):
                if source.is_file():
                    source.unlink()
                destination.replace(source)
            backup.rmdir()
            raise
    print(
        "Project layout updated: methods/. Previous generated files are kept in .decision-layer/layout-v1/.",
        flush=True,
    )
    return Project.find(root)
