# Contributing

The build and the site are MIT licensed. Being listed changes nothing about a package's own licence.

## The entry

An entry is `entries/<kind>/<id>.json`, checked against [`schema/entry.schema.json`](schema/entry.schema.json). The author, licence, description, website, version string and previews come from the package itself.

| Field | Required | What it is |
|---|---|---|
| `id` | yes | Lowercase letters, digits and hyphens, up to 64, unique within its kind. A new id starts with its `source`'s owner, lowercased with anything but a-z and 0-9 made a hyphen, then `-` and a name: `someone-aurora`. A renderer's or plugin's matches its manifest |
| `kind` | yes | `workspace`, `renderer` or `plugin` |
| `name` | yes | Shown in the listing, up to 64 characters |
| `summary` | yes | One line, up to 140 characters |
| `tags` | no | Up to 8 lowercase words |
| `source` | yes | `<forge>:<owner>/<repo>`, a forge from `addons.json` |
| `homepage` | no | An https link. Defaults to the package's own website |
| `platforms` | for a script | What a script renderer or plugin runs on: `linux-x86_64`, `macos-aarch64`, `windows-x86_64`. A native one takes its platforms from its builds and leaves this out, and a workspace opens everywhere |
| `versions` | yes | Newest first |
| `versions[].tag` | yes | The release tag |
| `versions[].asset` | yes | The file attached to that release |
| `versions[].notes` | no | Plain text, up to 1000 characters |
| `versions[].min_rox` | no | Oldest rox it runs on, `X.Y.Z`. Defaults to `policy.min_rox` |
| `moved_from` | no | The previous `source`, in a move |
| `allow_unconfined` | no | Maintainers only. Lists a package that runs outside rox's sandbox |

The listing shows the package's own version string, or the tag minus a leading `v` when it has none.

| `kind` | File | Manifest at its root |
|---|---|---|
| `workspace` | `.roxw` | `workspace.json` |
| `renderer` | `.roxr` | `renderer.json` |
| `plugin` | `.roxp` | `plugin.json` |

## What gets an entry refused

Limits are the `policy` defaults in `addons.json`.

- The schema rejects it, or it isn't a plain file at `entries/<kind>/<id>.json` for its own kind and id.
- An asset's extension isn't its kind's.
- `source` names a forge `addons.json` doesn't list, or an owner or repository of `.` or `..`.
- The asset can't be fetched.
- It's on GitHub and its release isn't immutable. A release made before the setting was on has to be made again under a new tag.
- `rox --check` refuses the file or reads it as another kind.
- A renderer's or plugin's manifest id isn't its `id`.
- The package names no author or no licence.
- rox would skip one of its previews, or it has more than 6.
- The file is over 50 MiB.
- `name`, `summary`, `homepage`, `moved_from` or `notes` holds a control, format or separator character. Line breaks are fine in `notes`.
- The package's `requires` holds something that isn't a `<kind>/<id>`.
- It runs outside rox's sandbox and the entry doesn't set `allow_unconfined`.
- A native build is missing for `linux-x86_64`, missing from the package, or has another platform's header.
- It's a script renderer or plugin and the entry has no `platforms`, or it's native or a workspace and the entry has them.
- It has a `python3` script and ships `bin/python3`, `bin/python` or `bin/py`, with or without `.exe`.
- Its `<kind>/<id>` is in `removed.json`, a tag is listed twice, or a version string is already listed.

## Updates

Add the new version at the top of `versions`, from the same `source`. Published versions stay as they are, in their order.

To move repositories, change `source` and set `moved_from` to the old one, in a pull request with no new version.

## Where a file is

On its author's release. The index links it there with the size and sha256 its review pinned, and rox refuses anything else. The `published` branch holds the lock, rox's reports and the previews, and no package.

A release that's deleted can't be installed. Take the entry out, or list a new version.

## Counts

The Counts workflow asks GitHub once a week for each repository's stars and its listed assets' downloads, and writes `counts.json` on the `published` branch. The download count is GitHub's own, so it includes updates, downloads made outside rox and the few this repository's checks make.

