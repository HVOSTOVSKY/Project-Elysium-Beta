"""Compare source contracts with both reference trees without exporting their contents."""

import argparse
import ast
import hashlib
import json
import sys
import tomllib
from pathlib import Path

if __package__:
    from .runtime_delta import runtime_delta
else:
    from runtime_delta import runtime_delta

ROOT = Path(__file__).resolve().parents[1]


def parameters(fn):
    args = [*fn.args.posonlyargs, *fn.args.args]
    required = len(args) - len(fn.args.defaults)
    positional = [(a.arg, i < required) for i, a in enumerate(args)
                  if a.arg not in {"self", "cls"}]
    keywords = [(a.arg, d is None) for a, d in
                zip(fn.args.kwonlyargs, fn.args.kw_defaults, strict=True)]
    return tuple(positional + keywords)


def classic_calls(public, trees):
    """Check the bound client separately without relaxing the direct API check."""
    path = public / "plugins/gm/classic.py"
    methods = {}
    if path.is_file() and not path.is_symlink():
        for node in ast.parse(path.read_bytes()).body:
            if isinstance(node, ast.ClassDef) and node.name == "ClassicParty":
                methods = {"tool:" + f.name: parameters(f) for f in node.body
                           if isinstance(f, ast.FunctionDef) and f.name.startswith("gm_")}
    result = {}
    for ref in ("source", "installed"):
        tools = trees[ref].get("gm", (None, None, {}))[2]
        exact = removed = missing = changed = 0
        for key, signatures in tools.items():
            if key not in methods:
                missing += 1
            elif signatures == {methods[key]}:
                exact += 1
            elif (key == "tool:gm_party" and len(signatures) == 1
                  and all(sig[:len(methods[key])] == methods[key]
                          and len(sig) == len(methods[key]) + 2
                          and not any(required for _, required in sig[len(methods[key]):])
                          for sig in signatures)):
                removed += 1
            else:
                changed += 1
        result[ref] = {"total": len(tools), "same_arguments": exact,
                       "party_without_two_optional_arguments": removed,
                       "missing": missing, "other_differences": changed}
    return result


def plugins(root):
    manifests = sorted((root / "plugins").glob("*/plugin.toml"))
    manifests.extend(sorted((root / "modules").glob("*/*/plugin.toml")))
    result = {}
    for manifest in manifests:
        meta = tomllib.loads(manifest.read_text(encoding="utf8"))
        name = meta["name"]
        if name in result:
            raise ValueError(f"Duplicate manifest {name}")
        signatures = set()
        arguments = {}
        count = 0
        for src in sorted(manifest.parent.rglob("*.py")):
            if "tests" in src.parts or src.name.startswith("test_") or src.is_symlink():
                continue
            count += 1
            for fn in ast.walk(ast.parse(src.read_bytes())):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for dec in fn.decorator_list:
                    if not isinstance(dec, ast.Call):
                        continue
                    label = getattr(dec.func, "id", "")
                    if label == "tool":
                        alias = next((kw.value.value for kw in dec.keywords
                                      if kw.arg == "name" and isinstance(kw.value, ast.Constant)), None)
                        name_key = "tool:" + (alias or fn.name)
                        signatures.add(name_key)
                        arguments.setdefault(name_key, set()).add(parameters(fn))
                    if label == "hook" and dec.args and isinstance(dec.args[0], ast.Constant):
                        signatures.add("hook:" + str(dec.args[0].value))
        result[name] = (signatures, count, arguments)
    if not result:
        raise ValueError("Reference tree has no plugins")
    return result


def native(root):
    base = root / "desktop/app"
    return {p.relative_to(base).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in ("src", "ui") for p in (base / folder).rglob("*")
            if p.suffix in {".rs", ".slint", ".tsv"} and p.is_file() and not p.is_symlink()}


