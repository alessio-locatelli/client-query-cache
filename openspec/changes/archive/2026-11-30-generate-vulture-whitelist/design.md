# Design

## D1. Reuse the pinned Vulture hook environment

The generator and comparison share the Vulture version and isolated Python environment used by the ordinary scan. The local commands invoke Prek directly so whitelist maintenance also works while the project or its lockfile is being updated.

The manual hooks inspect unstaged source changes. Prek's default staged-file mode would temporarily hide those changes. [Prek hook behavior](https://github.com/j178/prek/blob/v0.5.7/docs/running-hooks.md)

## D2. Generate from the configured analysis paths

Read the analysis paths from TOML and omit the whitelist before invoking Vulture. Vulture resolves explicit inputs before applying exclusions, so `--exclude` would fail when the whitelist is missing. Passing the paths also preserves any configured exclusions. [Vulture configuration](https://github.com/jendrikseipp/vulture/blob/v2.16/vulture/config.py) · [Vulture path enumeration](https://github.com/jendrikseipp/vulture/blob/v2.16/vulture/utils.py)

Check stderr as well as the exit status because Vulture can emit candidates after an input error. Replace the file atomically after successful analysis so a failed scan leaves the existing whitelist intact. [Vulture reporting](https://github.com/jendrikseipp/vulture/blob/v2.16/vulture/core.py)

## D3. Check whitelist changes against the merge result

A full-lint comparison would require regenerating the whitelist when unrelated edits move source line numbers. Checking only pull requests that change the whitelist preserves Vulture's source-location comments without imposing that churn on other changes.

Compare the pull request base with the synthetic merge result because source changes from either branch can affect the output. A rebase can therefore require regeneration on a pull request that already changes the whitelist. [GitHub pull request event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request)
