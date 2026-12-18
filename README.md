# rox add-ons

The listing [rox](https://github.com/zealsprince/rox)'s Add-ons window installs from: workspaces, renderers and plugins. Authors list a release from their own repository with a pull request, and the build checks the file with rox before publishing it.

## Getting a package listed

1. Attach the package's file (`.roxw`, `.roxr` or `.roxp`) to a release in your repository. On GitHub, [turn on immutable releases](https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/establish-provenance-and-integrity/prevent-release-changes) first.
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

3. Open a pull request. A check runs rox on the file and posts what it finds. Your package is listed once it's merged.

[CONTRIBUTING.md](CONTRIBUTING.md) has every field and what the check looks for.

## Building locally

Requires Python 3.11 or newer and a rox build that has `rox --check` and reads `.roxr` files.

```sh
python3 -m addons check   --rox <rox> --assets <folder> --review build/review.md
python3 -m addons publish --rox <rox> --assets <folder>
python3 -m addons site
python3 -m http.server --directory _site
ROX=<rox> python3 -m unittest tests.test_addons
```

`--assets` reads releases from `<folder>/<forge>/<owner>/<repo>/<tag>/<asset>` instead of the network.

[MAINTAINING.md](MAINTAINING.md) covers reviewing, the rox pin and hosting your own. [SCHEMA.md](SCHEMA.md) is what rox reads from a site, for building one some other way.