def surfaces(root):
    """Measure code outside tool decorators without exporting private symbol names."""
    core = root / "ely" if (root / "ely").is_dir() else root / "src/ely"
    roots = {"core": core, "GameSmith": root / "gamesmith"}
    for manifest in [*(root / "plugins").glob("*/plugin.toml"), *(root / "modules").glob("*/*/plugin.toml")]:
        name = tomllib.loads(manifest.read_text(encoding="utf8"))["name"]
        roots["plugin/" + name] = manifest.parent
    result = {}
    for name, base in roots.items():
        files, definitions, bodies = set(), set(), set()
        for file in sorted(base.rglob("*.py")):
            rel = file.relative_to(base)
            if file.is_symlink() or "tests" in rel.parts or file.name.startswith("test_"):
                continue
            files.add(rel.as_posix())
            tree = ast.parse(file.read_bytes())
            for item in tree.body:
                cls = isinstance(item, ast.ClassDef)
                for node in item.body if cls else [item]:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        symbol = (rel.as_posix(), item.name if cls else "", node.name)
                        definitions.add(symbol)
                        digest = hashlib.sha256(ast.dump(node).encode()).digest()
                        bodies.add((*symbol, digest))
        result[name] = {"files": files, "definitions": definitions, "bodies": bodies}
    return result


def coverage(repos):
    groups = {name: surfaces(root) for name, root in repos.items()}
    result = {}
    for name in sorted(set().union(*groups.values())):
        a, b, c = (groups[key].get(name, {}) for key in ("source", "installed", "public"))
        row = {}
        for label in ("files", "definitions", "bodies"):
            source, installed, public = (record.get(label, set()) for record in (a, b, c))
            reference = source | installed
            if label == "bodies":
                row["unchanged_definitions"] = len(public & reference)
                row["installation_only_variants"] = len(installed - source)
            else:
                row[label] = {"reference": len(reference), "public": len(public),
                              "unmatched": len(reference - public)}
        result[name] = row
    return result


def skill_snapshot(source, installed, public=ROOT):
    """Keep the three digests separate so translations need no byte equality."""
    from modules.agent.skills.library import split_frontmatter

    files = {}
    for side, root in (("source", source), ("installed", installed), ("public", public)):
        for area, alternative in (
            ("bundled_skills", "modules/agent/skills/bundled"),
            ("plugins/skills", "modules/agent/skills"),
        ):
            folder = root / area
            if not folder.is_dir():
                folder = root / alternative
            if folder.is_symlink():
                continue
            for path in folder.rglob("*"):
                rel = path.relative_to(folder)
                if not path.is_file() or path.is_symlink() or {"__pycache__", "_retired"} & set(rel.parts):
                    continue
                if area == "plugins/skills" and rel.parts[0] == "bundled":
                    continue
                key = f"{area}/{rel.as_posix()}"
                content = path.read_bytes()
                row = files.setdefault(key, {})
                row[side] = hashlib.sha256(content).hexdigest()
                if rel.name == "SKILL.md" and area == "bundled_skills":
                    _, body = split_frontmatter(content.decode("utf8", errors="replace"))
                    row[side + "_body"] = hashlib.sha256(body.strip().encode()).hexdigest()
    return files


def skill_review(previous, current):
    """Flag drift even when filenames and exported tools are unchanged."""
    changes = {}
    for key in sorted(previous.keys() | current.keys()):
        old, new = previous.get(key, {}), current.get(key, {})
        if all(old.get(k) == new.get(k) for k in ("source", "installed", "public")):
            continue
        if not new or not ({"source", "installed"} & new.keys()):
            reason = "reference_removed" if old.keys() & {"source", "installed"} else "public_only"
        elif "public" not in new:
            reason = "missing_public"
        elif new.get("source") != new.get("installed"):
            reason = "source_install_differ"
        elif new["public"] == old.get("public"):
            reason = "public_unchanged"
        elif (old.get("source_body") and new.get("source_body")
              and old["source_body"] != new["source_body"]
              and old.get("public_body") and old["public_body"] == new.get("public_body")):
            reason = "public_body_unchanged"
        elif all(new[k] == old.get(k) for k in ("source", "installed")):
            reason = "public_only"
        else:
            reason = "changed_together"
        changes[key] = reason
    return changes


def skill_folder(root):
    folder = root / "bundled_skills"
    return folder if folder.is_dir() else root / "modules/agent/skills/bundled"


