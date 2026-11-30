# rox catalogue

The catalogue rox's Catalog window installs from: workspaces, renderers, plugins and objects. Authors list a release from their own repository with a pull request, and the build checks the file with rox before publishing it.

## Getting a package listed

1. Attach the package's file (`.roxw`, `.roxr`, `.roxp` or `.roxo`) to a release in your repository.
2. Add `entries/<kind>/<id>.json` naming that release:

   ```json
   {
     "$schema": "../../schema/entry.schema.json",
     "id": "someone-aurora",
     "kind": "workspace",
     "name": "Aurora",
     "summary": "One line about it.",
     "source": "github:someone/aurora",
     "versions": [{ "tag": "v1.0.0", "asset": "someone-aurora.roxw" }]
   }
   ```

3. Open a pull request. Its check runs rox on the file and posts a review.
4. A maintainer reviews and merges it.

## Building locally

Requires Python 3.11 or newer and a rox build that has `rox --check` and reads `.roxr` files.

```sh
python3 -m catalog check   --rox <rox> --assets <folder> --review build/review.md
python3 -m catalog publish --rox <rox> --assets <folder>
python3 -m catalog site
python3 -m http.server --directory _site
ROX=<rox> python3 -m unittest tests.test_catalog
```

`--assets` reads releases from `<folder>/<forge>/<owner>/<repo>/<tag>/<asset>` instead of the network.

[CONTRIBUTING.md](CONTRIBUTING.md) has the entry's fields, the rules and the maintainer's steps.
