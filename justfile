# Settings defaults: https://github.com/casey/just/blob/1.59.0/README.md#table-of-settings
# The default is false. We override it because shell recipes consume original positional arguments.
set positional-arguments
# The default is running the first recipe. We override it because plain just must list commands without running setup.
set default-list

# set -euo pipefail in setup-rust, docs-build-editions, typecheck-examples,
# verify-release, benchmark-shared-cache, benchmark-stream-cost, pytest, test-pymongo-min,
# test-pymongo-releases, test-mongodb-min,
# enable-podman-socket, podman, test-memory, test-integration, test-e2e, latency-chart and
# tests_and_coverage:
# The default is inherited from an exported SHELLOPTS, otherwise off (verified against the
# SHELLOPTS entry in the Bash 5.3 manual). We override it because failed commands, unset
# variables and failed pipeline stages must stop the recipe.
# --silent in setup/format: The default is the notice log level
# (https://docs.npmjs.com/cli/v12/using-npm/config#loglevel). We override it because these
# commands should emphasize diagnostics.
dev_image := "localhost/client-query-cache-dev:0.1.0"
dev_container := "client-query-cache-dev"
# The default is inherited from the caller, otherwise unset (https://github.com/astral-sh/uv/blob/0.13.6/crates/uv-static/src/env_vars.rs#L388-L391). We override it because project recipes must reject a stale lockfile.
export UV_LOCKED := "1"
# Project-local Cargo tools take precedence over unrelated global installations.
export PATH := justfile_directory() / ".cache/rust-tools/bin" + ":" + env("PATH")
# Cargo check/test and cargo-shear/cargo-deny metadata:
# https://doc.rust-lang.org/1.100.0/cargo/commands/cargo-test.html#manifest-options
# --locked in rust-lint, rust-tests, and rust-models: The default permits updating
# Cargo.lock. We override it because validation must reject stale locked metadata.
# RUSTFLAGS in rust-lint/rust-models: The default inherits the caller's flags,
# otherwise none. We override it because those commands select Loom's model atomics.

# renovate: datasource=crate depName=cargo-shear
shear_version := "1.14.1"
# renovate: datasource=crate depName=cargo-deny
deny_version := "0.22.2"
# renovate: datasource=crate depName=cargo-llvm-cov
llvm_cov_version := "0.9.2"

setup:
    just setup-rust
    uv sync
    npm ci --silent
    prek install
    git submodule update --init

lint:
    uv run -- prek run --all-files
    # --install-types: The default is false
    # (https://github.com/python/mypy/blob/v2.4.1/docs/source/command_line.rst). We override it because quality checks also
    # install available missing stubs.
    uv run -- mypy --install-types
    just typecheck-examples
    just --fmt --check
    # OpenSpec validation is non-strict by default. Require strict validation so
    # specification warnings fail lint.
    npm exec -- openspec validate --all --strict

check-vulture-whitelist:
    prek run check-vulture-whitelist --stage manual --all-files

regenerate-vulture-whitelist:
    prek run regenerate-vulture-whitelist --stage manual --all-files

