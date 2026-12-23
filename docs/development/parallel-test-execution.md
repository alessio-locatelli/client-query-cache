# Parallel test execution

Ordinary pytest commands use automatic parallelism with at most four workers. The
[`worksteal` scheduler](https://github.com/pytest-dev/pytest-xdist/blob/v3.8.0/docs/distribution.rst)
redistributes pending tests when workers run out of work, allowing slow tests in the same file
to run on different workers. Module fixtures can therefore be instantiated on multiple workers.
Workers that need MongoDB own separate session replica sets. MongoDB startup uses
bounded readiness checks before the first requesting test's timeout begins.

Choose a worker count for the available resources:

For `-n 2`, `-n 8` and `-n 0` below: The default is the configured automatic worker count.
We override it because these examples select a concrete worker budget for available resources
([pytest-xdist distribution](https://github.com/pytest-dev/pytest-xdist/blob/v3.8.0/docs/distribution.rst)).

```console
just pytest -- -n 2 tests/core
just pytest -- -n 8 tests/core
just pytest -- -n 0 tests/core
```

Numeric counts have no repository ceiling; `-n 0` runs serially. Automatic and logical CPU selection
are capped at four. Worker restarts retain [xdist's defaults](https://github.com/pytest-dev/pytest-xdist/blob/v3.8.0/docs/distribution.rst).

## Coverage

`just tests_and_coverage` runs the full suite once and combines branch coverage from every worker
with pytest-cov. It uses the existing coverage configuration, isolated coverage workspace,
100% threshold, and strict exclusion checks. Use the same command serially for comparison:

For `PYTEST_ADDOPTS='-n 0'`: The default is no environment-supplied options. We override it
because this comparison must disable automatic workers while keeping the coverage recipe
([pytest option precedence](https://github.com/pytest-dev/pytest/blob/9.2.0/doc/en/how-to/usage.rst#specifying-which-tests-to-run)).
For both `CI=true` commands: The default is inherited from the caller, otherwise unset.
We override it because this comparison must use the external benchmark's CI skip policy.

```console
CI=true PYTEST_ADDOPTS='-n 0' just tests_and_coverage
CI=true just tests_and_coverage
```

`CI=true` uses the external MongoDB benchmark's existing skip policy. Ordinary runs keep the same
test selection and conditional skips, including exclusion of the opt-in memory tier and the
submodule at `docs/specifications/`. Independent example subprocesses and installed wheels are not
instrumented by this coverage command.

Tests of forced worker termination establish the intended signal handlers before reporting
readiness. This avoids interrupting coverage.py's SIGTERM handler during its SQLite save.
Workers that return shutdown measurements are given time to exit and save their coverage within
the registered deadline. See [issue #354](https://github.com/alessio-locatelli/client-query-cache/issues/354).
If a combine warning recurs, preserve the named file for diagnosis. A 100% combined report
does not establish that every child saved its coverage.

## Diagnostics

The controller writes `.cache/pytest/pytest.log`; workers write `.cache/pytest/pytest-gw0.log`, `.cache/pytest/pytest-gw1.log`, and so on.
A custom `--log-file=diagnostics/run.log` produces `diagnostics/run-gw0.log` for worker zero.
Serial runs retain the selected path, and `/dev/null` disables file output in either mode.
Choose separate destinations for simultaneous pytest invocations. The database-backed CI job
retains controller and worker logs on failure for seven days.

## Serial debugging and measurements

Run interactive debugging and live output serially because distributed workers do not support
interactive standard input/output:

For serial-debugging `-n 0`: The default is the configured automatic worker count. We override it
because serial execution helps isolate distribution failures. For `--pdb`: The default is false.
We override it because this example opens the debugger at the failure site. For `-s`, the default
is configured fd capture. We override it because interactive debugging needs live input/output
([pytest reference](https://github.com/pytest-dev/pytest/blob/9.2.0/doc/en/reference/reference.rst)).

```console
just pytest -- -n 0 --pdb <node-id>
just pytest -- -n 0 -s <node-id>
```

`just test-memory` and the benchmark tox environment explicitly select serial execution.
Run the [external MongoDB benchmark](../../CONTRIBUTING.md#real-server-benchmark) separately for
isolated timing, retaining the recipe's optional environment-file loading:

For `-n 0`: The default is the configured automatic worker count. We override it because latency
measurements must run without competing worker processes.

```console
just pytest -- -n 0 tests/benchmark/real_server/test_cache_benefit.py
```

That benchmark remains part of ordinary full-suite selection when configured, where it competes
with other workers. Full-suite timings are not isolated evidence of the library's performance.

## CI host compatibility

MongoDB 8.0.37 and 9.0.4 include the Ubuntu kernel startup fix tracked in
[SERVER-131779](https://jira.mongodb.org/browse/SERVER-131779). The minimum-server
job runs on Ubuntu 24.04 with the digest-pinned MongoDB 8.0 image in
`tests/mongodb-minimum/docker-compose.yaml`. See the upstream
[kernel compatibility matrix](https://jira.mongodb.org/browse/SERVER-125742).