## Adding a forge

A forge is a block under `forges` in `addons.json`, and an entry's `source` starts with its key. `release_asset` and `repository` are its addresses, and `hosts` names every host a download may touch, redirects included. `api` is for GitHub's API only: with it, a release has to be immutable and the counts are read. A forge without it is linked with no counts.

The index names no forge rox has to know. rox reads an https link or a path on the add-ons site, a size, a hash and two numbers.

## Removal

Delete the entry and add `{"package": "<kind>/<id>", "removed": "<date>", "reason": "<why>"}` to `removed.json`. The id is never given out again in that kind. The lock, reports and previews stay on the `published` branch.

## pending/

Entries whose release isn't out yet. The build never reads them. The unit tests check each against the schema and that its id is free. Once the release exists, `git mv` it into `entries/<kind>/`.

## Reviewing a pull request

The review comment has:

- The pin: the files and hashes the base repository fetched itself, which are what gets published. When the pull request changes anything outside `entries/`, `pending/` and `removed.json`, its own code wrote the review below the pin.
- "Needs a careful look": leaving the sandbox, a new ask, folder, program, need or shader, something new rox sends it, a source move, `allow_unconfined` changing, or a published asset that changed since.
- "Notes": a version string that differs from its tag, or a need that isn't in the Add-ons listing.
- Each new version's file, hash, asks, consent card, builds or platforms, shaders, previews and description.

Read the consent card as a user will, and check the package does what its description says. A shader in a workspace runs on the GPU.

## Held files

On a merge, a version is published only when the file fetched then has the hash its review pinned. Otherwise it's held with every newer version of its entry. The run fails after the deploy and comments on the pull request with what was held. It's listed once a pull request touching its entry is reviewed and merged.

## The rox pin

Packages are checked with the rox build pinned in `addons.json`:

```json
"rox": {
  "version": "X.Y.Z",
  "url": "https://github.com/zealsprince/rox/releases/download/vX.Y.Z/rox-X.Y.Z-linux-x86_64.tar.gz",
  "sha256": "<the tarball's sha256>",
  "binary": "rox-X.Y.Z-linux-x86_64/rox"
}
```

The release tag starts with `v`. The file names don't.

When rox cuts a release:

1. Its release page on `github.com/zealsprince/rox` has `rox-X.Y.Z-linux-x86_64.tar.gz`
   and `SHA256SUMS.txt`. The hash is the tarball's line in `SHA256SUMS.txt`.
2. Download the tarball and check that `sha256sum` gives that hash.
3. Set `version` to `X.Y.Z`, `url` to the tarball's download link, `sha256` to the hash
   and `binary` to `rox-X.Y.Z-linux-x86_64/rox`.
4. When it's the first release that reads `.roxr` files, raise `policy.min_rox` to `X.Y.Z`
   as well. An older rox can't open a renderer in the Add-ons listing.
5. Run `python3 -m addons rox` and open a pull request with the change. Its check runs
   on the new pin.

To pin a commit of rox that has no release:

1. Run the Build rox workflow from the Actions tab with the commit's full sha. It builds the
   tarball the way rox's release does, runs the unit tests with it, and attaches it with
   `SHA256SUMS.txt` to a prerelease in this repository tagged `rox-<first 12 of the sha>`.
2. Paste the `rox` block from the run's summary into `addons.json`.
3. Run `python3 -m addons rox` and open a pull request with the change.

When rox cuts a release, pin it with the steps above.

## Hosting your own

In a fork:

- In `addons.json`, set `origin` to your https host with no path. The build writes it to `CNAME`.
- Set `repository` to the fork. The publish workflow refuses a site whose `repository` isn't the one it runs in.
- Set `title`, `forges`, `policy` and `rox` to suit. `policy.unconfined` set to `"refuse"` lists nothing that runs outside the sandbox.
- Empty `entries/` and `removed.json`, or keep what you want listed.
- Delete the `published` and `reviews` branches if the fork copied them, or keep `published` to serve the same files.
- Turn on Pages for the repository, served from Actions.
