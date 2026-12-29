"""Compare executable source, static assets and packaged modules without exporting code."""

import ast
import hashlib
import tomllib
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile


def _roots(base):
    roots = {
        "core": base / ("ely" if (base / "ely").exists() else "src/ely"),
        "GameSmith": base / "gamesmith",
        "desktop_app": base / "desktop/app",
        "desktop_build": base / "desktop",
        "desktop_vendor": base / "desktop/vendor",
        "desktop_tests": base / "desktop/tests",
        "desktop_tools": base / "desktop/tools",
        "skills_content": base / "bundled_skills",
        "devtools": base / "tools",
        "evals": base / "evals",
        "tests": base / "tests",
        "scripts": base / "scripts",
        "systemd": base / "systemd",
    }
    for manifest in [
        *(base / "plugins").glob("*/plugin.toml"),
        *(base / "modules").glob("*/*/plugin.toml"),
    ]:
        name = tomllib.loads(manifest.read_text(encoding="utf8"))["name"]
        if name in roots:
            raise ValueError(f"Duplicate area {name}")
        roots[name] = manifest.parent
    for name, root in list(roots.items()):
        if (
            name not in {"desktop_build", "tests", "desktop_tests", "devtools", "evals"}
            and (root / "tests").is_dir()
        ):
            roots[name + ".tests"] = root / "tests"
    return roots


def _files(folder):
    if folder is None:
        return {}
    ignored = {
        "__pycache__",
        ".git",
        ".pytest_cache",
        ".ruff_cache",
        "target",
        "node_modules",
    }
    return {
        f.relative_to(folder).as_posix(): f
        for f in sorted(folder.rglob("*"))
        if not ignored.intersection(f.relative_to(folder).parts)
        and not f.is_symlink()
        and f.is_file()
        and f.suffix not in {".pyc", ".pyo"}
    }


def _functions(rel, raw):
    tree = ast.parse(raw, filename=rel)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if ast.get_docstring(node, clean=False) is not None:
                node.body.pop(0)
    for item in tree.body:
        cls = isinstance(item, ast.ClassDef)
        for fn in item.body if cls else [item]:
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield (
                    (rel, item.name if cls else "", fn.name),
                    hashlib.sha256(ast.dump(fn).encode()).digest(),
                )


def _snapshot(folder, area):
    if area == "desktop_build":
        candidates = {
            f.name: f
            for f in folder.glob("Cargo.*")
            if f.is_file() and not f.is_symlink()
        }
    else:
        candidates = _files(folder)
    files, functions, providers = {}, defaultdict(set), set()
    for rel, file in candidates.items():
        if rel.startswith("tests/") and area not in {
            "tests",
            "desktop_tests",
            "devtools",
            "evals",
        }:
            continue
        raw = file.read_bytes()
        files[rel] = hashlib.sha256(raw).digest()
        if rel == "plugin.toml":
            providers.update(tomllib.loads(raw.decode()).get("provides", []))
        if rel.endswith(".py"):
            for symbol, digest in _functions(rel, raw):
                functions[symbol].add(digest)
    return files, functions, providers


def _dsp(path):
    return [
        body
        for line in path.read_text(encoding="utf8").splitlines()
        if (body := line.partition("//")[0].strip())
    ]


def _archive(catalog, area):
    module, prefix = {
        "GameSmith": ("gamesmith", "app/gamesmith/"),
        "skills_content": ("skills", "bundled/"),
    }.get(area, (area, ""))
    file = catalog / (module + ".zip")
    if not file.is_file():
        return {}
    with ZipFile(file) as archive:
        root = module + "/" + prefix
        return {
            key[len(root) :]: hashlib.sha256(archive.read(key)).digest()
            for key in archive.namelist()
            if key.startswith(root)
        }


def runtime_delta(source, installed, public, catalog=None, *, details=None):
    """Measure both reference trees. Missing names require manual scenario review."""
    roots = [_roots(Path(p)) for p in (source, installed, public)]
    result = {}
    for area in sorted(set().union(*roots)):
        if area in {"gm", "gm.tests"}:
            continue
        (a, x, services), (b, y, active), (c, z, new) = (
            _snapshot(tree.get(area), area) for tree in roots
        )
        by_body = defaultdict(list)
        for key, hashes in z.items():
            for digest in hashes:
                by_body[digest].append(key)
        count = Counter()
        differences = defaultdict(list)
        for key in sorted(x.keys() | y.keys()):
            ref = x.get(key, set()) | y.get(key, set())
            if z.get(key, set()) & ref:
                status = "unchanged"
            elif key in z:
                status = "changed"
            elif any(by_body.get(h) for h in ref):
                status = "relocated"
            else:
                status = "unmatched"
            count[status] += 1
            if status != "unchanged":
                differences[status].append(".".join(filter(None, key)))
        moved = set()
        if area == "music":
            for name in sorted((a.keys() | b.keys()) - c.keys()):
                path = Path(name)
                if (
                    path.parent.as_posix() != "instruments"
                    or path.suffix not in {".dsp", ".lib"}
                    or path.name not in c
                    or path.name in a
                    or path.name in b
                ):
                    continue
                moved.add(path.name)
                for tree, reference in zip(roots[:2], (a, b), strict=True):
                    if name in reference:
                        digest = reference.pop(name)
                        if _dsp(tree[area] / name) == _dsp(roots[2][area] / path.name):
                            digest = c[path.name]
                        reference[path.name] = digest
        differences["moved_files"] = sorted(moved)
        missing = sorted((a.keys() | b.keys()) - c.keys())
        changed = [
            k
            for k in sorted(c)
            if (k in a or k in b) and c[k] not in (a.get(k), b.get(k))
        ]
        differences.update(
            missing_files=missing,
            changed_files=changed,
            missing_providers=sorted((services | active) - new),
        )
        packaged = catalog is not None and (
            "plugin.toml" in c or area in {"GameSmith", "skills_content"}
        )
        if packaged:
            files = _archive(Path(catalog), area)
            differences["archive_gaps"] = [
                k
                for k in c
                if c[k] != files.get(k)
                and not (area == "GameSmith" and k == "ruff.toml")
            ]
        if details is not None:
            details[area] = dict(differences)
        result[area] = {
            "reference": len(x.keys() | y.keys()),
            "public": len(z),
            "installed_only": len(y.keys() - x.keys()),
            "reference_variants": sum(x[k] != y[k] for k in x.keys() & y.keys()),
            **{
                name: count[name]
                for name in ("unchanged", "changed", "relocated", "unmatched")
            },
            "missing_providers": len(differences["missing_providers"]),
            "missing_files": len(missing),
            "moved_files": len(moved),
            "changed_files": len(changed),
            "extra_files": len(c.keys() - a.keys() - b.keys()),
            "archive_gaps": len(differences["archive_gaps"]) if packaged else None,
        }
    return {
        "scope": "Excludes GM. Top-level Python functions and methods, ignoring docstrings. "
        "Matches either reference. Relocation candidates share a body and name. "
        "Archive comparison checks public inputs. No behavioural equivalence is asserted.",
        "areas": result,
    }
