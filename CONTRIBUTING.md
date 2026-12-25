# Contributing

You made a workspace, renderer or plugin for rox and want it in Add-ons. Your file stays on your own release. This repository only holds an entry that points at it.

## Listing a package

1. Put your name and a licence in the package's manifest. `rox --check <file>` runs rox's own checks on it, so you can fix problems before anyone else sees them.
2. Attach the file to a release in your repository. On GitHub, turn on [immutable releases](https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/establish-provenance-and-integrity/prevent-release-changes) before you make the release. One made earlier has to be made again under a new tag.
3. Add `entries/<kind>/<id>.json` here:

   ```json
   {
     "$schema": "../../schema/entry.schema.json",
     "id": "someone-aurora",
     "kind": "workspace",
     "name": "Aurora",
     "summary": "One line about it",
     "source": "github:someone/aurora",
     "versions": [{ "tag": "v1.0.0", "asset": "someone-aurora.roxw" }]
   }
   ```

4. Open a pull request. A check downloads your file, runs rox on it and comments with what it found. Push fixes to the same pull request and it runs again.

## The entry

The author, licence, description, website, version and previews all come from your package, so the entry is short.

| Field | | |
|---|---|---|
| `id` | required | Your account name, a hyphen, then a name for the package: `someone-aurora`. Lowercase letters, digits and hyphens, up to 64. For a renderer or plugin, use the id in its manifest |
| `kind` | required | `workspace`, `renderer` or `plugin` |
| `name` | required | Up to 64 characters |
| `summary` | required | One line, up to 140 characters |
| `source` | required | Where the releases are: `github:<owner>/<repo>` or `codeberg:<owner>/<repo>` |
| `versions` | required | Newest first. Each has the release's `tag` and the `asset` attached to it |
| `tags` | optional | Up to 8 lowercase words |
| `homepage` | optional | An https link, if it isn't the website in your package |
| `platforms` | scripts only | Which systems a script renderer or plugin runs on: `linux-x86_64`, `macos-aarch64`, `windows-x86_64`. Native ones are read from their builds |
| `unstable` | optional | For a renderer or plugin that runs on a system but doesn't work well there yet: the platform, and a line of up to 140 characters saying what goes wrong. `{ "windows-x86_64": "The window flickers while it's moved." }`. The listing and rox show it, and it can still be installed |

A version can also have `notes`, which is plain text up to 1000 characters, and `min_rox`, the oldest rox it runs on.

| Kind | File | Manifest |
|---|---|---|
| Workspace | `.roxw` | `workspace.json` |
| Renderer | `.roxr` | `renderer.json` |
| Plugin | `.roxp` | `plugin.json` |

## What the check looks for

In the package:

- rox can open it, and it's the kind the entry says.
- It names an author and a licence.
- It's 50 MiB or smaller, with no more than 6 previews, and rox can show each of them.
- It runs in rox's sandbox. If yours can't, say why in the pull request. Only a maintainer can allow it, by setting `allow_unconfined`.
- Anything it needs is written as `<kind>/<id>`.
- A native renderer or plugin has a Linux x86-64 build, and each build is for the platform it's listed under.
- A `python3` script doesn't ship its own copy of Python in `bin/`.

In the entry:

- The id is free. Ids of removed packages aren't reused.
- Each tag and each version appears once.
- The text has no control or invisible formatting characters. Line breaks are fine in `notes`.

## Releasing an update

Make a new release, then add it at the top of `versions`. Leave the older versions as they are.

## Moving to another repository

Change `source` to the new repository and set `moved_from` to the old one. Do it in a pull request of its own, with no new version.

## Taking a package down

Delete its entry and add a line to `removed.json`:

```json
{ "package": "workspace/someone-aurora", "removed": "2026-01-31", "reason": "No longer maintained" }
```

If you delete a release but leave the entry, people will see the package and fail to install it.

## Licence

The code in this repository is MIT. Your package keeps its own licence.
