# Correct the stable documentation

`/stable/` follows the latest published stable GitHub Release. It uses that release’s tag until a maintainer creates a matching `docs/vX.Y.Z` branch in the project repository. From then on, Pages takes the stable guides and examples from that branch. The version shown to readers stays the same. `/dev/` continues to follow `main`.

Automatic discovery uses the authenticated [GitHub CLI](https://cli.github.com/manual/gh_auth_login) and the [latest release endpoint](https://docs.github.com/en/rest/releases/releases#get-the-latest-release). PR validation and publication use the same build command.

1. Land the correction on `main` so future releases include it. Check the guidance against the released package, especially code examples and links. Keep guidance for unreleased features on `main`.
2. Run `gh release view --json tagName --jq .tagName` to identify the current tag. For the first correction, create the maintenance branch at that exact tag (for example, `git switch -c docs/v0.14.3 v0.14.3`). For subsequent corrections, start from the existing maintenance branch. Backport the applicable edits under `docs/user/` and `docs/examples/`. Commit them and keep the release tag in place.
3. From a checkout of current `main`, preview the committed backport with `just docs-build-editions v0.14.3 docs/v0.14.3`, substituting your tag and branch. Open the corrected page under `docs/.cache/site/stable/`. For a build of the original release, pass only the tag. Both forms use local Git objects. The selected snapshots must include the supported public guide layout, native export settings, and example catalogue at `docs/examples/README.md`.
4. Push the reviewed corrections to the matching branch on `origin`. Run `gh workflow run docs.yml --ref main`, wait for **Deploy documentation** to succeed, and verify the corrected page under `/stable/`. The build logs identify both source commits. Stable repository links point to the commit used for the backport. Publishing documentation requires no package release.

The next stable release automatically selects its own tag and matching maintenance branch, if one exists. A discovery or fetch error stops publication and leaves the previous site available.
