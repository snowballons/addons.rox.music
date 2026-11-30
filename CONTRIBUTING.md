# Contributing

The build and the site in this repository are MIT licensed. Being listed changes nothing
about a package's own licence, which is whatever its card says.

## What an entry is

An entry is `entries/<id>.json`, checked against `schema/entry.schema.json`. It says where
the package comes from and how to list it. Everything about the package itself is read
from the file.

| From the entry | From the package |
|---|---|
| `id`, `kind`, `name`, `summary`, `tags` | author, licence, description, website, previews |
| `source`, each version's `tag` and `asset` | the version string, when the package has one |
| `notes` per version, `min_rox`, `homepage` | what it asks for, its sandbox tier, what it needs, its builds |

Where both could say something, the entry decides how it lists and the package decides
what it is:

- `kind` decides the file, as the table below gives it, and has to be what rox reads in
  the file.
- For a renderer or a plugin, `id` has to be the id in its manifest.
- The listing shows the entry's `name`. The review shows the package's own name beside it.
- A version is the package's own version string, and rox and the listing show that one.
  The release tag only says where to fetch it. A package without a version is listed under
  its tag, with a leading `v` dropped. When the two differ, the review says so.
- `homepage` wins over the package's website. Without either, the listing links nothing.
- `min_rox` defaults to the policy's.

| `kind` | File | Manifest at its root | Holds |
|---|---|---|---|
| `workspace` | `.roxw` | `workspace.json` | A whole look: layouts, palette, images, shaders and signals |
| `renderer` | `.roxr` | `renderer.json`, declaring `capabilities.renderer` | A program that draws |
| `plugin` | `.roxp` | `plugin.json`, declaring no renderer | A program that's a source or a provider |
| `object` | `.roxo` | `object.json` | One canvas item and what it uses |

These are rox's own names (`rox_package::kind` and the catalog client's `Kind::ext`), and
`catalog/kinds.py` holds the one copy the build reads. An asset under another kind's
extension is refused before anything is fetched, since rox's Catalog drops an entry whose
file isn't its kind's. A package under the other kind's names, like a `.roxr` holding a
`plugin.json`, is refused by rox's check with rox's own line.

`source` is `<forge>:<owner>/<repo>`. The forges this catalogue fetches from are under
`forges` in `catalog.json`, each with the hosts a download from it may end on. Adding one
is an entry there.

An entry goes in once its release is out. The check fetches every version that isn't
published yet, and one it can't fetch fails the pull request with the fetch's reason and
publishes nothing.

An entry written ahead of its release goes in `pending/<id>.json` instead. The build
never reads that folder, so it fetches nothing for it and can't fail on it. The unit tests
hold each one to the schema and the kind table, and check its id isn't taken in
`entries/` or `removed.json`. Once the release is out, `git mv` it into `entries/` in a
pull request of its own, which the check then fetches and reviews like any other.

## The rules

These are the defaults in `catalog.json` under `policy`.

- A package names an author and a licence in its own card.
- rox has to read the file without refusing it, through `rox --check`, the same checks
  installing it runs.
- Every preview it declares has to pass rox's checks: rox would quietly skip one that
  doesn't, so the build refuses it instead. At most 6.
- A workspace, renderer or plugin file is at most 50 MiB, an object 20 MiB, and the site as
  a whole stays under 900 MiB.
- Text in an entry can't hold control, format or separator characters, which include every
  bidirectional override and zero-width character.
- A renderer or a plugin is listed by the tier rox's check reports for it. Sandboxed by
  default, the rest behind a filter, and still needing a maintainer's allow: one the report
  places inside rox's sandbox lists like any other package, and rox's Catalog shows it
  by default. One it places outside, running with the user's permissions, is listed only
  when a maintainer sets `"allow_unconfined": true` in its entry. The index marks it with
  `"sandbox": "unconfined"`, rox's Catalog shows it only behind a filter on its tab, and
  the site lists it in a section of its own. Setting `policy.unconfined` to `"refuse"`
  stops listing those at all. Which packages rox can sandbox is rox's call, so a tier rox
  adds reaches the catalogue with the rox the build pins.
- What a package's `requires` names has to be plain ids, since rox drops a listing that
  names anything else. A need the catalogue doesn't list is a note in the review: rox tells
  the user it isn't listed and can't offer it.
- A renderer or a plugin with a native entry is checked on the build's platform, `linux-x86_64`, since
  rox loads only the build for the platform it runs on. So it needs a `linux-x86_64` build.
  For every other platform it declares, the build checks that the file is in the package,
  and that its header, when it's a program format the build knows, is for that platform.
  The index lists the platforms under `platforms`.
- A renderer or a plugin that ships, in its `bin/`, a program named like one rox runs to
  find its interpreter (`python3`, `python` or `py` for a `python3` entry in its manifest)
  is refused. Some rox builds run that program while they check the package.

## What the index says about a package

The build writes these beside each entry in `v1/index.json`, from the entry and rox's
report on the newest version. rox reads each on its own: one that doesn't read is left
out, and `rox --check-catalog` names it.

| Field | For | What it holds |
|---|---|---|
| `source` | every package | The entry's `<forge>:<owner>/<repo>`, which rox shows as text |
| `source_url` | every package | That repository's page, from the forge's `repository` in `catalog.json`. rox opens it only as an https link to a plain host, labelled with the host |
| `sandbox` | renderers and plugins | `sandboxed` or `unconfined`, as rox's report gives the tier. rox lists an entry without it with the unconfined ones |
| `asks` | sandboxed ones that ask | `network: true`, `hosts` when the report names them, and `read` with the folders it reads |
| `programs` | ones that declare programs | The names rox looks up on the user's search path to say found or missing |
| `platforms` | native packages | The platform keys it has a build for. rox shows a package with no build for its own as unavailable there |

