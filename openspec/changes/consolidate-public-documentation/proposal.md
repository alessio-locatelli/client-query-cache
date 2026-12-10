# Proposal

## Why

Readers can encounter the same installation requirements and API details in several places, where edits can drift independently. A correct GitHub preview can also conceal a defect in the published site, and a bare support exclusion leaves readers without a reason or a place to follow progress.

## What Changes

Adopt the authoring and review rules in the [documentation delta](specs/public-library-documentation/spec.md) and apply them to the existing public guides. The [design](design.md) identifies the affected examples and how to correct them.

## Capabilities

### New Capabilities

### Modified Capabilities

- `public-library-documentation` covers public guidance, documentation rendering, and agent discovery.

## Impact

The change affects `README.md`, `docs/user/`, `context7.json`, and the authoring workflow in `CONTRIBUTING.md`. It uses the existing documentation build and release-edition workflow.
