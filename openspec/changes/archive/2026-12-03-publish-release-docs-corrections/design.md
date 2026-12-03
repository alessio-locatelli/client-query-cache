## Context

The same recipe assembles both editions for review and for deployment from trusted main.

## Decisions

Use a release-specific Git branch. It gives maintainers ordinary commits and diffs for backports. An overlay directory on main would require reconciling duplicate files. Building stable from main would require proving that every page and example still applies to the shipped code.

Resolve the advertised branch tip once and fetch that commit alongside the tag. Validate ancestry and compare the two trees outside the guide and example directories before extraction. Repository links can then use the selected commit for both corrected text and released code. Reviewers establish that the wording applies to the release.

## Risks and trade-offs

Automatic discovery adds one remote ref lookup per combined build. Explicit local revisions avoid this lookup. Manual dispatch after a branch update reuses the trusted deployment controller. No additional deployment credential or workflow trigger is needed.