What the index says is the catalogue's word. rox's consent card, built from the package
once it's installed, is what the user approves.

## What review looks at

The pull request's check posts a review. Above it, the review workflow pins the files:
the base repository fetches each new version itself and lists the hashes it'll publish.

At the top of the review, under "Needs a careful look", is anything that widens what a
package can reach: a new ask past the sandbox, a new folder, something new rox sends it,
a new program, a new shader, a package leaving the sandbox, a change of source,
`allow_unconfined` changing, or a published release whose file changed since. Under
"Notes" is what's worth a word with the author, like a version that differs from its tag
or a need the catalogue doesn't list. Under that, each new version: its file, size and
hash, what it asks for, the consent card in rox's words, its builds, its shaders, its
previews and the package's own description.

A reviewer reads the card the way a user will, and checks that the package does what its
description says. A shader in a workspace or object is code that runs on the GPU when the
look is applied with its shaders.

When a pull request changes anything outside `entries/`, `pending/` and `removed.json`, the review
below the pin was written by the pull request's own code, and the pin says so.

## Updates

An update adds a version at the top of `versions` and leaves the published ones as they
are, in their order. It comes from the entry's `source` and nowhere else. The review holds
it against the version people have now and lists what moved.

A published version never changes. Its file is published under a name that carries its
hash, and the build refuses to start if a published file no longer matches.

Moving a package to another repository is a pull request of its own, with no new version
in it: change `source` and set `moved_from` to the old one. The review flags it.

## Removal

Delete the entry and add its id to `removed.json` with a date and a reason. The package
leaves the index and its id is never given to another package. Its published files stay in
the published branch's history.

## How it's built

- `check` runs on every pull request. It fetches each version that isn't published yet,
  runs `rox --check` and the policy on it, and writes the review and a list of what it
  fetched. It has no write access and no secrets, a fork's pull request included, and
  nothing it writes is trusted.
- `review.yml` runs the default branch's code when a check finishes, and runs nothing from
  the pull request. It reads the pull request's entries out of git as data, fetches every
  new version itself and hashes it. When those hashes are the check's, it records them as
  `pins/<pr>.json` on the `reviews` branch, with the commit the check ran on, and posts the
  pin above the review. When they aren't, it removes any earlier pin and says so. Each push
  to the pull request makes a new check, a new review and a new pin in place of the old.
- `publish` runs on a merge. It looks up the pull requests merged in that commit and takes
  the pins of those whose merged head is the head they pinned. A job without write access
  fetches each new version, and publishes it only when its hash is the pinned one. A
  version whose asset changed since its review, or that nothing pinned, is held back with
  every newer version of its entry. A second job, which runs no package and no rox, takes
  only pinned additions onto the `published` branch, builds the site from that branch and
  the entries, and deploys it. When anything was held, the run fails after the deploy and
  comments on the merged pull request with what was held and why. A held version is
  listed once a pull request that touches its entry, such as a change to its notes, is
  reviewed and merged.

The `published` branch holds every published file, rox's report on it and its previews,
with `lock.json` recording each version's source, tag, asset, size and hash. The site is
built from that branch and `entries/` alone, so a rebuild gives the same bytes.

## The rox the build runs

Every package is checked with one rox release, pinned under `rox` in `catalog.json`:

```json
"rox": {
  "version": "X.Y.Z",
  "url": "https://github.com/zealsprince/rox/releases/download/vX.Y.Z/rox-vX.Y.Z-linux-x86_64.tar.gz",
  "sha256": "<the tarball's sha256>",
  "binary": "rox-vX.Y.Z-linux-x86_64/rox"
}
```

`python3 -m catalog rox` downloads the tarball, refuses it unless it hashes to `sha256`,
takes `binary` out of it and checks a small `.roxr` of the build's own with it. Every
workflow gets rox that way before it checks anything. With a field empty it stops with
"catalog.json pins no rox release". With a rox that has no `--check` or can't read
`.roxr` files it stops with "the pinned rox (X.Y.Z) predates .roxr" and what that rox
said. `check` and `publish` run the same probe on whatever `--rox` they're given.

When rox cuts a release:

1. Its release page on `github.com/zealsprince/rox` has `rox-vX.Y.Z-linux-x86_64.tar.gz`
   and `SHA256SUMS.txt`. The hash is the tarball's line in `SHA256SUMS.txt`.
2. Download the tarball and check that `sha256sum` gives that hash.
3. Set `version` to `X.Y.Z`, `url` to the tarball's download link, `sha256` to the hash
   and `binary` to `rox-vX.Y.Z-linux-x86_64/rox`.
4. When it's the first release that reads `.roxr` files, raise `policy.min_rox` to `X.Y.Z`
   as well. An older rox can't open a renderer this catalogue lists.
5. Run `python3 -m catalog rox` and open a pull request with the change. Its check runs
   on the new pin.

## Hosting a catalogue of your own

rox can be pointed at another catalogue in Settings, Application, Catalog. To host one from
a fork:

1. In `catalog.json`, set `origin` to your host, `repository` to your fork, `title`, and
   `forges` to the forges you'll fetch from. Review `policy`. The publish workflow refuses
   to build a site whose `repository` isn't the one it runs in.
2. Empty `entries/` and `removed.json`, or keep what you want to list.
3. Delete the `published` and `reviews` branches if your fork copied them, or keep
   `published` to serve the same files.
4. Turn on Pages for the repository, served from Actions, and point your host's DNS at it.
   The build writes `CNAME` from `origin`.
5. Pin a rox release under `rox`, as [The rox the build runs](#the-rox-the-build-runs)
   says.

A catalogue's address is a plain https host with no path, so it has to be served at the
root of its host.