def skill_contracts(source, installed, public=ROOT):
    """Compare the effective metadata of translations without copying guide text."""
    from modules.agent.skills.library import parse

    def guides(root):
        folder = skill_folder(root)
        if folder.is_symlink():
            return {}
        return {p.parent.name: parse(p) for p in folder.glob("*/SKILL.md")
                if p.is_file() and not p.is_symlink() and not p.parent.is_symlink()}

    original, live, release = map(guides, (source, installed, public))
    locale = public / "locales/ru.toml"
    terms = tomllib.loads(locale.read_text(encoding="utf8")).get("skill_terms", {}) if locale.is_file() else {}
    issues = {}
    names = original.keys() | live.keys()
    for name in sorted(names):
        candidate = release.get(name)
        if not candidate:
            issues[name] = ["missing_public"]
            continue
        tags = {word.strip().casefold() for word in candidate.tags + terms.get(name, "").split(",")}
        failures = set()
        if candidate.name != name:
            failures.add("name")
        for reference in (original, live):
            if name not in reference:
                continue
            guide = reference[name]
            if not guide:
                failures.add("unreadable_reference")
                continue
            if guide.body.strip() and not candidate.body.strip():
                failures.add("body")
            if guide.stage != candidate.stage:
                failures.add("stage")
            if set(guide.requires) != set(candidate.requires):
                failures.add("requires")
            if not set(guide.tools).issubset(candidate.tools):
                failures.add("tools")
            if any(tag.casefold() not in tags for tag in guide.tags):
                failures.add("tags")
        if failures:
            issues[name] = sorted(failures)
    return {"checked": len(names), "issues": issues}


def companions(root):
    core = root / "ely"
    if not core.is_dir():
        core = root / "src/ely"
    skills = skill_folder(root)
    return {
        "core": {p.relative_to(core).as_posix() for p in core.rglob("*.py")
                 if p.is_file() and not p.is_symlink()},
        "skills": {p.parent.name for p in skills.glob("*/SKILL.md") if p.is_file() and not p.is_symlink()},
        "skill_files": {p.relative_to(skills).as_posix() for p in skills.rglob("*")
                        if p.is_file() and not p.is_symlink()
                        and not {"__pycache__", "_retired"} & set(p.parts)},
        "gamesmith": all((root / "gamesmith" / filename).is_file()
                         for filename in ("__main__.py", "cli.py", "ui.py", "library.py",
                                          "managed_mods.py", "sessions.py", "tuning.py")),
    }


