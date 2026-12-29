# Install selected modules

[English](modules.md) · [Русский](modules.ru.md) · [日本語](modules.ja.md) · [中文](modules.zh.md)

The core runs with an empty module list. Install only the features you need. The examples use Bash in a fresh virtual environment with the core installed. Use the same profile for installation and launch.

## Try a local release

Run from the source directory. The packager writes nine separate ZIP files and a catalog to a temporary folder. Only selected modules enter the profile.

```sh
export ELY_HOME="$(mktemp -d)"
release="$(mktemp -d)"
python tools/package_modules.py trace habits tom affect traits rss music design video --with-vcsl --output "$release"
catalog="$release/catalog.json"
digest="$(python -c 'import hashlib,sys,pathlib; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())' "$catalog")"
ely-modules "$catalog" --sha256 "$digest"
ely-modules "$catalog" traits rss --dry-run --sha256 "$digest"
ely-modules "$catalog" traits rss --sha256 "$digest"
ely-preview plugins
```

The last command should list just traits and rss. Run `ely-modules` again with new names to add other features. A requested module already present in the profile stops the operation. A matching installed dependency can be reused. Restart any running client after installation.

## Reuse a verified module set

With a current release catalog, close the clients and run the same selection on each machine.

```sh
ely-modules "$catalog" traits rss music --ensure --dry-run --sha256 "$digest"
ely-modules "$catalog" traits rss music --ensure --sha256 "$digest"
```

The installer verifies existing modules and transitive dependencies against the file names and SHA-256 digests for the configured language. Python bytecode caches are ignored. Only missing module ZIPs are requested. A local edit, missing asset, redirected file or legacy catalog without the required installed checksums stops reuse. Keep local edits and resolve the difference before retrying. This command does not update external runtimes or models.

## Add the standard assistant

The full release catalog advertises `standard` when it contains all 36 base plugins. Profiles use 35 of these unless the configured language is Russian. The catalog ZIPs support all locales. The installer filters their contents before writing to the profile. The nine-module example above is a partial catalog. Set `catalog` to the full catalog path or HTTPS URL and `digest` to its trusted SHA-256 value. Stop running clients and check that `ELY_HOME` points to your intended public profile.

```sh
ely-modules "$catalog" standard --dry-run --sha256 "$digest"
ely-modules "$catalog" standard --sha256 "$digest"
```

This mode reuses compatible plugins already on disk and fetches missing modules. It adds support for Telegram and Mini App when those clients are already configured. A version conflict stops the upgrade. New modules with elevated permissions stay disabled. The installer extends your existing disabled list and preserves previous exclusions. If it cannot safely edit a custom TOML layout, add the new exclusions by hand before retrying. Existing service selections take precedence. The command installs plugins and defaults only. Upgrade your core separately if it predates this option.

## Add optional DAW samples

The local example includes the VCSL option. The sample library is independent of the nine plugins. Check the destination and space first. The preview reads only the catalog.

```sh
ely-modules "$catalog" --sha256 "$digest" --vcsl --dry-run
```

To install, choose **one** source. Use `--vcsl` to download the upstream archive, even when the catalog itself is local. Use `--vcsl-source "path/to/VCSL"` to copy from a matching local directory or tar.gz. Both modes also read two small metadata files from the catalog location.

```sh
ely-modules "$catalog" --sha256 "$digest" --vcsl
```

You can combine modules and samples in one command, for example `ely-modules "$catalog" tom --vcsl-source "path/to/VCSL" --sha256 "$digest"`. If VCSL is already installed, omit both sample flags. Allow 6.2 GB of free space plus space for your chosen modules. The library includes playable instrument definitions. The DAW application is still being ported. See [VCSL](vcsl.md) for verification and licensing.

## Install from HTTPS

Only use a release you trust. Modules execute Python code with your account permissions when the application loads them. Obtain the catalog SHA-256 from a trusted release announcement. The checksum alone does not establish authorship. This preview does not ship a public release URL.

```sh
read -r -p "HTTPS catalog URL > " catalog
read -r -p "Trusted catalog SHA-256 > " digest
ely-modules "$catalog" --sha256 "$digest"
ely-modules "$catalog" tom habits --dry-run --sha256 "$digest"
ely-modules "$catalog" tom habits --sha256 "$digest"
```

Listing and preview fetch only the catalog. Installation resolves required modules first and downloads each selected ZIP once. All archives must pass size, checksum, layout, Python syntax and manifest checks before any module is moved into the profile. Each move is separate. If the filesystem fails during that final step, check which modules were installed before retrying.

## Prepare a release

Serve catalog.json next to the unchanged ZIP filenames under the same HTTPS directory. Publish the catalog digest separately. Use a fresh directory per build and include all required modules. The catalog pins the exact core version and contains each module's version, byte count, SHA-256 and required module names. Use `--with-vcsl` at packaging time to offer the sample library. In that case publish vcsl-files.json and vcsl-instruments.json alongside the catalog. The core pins the checksums for these files. The WAV archive stays upstream.
