# rox catalogue

The catalogue rox's Catalog window reads: workspaces, renderers, plugins and objects, each
listed by a pull request that names a release in its author's own repository. The build
fetches that release's file, runs rox's own checks on it, and publishes it under a name
that carries its hash. The site is static and served from one origin.

Renderers and plugins are listed by the tier rox's check gives them. Sandboxed ones list
by default. One that runs with the user's permissions needs a maintainer's allow, and
rox's Catalog shows it only behind a filter.

## Adding a package

1. Attach the package's file to a release in your repository. Its `kind` decides the file:

   | `kind` | File | Manifest at its root | Made in rox by |
   |---|---|---|---|
   | `workspace` | `.roxw` | `workspace.json` | Settings > Workspace > Export |
   | `renderer` | `.roxr` | `renderer.json` | Pack on the Renderers page in Developer mode |
   | `plugin` | `.roxp` | `plugin.json` | Pack on the Plugins page in Developer mode |
   | `object` | `.roxo` | `object.json` | Export Object on a canvas item |

2. Add `entries/<id>.json`:

   ```json
   {
     "$schema": "../schema/entry.schema.json",
     "id": "aurora",
     "kind": "workspace",
     "name": "Aurora",
     "summary": "One line about it.",
     "tags": ["dark", "minimal"],
     "source": "github:someone/aurora",
     "versions": [
       { "tag": "v1.0.0", "asset": "Aurora.roxw", "notes": "First release." }
     ]
   }
   ```

3. Open a pull request. Its check posts what rox reads in the file: what it asks for, its
   consent card as text and its previews. A maintainer reviews and merges it.

The release has to exist before the pull request: the check fetches its file, and fails
with the reason when it can't. The review pins the file it read by its hash, and the
catalogue publishes that file and no other. Replace the asset after the review and it
isn't listed until a new pull request is reviewed.

An entry whose release isn't out yet waits in `pending/`, which the build never reads.
Moving it to `entries/` once the release exists lists it like any other.

The author, licence, description, version and previews come from the package itself.

## Updating a package

Add the new release at the top of `versions` and open a pull request. It's accepted only
from the same `source`.

## Building locally

Requires Python 3.11 or newer and a rox build that has `rox --check` and reads `.roxr`
files.

```sh
python3 -m catalog check   --rox <rox> --assets <folder> --review build/review.md
python3 -m catalog publish --rox <rox> --assets <folder>
python3 -m catalog site
```

`--assets` reads releases from `<folder>/<forge>/<owner>/<repo>/<tag>/<asset>` instead of
the network. `publish` writes to `published/` and `site` writes `_site/`.

```sh
ROX=<rox> python3 -m unittest tests.test_catalog
```

[CONTRIBUTING.md](CONTRIBUTING.md) has the rules, what review looks at, removal, and how
to host a catalogue of your own.
