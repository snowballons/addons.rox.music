# What rox reads

rox's Add-ons window reads a handful of static JSON files and pictures from one https address. This repository builds them, but anything that serves the same files works: add its address to rox under Settings, Application, Add-ons Listings. This page is the contract. rox's side of it is `rox-net/src/sources/addons.rs` in the [rox repository](https://github.com/zealsprince/rox).

## The address

An address is `https://` and a host, with an optional port. No path, query, fragment or credentials. Everything below lives under `<address>/v1/`:

| Path | What |
|---|---|
| `index.json` | Every package, with its newest version |
| `packages/<kind>/<id>.json` | One package's record: its description, pictures and every version |
| Pictures and files | Wherever the index and records say, as plain paths under `v1/` |

rox fetches the index, records and pictures with no redirect followed and ten seconds for each request. Each has to stay under its cap, and the JSON has to be UTF-8:

| What | Cap |
|---|---|
| `index.json` | 4 MiB |
| A record | 256 KiB |
| A picture | 2 MiB, served with an `image/` content type |
| A package file | 256 MiB |

## Names and paths

An `id` is 1 to 64 characters of lowercase letters, digits and hyphens, not starting with a hyphen. A package is known by its kind and id together, written `<kind>/<id>`, so a renderer and a workspace can share an id.

A path is up to 255 characters of parts split by `/`. Each part is letters, digits, `.`, `_` and `-`, and isn't `.` or `..`.

A package file can be a path, or an https link to another host. A link is held to the same rule for its path, plus `~ + @ %`, with no query, fragment or credentials, up to 1024 characters. rox follows up to five redirects for a linked file, each to https. Either way the download has to match the stated `bytes` and `sha256`, or rox refuses it.

## index.json

```json
{
  "version": 1,
  "generated": "2026-12-18T04:08:07Z",
  "packages": [
    {
      "id": "someone-aurora",
      "kind": "workspace",
      "name": "Aurora",
      "author": "someone",
      "summary": "One line about it.",
      "tags": ["dark", "canvas"],
      "license": "MIT",
      "preview": "previews/aurora/main.png",
      "latest": {
        "version": "1.0.0",
        "file": "https://github.com/someone/aurora/releases/download/v1.0.0/someone-aurora.roxw",
        "bytes": 3444978,
        "sha256": "4b4ac091dcac460ebe8935a3c81b64b0324c1007f090a3fa17b387d7572d7823",
        "min_rox": "2.0.0",
        "requires": ["renderer/someone-aurora"]
      },
      "source": "github:someone/aurora",
      "source_url": "https://github.com/someone/aurora"
    }
  ]
}
```

`version` has to be `1`. rox reads each entry in `packages` on its own: one it can't read is dropped with a line in its log, and the rest still list. A second entry with the same kind and id is dropped too.

| Field | Required | What rox does with it |
|---|---|---|
| `id` | Yes | See names above |
| `kind` | Yes | `workspace`, `renderer` or `plugin`. Any other kind is dropped |
| `name`, `author`, `summary` | Yes | Shown as plain text |
| `tags` | No | A list of words, shown in the details and searched |
| `license` | No | Shown in the details |
| `preview` | No | A path to the picture on the package's card |
| `latest` | Yes | The newest version, below |

`latest`:

| Field | Required | |
|---|---|---|
| `version` | Yes | Shown as written |
| `file` | Yes | A path or a link. Its extension has to match the kind: `.roxw` for a workspace, `.roxr` for a renderer, `.roxp` for a plugin |
| `bytes` | Yes | Above 0 and at most 256 MiB |
| `sha256` | Yes | 64 lowercase hex characters |
| `min_rox` | Yes | A semver version. A build older than it shows the package and won't install it. A prerelease of rox counts as its release, so 2.0.0-rc.1 installs a package that asks for 2.0.0 |
| `requires` | No | `<kind>/<id>`s the package uses, of a kind Add-ons lists. Anything else drops the entry. Installing a workspace from Add-ons installs these too, switched off |

These fields describe where a package comes from and how it runs. rox reads each one on its own, and one that doesn't read is left out without dropping the entry:

| Field | Read as | When it doesn't read |
|---|---|---|
| `source` | `<forge>:<owner>/<repo>`, shown as text | Left out |
| `source_url` | An https link to a plain host, shown as a link | Left out |
| `downloads`, `stars` | Whole numbers, zero or more | Left out |
| `sandbox` | `sandboxed` or `unconfined`, for a renderer or a plugin | Treated as unknown, listed with the unconfined ones |
| `asks` | Beside `sandboxed`: `network` (true or false), `hosts` (plain hosts, only with `network`), `read` (folder names) | Treated as unknown |
| `programs` | Program names the package runs, no paths | Left out |
| `platforms` | `<os>-<arch>` keys like `linux-x86_64`, `macos-aarch64` or `windows-x86_64` | No build anywhere |
| `unstable` | Platform keys, each with a line of plain text up to 140 characters: `{ "windows-x86_64": "The window flickers while it's moved." }` | Left out |

An entry with no `platforms` runs everywhere, which is right for a workspace. A renderer or plugin with a native build should list the platforms it has, so rox can say "No build for" before anyone downloads it.

`unstable` names the platforms a package runs on but doesn't work well on. Someone on one of them sees the line before installing, and can still install it. rox reads it from 2.2.0 on, and an older one ignores it.

## A package's record

`packages/<kind>/<id>.json` is fetched when someone opens the package's details:

```json
{
  "id": "someone-aurora",
  "description": "A paragraph or two about it.",
  "homepage": "https://someone.example",
  "previews": [
    { "file": "previews/aurora/day.png", "caption": "By day", "theme": "light" },
    "previews/aurora/night.png"
  ],
  "versions": [
    {
      "version": "1.0.0",
      "published": "2026-12-18",
      "file": "https://github.com/someone/aurora/releases/download/v1.0.0/someone-aurora.roxw",
      "bytes": 3444978,
      "sha256": "4b4ac091dcac460ebe8935a3c81b64b0324c1007f090a3fa17b387d7572d7823",
      "min_rox": "2.0.0",
      "notes": "What changed."
    }
  ]
}
```

`id` has to be the package's, or the record is refused. A preview is a path, or an object with `file`, an optional `caption`, and an optional `theme` of `light` or `dark`, the theme it was taken in, so rox can show the one that suits its own. `versions` runs newest first, and the first one should be the index's `latest`: its `notes` are what rox shows when it offers that update.

## The files

A download is checked against `bytes` and `sha256`, then installed the way a file from disk is. A workspace has to hold `workspace.json`. A renderer has to hold a `renderer.json` that declares `capabilities.renderer`, and a plugin a `plugin.json` that declares no renderer, each with the entry's `id`. A renderer or plugin installs switched off, and its own switch-on card asks before it runs. rox remembers which address each install came from and only offers updates from that address.

## Links into rox

`rox://install/<kind>/<id>` opens the Add-ons window on that package, looked up at whatever address rox is set to. It selects the package and installs nothing.

## Checking a site

The `rox` binary can check a folder laid out as above, before it's served:

```sh
rox --check-addons <site folder>
```

It reads `<site folder>/v1/` the way the Add-ons window does and fails on anything rox would drop: an entry or record that doesn't read, a record whose newest version isn't the index's `latest`, a `min_rox` that doesn't read, or a path-named file or picture that's missing or doesn't match its size and hash. Linked files aren't fetched. It prints a JSON report and exits 0 when everything passes and 1 when something doesn't.
