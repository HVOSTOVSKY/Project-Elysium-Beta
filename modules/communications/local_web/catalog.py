"""Read desktop catalogs from the plug-in registry and campaign database."""


def plugin_catalog(registry) -> dict:
    rows = []
    for status in registry.status_table():
        entry = registry.plugins[status["name"]]
        commands = []
        for name in sorted(entry.tools):
            spec = registry.tools.get(name)
            if spec is not None and spec.owner == status["name"]:
                commands.append({"name": name, "description": spec.description})
        rows.append(
            {
                **status,
                "description": entry.manifest.description,
                "requires": list(entry.manifest.requires),
                "commands": commands,
            }
        )
    return {"plugins": rows}


def party_rows(db) -> tuple[list, dict[str, str]]:
    from ely.core.scope import current_scope

    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='gm_campaign'"
    ).fetchone():
        return [], {}
    return db.execute(
        "SELECT campaign,scope,COALESCE(NULLIF(json_extract(world,'$.title'),''),"
        "json_extract(world,'$.world'),campaign),rowid FROM gm_campaign WHERE scope=? ORDER BY rowid DESC",
        (current_scope(),),
    ).fetchall(), {}