def compare(source, installed, public=ROOT):
    repos = {"source": source, "installed": installed, "public": public}
    trees = {key: plugins(root) for key, root in repos.items()}
    extras = {key: companions(root) for key, root in repos.items()}
    outside = {}
    for section in ("core", "skills", "skill_files"):
        source_names = extras["source"][section] | extras["installed"][section]
        target_names = extras["public"][section]
        outside[section] = {**{key: len(group[section]) for key, group in extras.items()},
                            "matched": len(source_names & target_names),
                            "missing_count": len(source_names - target_names)}
    outside["gamesmith_app"] = {k: v["gamesmith"] for k, v in extras.items()}
    stats = {}
    for name in sorted(set().union(*trees.values())):
        row = {key: tree.get(name, (set(), 0, {})) for key, tree in trees.items()}
        missing = (row["source"][0] | row["installed"][0]) - row["public"][0]
        stats[name] = {key: {"python": size, "tools": sum(x.startswith("tool:") for x in sig),
                             "hooks": sum(x.startswith("hook:") for x in sig)}
                       for key, (sig, size, _) in row.items()}
        changed = {key for ref_name in ("source", "installed")
                   for key, forms in row[ref_name][2].items()
                   if key in row["public"][2] and forms.isdisjoint(row["public"][2][key])}
        stats[name]["missing_count"] = len(missing)
        stats[name]["changed_arguments_count"] = len(changed)
        stats[name]["changed_arguments"] = sorted(changed)
        if name == "gm":
            campaign_only = set()
            for key in changed:
                direct = row["public"][2][key]
                references = [row[ref][2][key] for ref in ("source", "installed") if key in row[ref][2]]
                if all(direct == {(("campaign", True), *params) for params in signatures}
                       for signatures in references):
                    campaign_only.add(key)
            stats[name]["campaign_argument_only"] = sorted(campaign_only)
            stats[name]["other_argument_changes"] = sorted(changed - campaign_only)
        else:
            stats[name]["missing"] = sorted(missing)
    clients = {key: native(root) for key, root in repos.items()}
    ref = clients["source"]
    target = clients["public"]
    banks = [p for p in ref if p.endswith(".tsv")]
    return {
        "scope": "Static declarations only. Registration, behaviour and platform support require tests.",
        "manifests": {key: len(tree) for key, tree in trees.items()},
        "missing_modules": sorted((trees["source"].keys() | trees["installed"].keys())
                                  - trees["public"].keys()),
        "desktop": {"files": {k: len(v) for k, v in clients.items()},
                    "missing": sorted((ref.keys() | clients["installed"].keys()) - target.keys()),
                    "tables": len(banks),
                    "different_tables": sorted(p for p in banks if ref[p] != target.get(p)
                                               or ref[p] != clients["installed"].get(p))},
        "outside_manifests": outside,
        "skill_contracts": skill_contracts(source, installed, public),
        "python_surfaces": coverage(repos),
        "bound_campaign": classic_calls(public, trees),
        "plugins": stats,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--installed", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "docs/release/parity.json")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--runtime-report", type=Path, help="Additional non-GM file and implementation census")
    parser.add_argument("--catalog", type=Path, help="Directory containing release module ZIPs")
    parser.add_argument("--skill-snapshot", type=Path, help="Local digest inventory for the next skills review")
    parser.add_argument("--skill-baseline", type=Path, help="Earlier skill snapshot to compare against")
    args = parser.parse_args()
    review = {}
    if args.skill_snapshot or args.skill_baseline:
        snapshot = skill_snapshot(args.source, args.installed)
        if args.skill_baseline:
            if args.skill_snapshot and args.skill_snapshot.resolve() == args.skill_baseline.resolve():
                parser.error("Save the new snapshot separately from the baseline")
            prior = json.loads(args.skill_baseline.read_text(encoding="utf8"))
            review = skill_review(prior, snapshot)
        if args.skill_snapshot:
            args.skill_snapshot.write_text(json.dumps(snapshot, sort_keys=True, indent=2) + "\n", encoding="utf8")
    if args.runtime_report:
        delta = runtime_delta(args.source, args.installed, ROOT, args.catalog)
        args.runtime_report.write_text(json.dumps(delta, indent=2) + "\n", encoding="utf8")
    report = compare(args.source, args.installed)
    if args.skill_baseline:
        report["skill_review"] = review
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    gaps = sum(row["missing_count"] for row in report["plugins"].values())
    changed = sum(row["changed_arguments_count"] for row in report["plugins"].values())
    desktop = report["desktop"]
    print("Tools with changed parameter names, order or required fields", changed)
    print(report["manifests"], "missing contracts", gaps, "desktop files missing", len(desktop["missing"]))
    extra = report["outside_manifests"]
    print("Outside manifests", extra)
    contracts = report["skill_contracts"]
    print("Skill guides checked", contracts["checked"], "with issues", len(contracts["issues"]))
    app = extra["gamesmith_app"]
    standalone_gap = (app["source"] or app["installed"]) and not app["public"]
    missing_symbols = sum(item["definitions"]["unmatched"]
                          for item in report["python_surfaces"].values())
    print("Reference definitions without a same-path match", missing_symbols)
    review_required = any(v not in {"changed_together", "public_only"} for v in review.values())
    if args.strict and (contracts["issues"] or review_required or standalone_gap or missing_symbols or extra["skill_files"]["missing_count"]
                        or extra["skills"]["missing_count"]
                        or extra["core"]["missing_count"] or gaps or changed or report["missing_modules"] or desktop["missing"]
                        or not desktop["tables"] or desktop["different_tables"]):
        raise SystemExit(1)


if __name__ == "__main__":
    sys.path[:0] = [str(ROOT), str(ROOT / "src")]
    main()