typecheck-examples:
    #!/usr/bin/env bash
    set -euo pipefail

    # env -u UV_LOCKED: The default is the exported value 1. We override it because PEP
    # 723 environments resolve dependencies without the project lockfile.
    # uv --quiet: The default is normal progress output. We override it because this
    # loop should emphasize diagnostics.
    # --only-group test-tools: The default also installs the project. The example
    # environments supply the checkout wheel, so the type checker only needs its tools.
    for example in docs/examples/*.py; do
        script_python="$(env -u UV_LOCKED uv sync --quiet --script "${example}" --output-format json | uv run --only-group test-tools -- python -c 'import json, sys; print(json.load(sys.stdin)["sync"]["environment"]["python"]["path"])')"
        # --python-executable: The default is mypy's interpreter. We override it because each example has its own installed dependencies.
        env -u PYTHONPATH uv run --only-group test-tools -- mypy --python-executable "${script_python}" "${example}"
    done

ci-lint:
    # Option defaults: https://github.com/zizmorcore/zizmor/blob/v1.31.1/docs/usage.md
    # ZIZMOR_OFFLINE: The default is inherited from the caller, otherwise online mode when
    # a GitHub token is set. We override it because local inspection must not query GitHub
    # APIs.
    # --fix: The default is no fixes. We override it because this recipe applies
    # available workflow corrections.
    # --persona: The default is regular. We override it because review includes pedantic
    # and lower-confidence findings.
    # -q: The default is normal logging. We override it because diagnostics should
    # remain visible without progress chatter.
    ZIZMOR_OFFLINE=true zizmor --fix=all -q --persona=auditor .github

format:
    cargo fmt --manifest-path src/shared-index/Cargo.toml
    npm run format --silent
    just --fmt

setup-rust:
    #!/usr/bin/env bash
    set -euo pipefail
    uv python install
    # rustup toolchain install --no-self-update: The default may also update rustup
    # (verified against rustup 1.29). We override it because setup installs only the
    # selected toolchain.
    rustup toolchain install --no-self-update
    rustup component add rustfmt clippy llvm-tools-preview
    rust_toolchain="$("$(uv python find)" -c 'import tomllib; print(tomllib.load(open("rust-toolchain.toml", "rb"))["toolchain"]["channel"])')"
    # Cargo install: https://doc.rust-lang.org/1.100.0/cargo/commands/cargo-install.html
    # +toolchain: The default is the implicit toolchain-file selection, which Cargo reports
    # with a warning. We override it because the tools deliberately build with that release.
    # --locked: The default resolves dependencies anew. We override it because
    # tool builds must use each release's committed dependency lockfile.
    cargo +"${rust_toolchain}" install --locked --root .cache/rust-tools cargo-shear --version '={{ shear_version }}'
    cargo +"${rust_toolchain}" install --locked --root .cache/rust-tools cargo-deny --version '={{ deny_version }}'
    cargo +"${rust_toolchain}" install --locked --root .cache/rust-tools cargo-llvm-cov --version '={{ llvm_cov_version }}'

rust-fmt-check:
    # rustfmt: https://github.com/rust-lang/rustfmt#checking-style-on-a-ci-server
    # --check: The default edits files. We override it because validation must reject drift.
    cargo fmt --manifest-path src/shared-index/Cargo.toml --check

rust-lint: rust-fmt-check
    #!/usr/bin/env bash
    set -euo pipefail
    export PYO3_PYTHON="$(uv python find)"
    # Clippy: https://doc.rust-lang.org/1.100.0/clippy/usage.html
    # --all-targets/--all-features: The defaults select default targets/features. We
    # override them because checks must include tests and the shipped Python bindings.
    # -D warnings: The default reports warnings. We override it because warnings,
    # including unused production code, must fail the gate.
    cargo clippy --locked --manifest-path src/shared-index/Cargo.toml --all-targets --all-features -- -D warnings
    # --cfg loom selects model synchronization instead of production atomics.
    RUSTFLAGS='--cfg loom' cargo clippy --locked --manifest-path src/shared-index/Cargo.toml --all-targets -- -D warnings
    # cargo-shear: https://github.com/Boshen/cargo-shear/blob/v1.14.0/README.md#usage
    # --deny-warnings: The default allows warnings. We override it because unused
    # optional dependencies and unlinked source files must fail validation too.
    cargo shear --locked --deny-warnings src/shared-index
    # cargo-deny: https://github.com/EmbarkStudios/cargo-deny/blob/0.20.2/docs/src/cli/check.md
    # --all-features: The default selects default features. We override it because
    # dependency policy must include optional Python bindings.
    # --deny warnings: The default permits warnings. We override it because every
    # dependency-policy diagnostic must fail validation.
    cargo deny --locked --manifest-path src/shared-index/Cargo.toml --all-features check --deny warnings

rust-models:
    # Cargo test: https://doc.rust-lang.org/1.100.0/cargo/commands/cargo-test.html
    # --release: The default is unoptimized. We override it because exhaustive
    # bounded Loom exploration must finish within the validation budget.
    RUSTFLAGS='--cfg loom' cargo test --locked --release --manifest-path src/shared-index/Cargo.toml --quiet

rust-coverage:
    bash development/scripts/native-coverage.sh

rust-tests:
    cargo test --locked --manifest-path src/shared-index/Cargo.toml --quiet
    just rust-models

build:
    # Maturin options: https://github.com/PyO3/maturin/blob/v1.16.0/guide/src/distribution.md
    # maturin pep517 write-sdist: The default maturin build writes only wheels. We write the
    # sdist to verify a source build too. The plain `maturin sdist` command probes
    # ./Cargo.toml and reports a missing manifest before reading pyproject.toml.
    # --release: The default is the dev profile. We override it because release artifacts
    # must be optimized.
    # --pgo: The default is a build without profile guidance. We override it because release
    # wheels are trained with the pgo-command in pyproject.toml; the editable and sdist builds
    # stay unprofiled.
    # --zig: The default is the host linker. We override it because release wheels need
    # portable glibc symbols.
    # --compatibility: The default is the lowest detected tag, possibly linux. We
    # override it because PyPI requires a portable wheel for our glibc 2.28 target.
    # --locked: The default permits lock updates. We override it because release builds must
    # use the committed Cargo.lock.
    # CARGO_ZIGBUILD_PYTHON_PATH: The default is python3, used to invoke ziglang
    # (https://github.com/rust-cross/cargo-zigbuild/blob/v0.24.0/src/zig/locate.rs#L163).
    # We override it because the release linker needs the argument fix in development/scripts/zig-linker.sh.
    # UV_LINK_MODE: The default is clone on Linux (https://github.com/astral-sh/uv/blob/0.13.6/crates/uv-static/src/env_vars.rs#L175-L178), with a warning when
    # the training environment in /tmp sits on another filesystem than uv's cache. We override
    # it because copying avoids that warning.
    # UV_NO_DEFAULT_GROUPS: The default is false (https://github.com/astral-sh/uv/blob/0.13.6/crates/uv-static/src/env_vars.rs#L283-L286), so uv adds the dev
    # group to every group selection, including the one Maturin exports for the training
    # environment. We override it because that environment must hold only the wheel's
    # dependencies. --group build supplies Maturin itself.
    uv run --group build -- maturin pep517 write-sdist --sdist-directory dist
    UV_NO_DEFAULT_GROUPS=1 UV_LINK_MODE=copy CARGO_ZIGBUILD_PYTHON_PATH="{{ justfile_directory() }}/development/scripts/zig-linker.sh" uv run --group build -- maturin build --release --pgo --zig --compatibility manylinux_2_28 --locked --out dist

docs-serve:
    # --only-group docs in docs-serve/docs-build/docs-build-editions: The default is the
    # project and default groups (dev) (https://github.com/astral-sh/uv/blob/0.13.6/crates/uv-cli/src/lib.rs#L6808-L6814). We override it because these
    # commands need only documentation tools.
    uv run --only-group docs -- zensical serve -f docs/zensical.toml

docs-build:
    # Option defaults: https://github.com/zensical/zensical/blob/v0.0.74/python/zensical/main.py#L55-L68
    # --clean: The default is false. We override it because publication checks must
    # rebuild without the prior cache.
    # --strict: The default is false. We override it because publication must fail on
    # warnings, including broken links.
    uv run --only-group docs -- zensical build -f docs/zensical.toml --clean --strict

docs-build-editions stable_tag="" corrections_ref="":
    #!/usr/bin/env bash
    set -euo pipefail

    stable_tag="$1"
    corrections_ref="$2"
    if [[ -z "${stable_tag}" ]]; then
        # GitHub CLI: https://cli.github.com/manual/gh_api
        # --jq: The default is the complete response. We override it because the
        # assembler needs only the selected release tag.
        stable_tag="$(gh api 'repos/{owner}/{repo}/releases/latest' --jq .tag_name)"
        # ls-remote returns success with empty output for an absent ref. A transport
        # failure aborts the recipe. Pin the advertised commit across the fetch.
        advertised="$(git ls-remote origin "refs/heads/docs/${stable_tag}")"
        corrections_ref="${advertised%%$'\t'*}"
        refs=("refs/tags/${stable_tag}:refs/tags/${stable_tag}")
        # Git: https://git-scm.com/docs/git-fetch/2.56.1
        # --no-tags: The default is inherited remote.origin.tagOpt, otherwise
        # auto-following reachable tags. We override it because assembly needs only
        # the selected release tag.
        fetch_options=(--no-tags)
        if [[ -n "${corrections_ref}" ]]; then
            refs+=("${corrections_ref}")
            shallow="$(git rev-parse --is-shallow-repository)"
            if [[ "${shallow}" == true ]]; then
                # Git keeps shallow boundaries by default. Remove them so the
                # assembler can verify the correction descends from the release tag.
                fetch_options+=(--unshallow)
            fi
        fi
        git fetch "${fetch_options[@]}" origin "${refs[@]}"
    fi
    uv run --only-group docs -- python -m development.scripts.build_versioned_docs "${stable_tag}" --corrections-ref "${corrections_ref}"

verify-release tag='': build
    #!/usr/bin/env bash
    set -euo pipefail

    mapfile -t release_metadata <<< "$(uv run -- python -c 'import tomllib; metadata = tomllib.load(open("pyproject.toml", "rb"))["project"]; print(metadata["name"].replace("-", "_").replace(".", "_")); print(metadata["version"])')"
    package_slug="${release_metadata[0]}"
    declared_version="${release_metadata[1]}"

    if [[ -n "{{ tag }}" ]]; then
        expected_version="{{ tag }}"
        expected_version="${expected_version#v}"
        if [[ "${expected_version}" != "${declared_version}" ]]; then
            printf 'Tag %s does not match the declared package version %s.\n' "{{ tag }}" "${declared_version}" >&2
            exit 1
        fi
    fi

    sdist="dist/${package_slug}-${declared_version}.tar.gz"
    wheels=(dist/"${package_slug}"-"${declared_version}"-*.whl)
    if [[ ! -f "${sdist}" ]]; then
        printf 'Expected sdist %s was not produced by the build.\n' "${sdist}" >&2
        exit 1
    fi
    if [[ ! -f "${wheels[0]}" ]]; then
        printf 'Expected wheel for %s %s was not produced by the build.\n' "${package_slug}" "${declared_version}" >&2
        exit 1
    fi

    for artifact in "${sdist}" "${wheels[@]}"; do
        # uv --isolated --no-project: The default is the discovered project environment.
        # We override it because verification must import the installed artifact in a
        # fresh environment.
        # Python -I: https://docs.python.org/3.15/using/cmdline.html#cmdoption-I
        # The default is normal user-site/environment/script-path loading. We override
        # it because local packages must not satisfy artifact imports.
        # The default is the exported UV_LOCKED=1. We override it because --no-project
        # ignores it and emits a warning. Clear UV_NO_SYNC too so CI’s narrowed
        # project environment cannot prevent installation of the isolated artifact.
        unset UV_LOCKED UV_NO_SYNC && uv run --isolated --no-project --python "${UV_PYTHON:-$(cat .python-version)}" --with "${artifact}" -- \
            python -I "{{ justfile_directory() }}/development/scripts/verify_release_artifacts.py"
    done

    printf 'Verified %s %s (%s, %s), no package published and no publishing credentials used.\n' "${package_slug}" "${declared_version}" "${sdist}" "${wheels[0]}"

# Measure the installed wheel against a disposable MongoDB replica set.
[arg("async_loop", long="async-loop", pattern="^(asyncio|uvloop)$")]
benchmark-shared-cache async_loop="asyncio" *args:
    #!/usr/bin/env bash
    set -euo pipefail
    async_loop="$1"
    shift

    source "{{ justfile_directory() }}/development/scripts/testcontainers-bridge.sh"
    wheel="{{ justfile_directory() }}/dist/client_query_cache-$(uv version --short)-cp314-abi3-manylinux_2_28_$(uname -m).whl"
    if [[ ! -f "${wheel}" ]]; then
        printf 'Benchmark wheel is missing: %s. Run just build first.\n' "${wheel}" >&2
        exit 1
    fi
    extra_packages=()
    if [[ "${async_loop}" == uvloop ]]; then
        extra_packages=(--with uvloop)
    fi
    # uv run --isolated: https://github.com/astral-sh/uv/blob/0.13.6/crates/uv-cli/src/lib.rs#L3354-L3365
    # --isolated --no-project: Measure the installed wheel without the editable project.
    # Clear inherited sync/lock policy as in verify-release so installation is not skipped
    # and --no-project does not warn about UV_LOCKED. The selected development Python
    # can be overridden with UV_PYTHON for matched comparisons.
    unset UV_LOCKED UV_NO_SYNC
    exec uv run --isolated --no-project --python "${UV_PYTHON:-$(cat .python-version)}" \
        --with "${wheel}" --with psutil --with testcontainers --with requests --with pyyaml \
        "${extra_packages[@]}" -- python -m development.benchmarks.public_shared_cache \
        --async-loop "${async_loop}" "$@"

# Measure stream costs against a disposable MongoDB replica set.
benchmark-stream-cost *args:
    #!/usr/bin/env bash
    set -euo pipefail
    [[ "${1:-}" == "--" ]] && shift

    source "{{ justfile_directory() }}/development/scripts/testcontainers-bridge.sh"
    exec uv run -- python -m development.benchmarks.stream_cost.run "$@"

pytest *args:
    #!/usr/bin/env bash
    set -euo pipefail
    [[ "${1:-}" == "--" ]] && shift

    source "{{ justfile_directory() }}/development/scripts/testcontainers-bridge.sh"
    env_file_args=()
    if [[ -f "{{ justfile_directory() }}/.env" ]]; then
        env_file_args=(--env-file "{{ justfile_directory() }}/.env")
    fi
    exec uv run "${env_file_args[@]}" --group docs -- pytest "$@"

test-pymongo-min:
    #!/usr/bin/env bash
    set -euo pipefail

    source "{{ justfile_directory() }}/development/scripts/testcontainers-bridge.sh"
    # tox: https://tox.wiki/en/4.67.5/reference/cli.html
    # -r: The default reuses environments. We override it because each minimum-driver
    # run must resolve the current published dependency floor in a fresh environment.
    # -e: The default is tox's configured environment list. We override it because this
    # command runs only the minimum-driver lane.
    exec uv run -- tox run -r -e pymongo-min

test-pymongo-releases:
    #!/usr/bin/env bash
    set -euo pipefail

    source "{{ justfile_directory() }}/development/scripts/testcontainers-bridge.sh"
    listing="$(curl --fail --silent --show-error --retry 3 --max-time 60 https://pypi.org/pypi/pymongo/json)" || {
        printf 'Could not query https://pypi.org/pypi/pymongo/json for the PyMongo release list.\n' >&2
        exit 1
    }
    selected="$(uv run -- python -m development.scripts.pymongo_releases <<<"${listing}")"
    if [[ -z "${selected}" ]]; then
        printf 'No PyMongo release besides the declared minimum and the locked release is in range.\n'
        exit 0
    fi
    mapfile -t releases <<<"${selected}"
    for version in "${releases[@]}"; do
        printf 'Testing PyMongo %s\n' "${version}"
        if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
            printf '::group::pytest with PyMongo %s\n' "${version}"
        fi
        status=0
        uv run --with "pymongo==${version}" -- pytest @tests/pymongo-compat.args --log-file=".cache/pytest/pytest-pymongo-releases-${version}.log" --log-file-level=WARNING || status=$?
        if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
            printf '::endgroup::\n'
        fi
        if (( status != 0 )); then
            exit "${status}"
        fi
    done

test-mongodb-min:
    #!/usr/bin/env bash
    set -euo pipefail

    # pytest: https://github.com/pytest-dev/pytest/blob/9.2.0/doc/en/reference/reference.rst
    # -m: The default is the configured marker expression, not memory. We override it because this lane runs
    # only tests that use MongoDB.
    # --ignore: The default is the configured exclusion of docs/specifications. We override it because
    # benchmark harnesses run only against the default server.
    # --minimum-mongodb: The default is the docker-compose.yaml server. We override it
    # because this lane tests the minimum supported server.
    # --log-file: The default is .cache/pytest/pytest.log. We override it because minimum-server
    # diagnostics must be distinct from default-server diagnostics.
    # --log-file-level: The default is the configured DEBUG level. We override it because
    # uploaded failure logs need bounded, actionable diagnostics.
    exec just pytest -- -m '(integration or e2e) and not memory' --ignore=tests/benchmark --minimum-mongodb --log-file=.cache/pytest/pytest-mongodb-min.log --log-file-level=WARNING

build-dev-image:
    # Select the contributor definition explicitly so the checkout root stays the build context.
    podman build --file development/Containerfile --tag {{ dev_image }} .

create-toolbox:
    @if podman container exists {{ dev_container }}; then printf '%s already exists.\n' {{ dev_container }}; else toolbox create --image {{ dev_image }} {{ dev_container }}; fi

create-distrobox:
    @if podman container exists {{ dev_container }}; then printf '%s already exists.\n' {{ dev_container }}; else distrobox create --image {{ dev_image }} --name {{ dev_container }}; fi

enable-podman-socket:
    #!/usr/bin/env bash
    set -euo pipefail

    uid="$(id -u)"
    if command -v distrobox-host-exec >/dev/null 2>&1 && [[ ! -e /run/.toolboxenv ]]; then
        host_bridge=(distrobox-host-exec)
        socket_path="/run/host/run/user/${uid}/podman/podman.sock"
        container_name="Distrobox"
    elif [[ -e /run/.toolboxenv ]]; then
        if ! command -v flatpak-spawn >/dev/null 2>&1; then
            printf 'Toolbx requires flatpak-spawn to reach the host user service.\n' >&2
            exit 1
        fi
        # flatpak-spawn:
        # https://docs.flatpak.org/en/latest/flatpak-command-reference.html#flatpak-spawn
        # --host here and in podman: The default is spawning through the sandbox portal.
        # We override it because Toolbx must reach the host user service and container
        # engine.
        host_bridge=(flatpak-spawn --host)
        socket_path="/run/user/${uid}/podman/podman.sock"
        container_name="Toolbx"
    else
        printf 'Run this recipe inside a Toolbx or Distrobox container.\n' >&2
        exit 1
    fi

    # systemctl: https://www.freedesktop.org/software/systemd/man/latest/systemctl.html
    # --user in enable/is-active: The default is the system manager. We override it
    # because this socket belongs to the host user's rootless service.
    # --now: The default is enabling without starting. We override it because readiness
    # checks need a live socket.
    if ! "${host_bridge[@]}" systemctl --user enable --now podman.socket; then
        printf 'Failed to enable the host podman.socket through %s. Check the host user systemd session.\n' "${container_name}" >&2
        exit 1
    fi
    # --quiet: The default is printing unit state. We override it because the exit
    # status controls the failure message.
    if ! "${host_bridge[@]}" systemctl --user is-active --quiet podman.socket; then
        printf 'The host podman.socket is not active after enablement through %s.\n' "${container_name}" >&2
        exit 1
    fi
    if ! python -c 'import socket, sys; client = socket.socket(socket.AF_UNIX); client.settimeout(3); connection_status = client.connect_ex(sys.argv[1]); client.close(); sys.exit(connection_status)' "${socket_path}"; then
        printf 'The active host podman.socket is unreachable at %s inside %s.\n' "${socket_path}" "${container_name}" >&2
        exit 1
    fi

podman *args:
    #!/usr/bin/env bash
    set -euo pipefail
    [[ "${1:-}" == "--" ]] && shift

    if command -v distrobox-host-exec >/dev/null 2>&1 && [[ ! -e /run/.toolboxenv ]]; then
        exec distrobox-host-exec podman "$@"
    elif [[ -e /run/.toolboxenv ]]; then
        if ! command -v flatpak-spawn >/dev/null 2>&1; then
            printf 'Toolbx requires flatpak-spawn for host Podman commands.\n' >&2
            exit 1
        fi
        exec flatpak-spawn --host podman "$@"
    elif command -v podman >/dev/null 2>&1; then
        exec podman "$@"
    else
        printf 'Podman is unavailable. Run this recipe on the host, in Toolbx, or in Distrobox.\n' >&2
        exit 1
    fi

# Profile synthetic cache churn without MongoDB.
test-memory:
    #!/usr/bin/env bash
    set -euo pipefail
    case "$(uname -s)" in
        Linux) ;;
        *) printf '%s\n' 'Memory tests require the locked Linux environment: https://bloomberg.github.io/memray/' >&2; exit 1 ;;
    esac
    # For -m memory: The default is not memory. We override it because this lane runs
    # allocation tests.
    # For -n 0: The default is auto. We override it because allocation measurements must
    # run without competing worker processes (https://github.com/pytest-dev/pytest-xdist/blob/v3.8.0/docs/distribution.rst).
    # pytest-memray: https://pytest-memray.readthedocs.io/en/v1.11.0/usage.html
    # --trace-python-allocators: The default is false. We override it because allocation
    # ceilings must include Python allocator activity.
    # --capture=no: The default is fd capture. We override it because retained captured
    # output would distort measurements.
    # --log-level/--log-file-level=CRITICAL: The default is the configured DEBUG level. We
    # override it because retained debug records would distort measurements.
    # --log-file=/dev/null: The default is .cache/pytest/pytest.log. We override it because
    # measurement runs must not create persistent diagnostic logs.
    # --timeout=120: The default is the configured 30-second timeout. We override it because profiled
    # allocation workloads need a longer bounded runtime.
    exec uv run --group memory -- pytest tests/memory -m memory -n 0 --memray --trace-python-allocators --memray-bin-path=.cache/memory-reports --capture=no --log-level=CRITICAL --log-file=/dev/null --log-file-level=CRITICAL --timeout=120

test-integration:
    #!/usr/bin/env bash
    set -euo pipefail

    # pytest: https://github.com/pytest-dev/pytest/blob/9.2.0/doc/en/reference/reference.rst
    # --log-file-level=WARNING in test-integration/test-e2e/tests_and_coverage:
    # The default is the configured DEBUG level. We override it because uploaded CI logs need
    # warnings/failures without verbose successful-operation traces.
    pytest_log_args=()
    if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
        pytest_log_args=(--log-file-level=WARNING)
    fi
    # -m: The default is the configured marker expression, not memory. We override it because this lane runs
    # integration tests.
    exec just pytest -- -m 'integration and not memory' "${pytest_log_args[@]}"

test-e2e:
    #!/usr/bin/env bash
    set -euo pipefail

    pytest_log_args=()
    if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
        pytest_log_args=(--log-file-level=WARNING)
    fi
    # -m: The default is the configured marker expression, not memory. We override it because this lane runs
    # end-to-end tests.
    exec just pytest -- -m 'e2e and not memory' "${pytest_log_args[@]}"

examples:
    just pytest -- tests/examples

latency-chart remote_deployment:
    #!/usr/bin/env bash
    set -euo pipefail

    source "{{ justfile_directory() }}/development/scripts/testcontainers-bridge.sh"
    report_dir="$(mktemp -d /tmp/client-query-cache-latency-chart.XXXXXX)"
    uv run -- python -m development.benchmarks.stream_cost.run --output-dir "${report_dir}" --workload read_heavy-small
    uv run -- python -m development.benchmarks.cached_hit_latency --output "${report_dir}/cached-hit-latency.json"
    # pytest-xdist: https://github.com/pytest-dev/pytest-xdist/blob/v3.8.0/docs/distribution.rst
    # -n: The default is the configured automatic worker count. We override it because
    # latency measurements must run without competing workers.
    just pytest -- -n 0 tests/benchmark/real_server/test_cache_benefit.py
    uv run -- python development/scripts/render_latency_chart.py \
        --local-report "${report_dir}/read_heavy-small.report.v1.json" \
        --real-server-log "{{ justfile_directory() }}/.cache/pytest/pytest.log" \
        --remote-deployment "$1" \
        --cached-hit-report "${report_dir}/cached-hit-latency.json"
    printf 'Benchmark reports: %s\n' "${report_dir}"

tests_and_coverage:
    #!/usr/bin/env bash
    set -euo pipefail

    coverage_workspace="$(mktemp -d /tmp/client-query-cache-coverage.XXXXXX)"
    export COVERAGE_FILE="${coverage_workspace}/.coverage"
    pytest_log_args=()
    if [[ "${GITHUB_ACTIONS:-}" == "true" ]]; then
        pytest_log_args=(--log-file-level=WARNING)
    fi
    # pytest-cov: https://github.com/pytest-dev/pytest-cov/blob/v7.1.0/docs/config.rst
    # --cov: The default is no coverage measurement. We override it because this gate
    # enforces the 100% threshold.
    # -qq: The default is verbosity zero. We override it because
    # contributor output should emphasize failures.
    just pytest -- --cov -qq "${pytest_log_args[@]}"
    uv run -- python -c 'from pathlib import Path; import sys; coverage_exclusions = [(path, line_number) for path in Path("src/client_query_cache").rglob("*.py") for line_number, line in enumerate(path.read_text().splitlines(), start=1) if "pragma: no cover" in line]; sys.stderr.write("".join(f"{path}:{line_number}: prohibited pragma: no cover\n" for path, line_number in coverage_exclusions)); sys.exit(bool(coverage_exclusions))'
    uv run -- strict-no-cover
