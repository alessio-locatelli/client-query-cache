# Shared collection-read measurements

This comparison measures the six cached read methods through the public APIs: direct PyMongo majority reads, independent process-local caches and the shared cache. It was first run for [issue #295](https://github.com/alessio-locatelli/client-query-cache/issues/295) and repeated for the current release.

## Conditions and limits

Measured on 2026-12-14 with the installed 1.1.0 release wheel, CPython 3.15.2, PyMongo 4.20.3, Fedora 45, Linux 7.3.8, glibc 2.44 and an AMD Ryzen 3 210 with eight logical CPUs. The `development/benchmarks/public_shared_cache.py` harness ran four spawned workers against its disposable pinned MongoDB 9.0.9 replica set, limited to two CPUs and 1 GiB. Tests and builds were stopped during timing.

Every run used `--diagnostics`: telemetry was enabled so that each window records its hits, misses and bypasses, and shared cold windows waited for completed admissions before sampling the owner's CPU. The harness's production-default mode, `--validate --disable-telemetry`, does not support count, distinct or written windows, so these figures include telemetry overhead in every caching path.

The shared owner has a 64 MiB budget and 80 MiB arena; independent managers retain their default 64 MiB per worker. Hot sets fit both configurations. A barrier starts measured reads after warmup, and two finish barriers keep workers and mappings alive while memory is sampled. Reader CPU sums workers and the shared owner during the measured interval; it excludes initialization, teardown, the writer and MongoDB. MongoDB CPU is reported separately. PSS sums workers and owner, excluding MongoDB and the harness parent.

Each configuration has one window per API, path and workload: these are bounded observations, not replicated estimates of universal P99 or a general performance ranking. Every caching window recorded zero bypasses. Timing output remains untracked.

## Methods without writes

Tables use **D / I / S** for direct PyMongo / independent caches / shared cache. Every hot caching window recorded 512 hits and zero misses; every cold caching window recorded 512 misses and zero hits. There are 128 measured calls per worker and 32 hot query keys. Cold filters select different seeded groups for each worker. Estimated counts have one hot collection; cold calls use different pre-created collections, with collection metadata warmed by an unrelated identity read before the measured interval.

Small results use one document per group with a 256-byte payload. Larger results use eight documents per group with 4,096-byte payloads: `find` and `aggregate` return all eight, `distinct` returns eight different payload values, sorted `find_one` returns one document, and `count_documents` returns a scalar count over eight documents. These change both result size and collection cardinality. Estimated counts return a scalar in both cases, so they have no larger-result window.

### Small results, hot

| Method                     | API   | Median µs D / I / S |     P99 µs D / I / S | Reader CPU s D / I / S | MongoDB CPU s D / I / S |     PSS MiB D / I / S |
| -------------------------- | ----- | ------------------: | -------------------: | ---------------------: | ----------------------: | --------------------: |
| `find_one`                 | sync  |  302.2 / 9.9 / 10.2 |  575.0 / 40.7 / 25.9 |  0.082 / 0.006 / 0.006 |   0.050 / 0.000 / 0.000 | 168.9 / 169.5 / 209.2 |
| `find_one`                 | async | 650.2 / 14.0 / 11.1 | 1215.1 / 31.1 / 35.1 |  0.226 / 0.008 / 0.007 |   0.076 / 0.000 / 0.000 | 170.2 / 170.9 / 210.6 |
| `find`                     | sync  | 370.7 / 28.8 / 17.2 | 831.6 / 113.4 / 93.4 |  0.100 / 0.016 / 0.011 |   0.053 / 0.000 / 0.000 | 168.9 / 169.5 / 209.4 |
| `find`                     | async | 404.7 / 17.8 / 29.0 |  856.3 / 68.9 / 69.0 |  0.147 / 0.011 / 0.015 |   0.052 / 0.000 / 0.000 | 170.2 / 170.7 / 210.8 |
| `aggregate`                | sync  | 331.8 / 13.9 / 21.2 |  551.2 / 75.7 / 45.4 |  0.080 / 0.009 / 0.011 |   0.064 / 0.000 / 0.000 | 169.0 / 169.5 / 209.3 |
| `aggregate`                | async | 441.6 / 16.8 / 16.0 |  791.3 / 47.0 / 68.9 |  0.149 / 0.010 / 0.010 |   0.067 / 0.000 / 0.000 | 170.3 / 170.6 / 210.6 |
| `count_documents`          | sync  |   452.1 / 8.5 / 8.3 |  871.6 / 24.9 / 19.2 |  0.096 / 0.005 / 0.005 |   0.099 / 0.000 / 0.000 | 168.9 / 169.2 / 209.2 |
| `count_documents`          | async |   498.0 / 8.1 / 9.6 |  758.0 / 23.7 / 20.8 |  0.153 / 0.005 / 0.006 |   0.096 / 0.000 / 0.000 | 170.2 / 170.5 / 210.5 |
| `estimated_document_count` | sync  |   214.5 / 6.4 / 4.7 |  429.3 / 14.9 / 16.1 |  0.062 / 0.004 / 0.003 |   0.028 / 0.000 / 0.000 | 168.9 / 169.2 / 209.1 |
| `estimated_document_count` | async |   316.3 / 7.1 / 8.4 |  635.9 / 20.2 / 18.8 |  0.121 / 0.004 / 0.005 |   0.031 / 0.000 / 0.000 | 170.1 / 170.5 / 210.4 |
| `distinct`                 | sync  |   302.4 / 5.8 / 7.1 |  744.3 / 18.2 / 25.7 |  0.078 / 0.004 / 0.005 |   0.057 / 0.000 / 0.000 | 168.9 / 169.4 / 209.4 |
| `distinct`                 | async |  391.5 / 10.3 / 8.2 |  650.5 / 23.0 / 42.7 |  0.137 / 0.006 / 0.006 |   0.057 / 0.000 / 0.000 | 170.4 / 170.7 / 210.8 |

### Small results, cold

| Method                     | API   |   Median µs D / I / S |        P99 µs D / I / S | Reader CPU s D / I / S | MongoDB CPU s D / I / S |     PSS MiB D / I / S |
| -------------------------- | ----- | --------------------: | ----------------------: | ---------------------: | ----------------------: | --------------------: |
| `find_one`                 | sync  | 289.0 / 356.0 / 570.6 |  454.4 / 932.2 / 1074.2 |  0.081 / 0.112 / 0.208 |   0.049 / 0.054 / 0.055 | 169.0 / 169.7 / 211.7 |
| `find_one`                 | async | 457.5 / 479.9 / 775.3 | 933.8 / 1319.1 / 1882.6 |  0.171 / 0.195 / 0.335 |   0.059 / 0.057 / 0.067 | 170.2 / 171.1 / 213.1 |
| `find`                     | sync  | 369.5 / 466.2 / 586.3 |  680.4 / 830.5 / 1177.8 |  0.102 / 0.149 / 0.226 |   0.061 / 0.056 / 0.052 | 169.0 / 169.7 / 213.2 |
| `find`                     | async | 419.8 / 499.3 / 781.5 |  939.8 / 918.4 / 1280.0 |  0.153 / 0.193 / 0.336 |   0.065 / 0.055 / 0.058 | 170.3 / 171.1 / 214.6 |
| `aggregate`                | sync  | 333.0 / 391.4 / 613.1 |  654.9 / 714.4 / 1173.1 |  0.082 / 0.111 / 0.223 |   0.064 / 0.065 / 0.074 | 168.9 / 170.0 / 212.8 |
| `aggregate`                | async | 433.0 / 507.1 / 758.3 |  786.4 / 996.6 / 1408.3 |  0.147 / 0.188 / 0.323 |   0.069 / 0.067 / 0.074 | 170.1 / 171.3 / 214.1 |
| `count_documents`          | sync  | 377.2 / 416.8 / 611.3 |   691.5 / 743.2 / 913.9 |  0.076 / 0.098 / 0.197 |   0.090 / 0.089 / 0.094 | 168.8 / 169.3 / 211.3 |
| `count_documents`          | async | 487.3 / 562.2 / 809.4 | 821.7 / 1040.0 / 1259.6 |  0.150 / 0.180 / 0.314 |   0.095 / 0.100 / 0.105 | 170.2 / 170.6 / 212.7 |
| `estimated_document_count` | sync  | 206.1 / 230.1 / 334.1 |   462.9 / 379.8 / 753.0 |  0.062 / 0.072 / 0.128 |   0.028 / 0.029 / 0.031 | 169.0 / 170.1 / 212.8 |
| `estimated_document_count` | async | 299.0 / 422.4 / 481.0 |  541.5 / 1295.8 / 771.0 |  0.123 / 0.170 / 0.215 |   0.030 / 0.117 / 0.035 | 170.4 / 171.4 / 214.1 |
| `distinct`                 | sync  | 279.2 / 306.4 / 482.7 |   454.6 / 575.5 / 821.6 |  0.068 / 0.084 / 0.175 |   0.052 / 0.053 / 0.057 | 169.0 / 169.7 / 211.3 |
| `distinct`                 | async | 392.8 / 427.5 / 657.7 |  689.9 / 799.8 / 1127.6 |  0.138 / 0.160 / 0.283 |   0.056 / 0.056 / 0.061 | 170.3 / 170.9 / 212.7 |

### Large results, hot

| Method            | API   | Median µs D / I / S |    P99 µs D / I / S | Reader CPU s D / I / S | MongoDB CPU s D / I / S |     PSS MiB D / I / S |
| ----------------- | ----- | ------------------: | ------------------: | ---------------------: | ----------------------: | --------------------: |
| `find_one`        | sync  | 310.6 / 10.2 / 17.6 | 593.1 / 41.3 / 39.9 |  0.085 / 0.008 / 0.010 |   0.050 / 0.000 / 0.000 | 168.9 / 169.4 / 209.3 |
| `find_one`        | async | 503.5 / 10.3 / 12.2 | 942.3 / 50.2 / 43.9 |  0.184 / 0.007 / 0.008 |   0.060 / 0.000 / 0.000 | 170.1 / 170.7 / 210.8 |
| `find`            | sync  | 355.3 / 23.1 / 28.8 | 558.5 / 94.7 / 67.9 |  0.098 / 0.017 / 0.016 |   0.058 / 0.000 / 0.000 | 169.0 / 172.9 / 210.5 |
| `find`            | async | 499.6 / 23.0 / 30.8 | 875.2 / 73.9 / 60.2 |  0.173 / 0.014 / 0.017 |   0.063 / 0.000 / 0.005 | 170.1 / 174.1 / 211.8 |
| `aggregate`       | sync  | 385.9 / 21.9 / 27.9 | 586.7 / 81.7 / 96.7 |  0.094 / 0.015 / 0.019 |   0.075 / 0.000 / 0.000 | 169.0 / 172.8 / 210.5 |
| `aggregate`       | async | 502.3 / 21.1 / 22.5 | 863.9 / 83.3 / 87.7 |  0.169 / 0.013 / 0.015 |   0.080 / 0.000 / 0.000 | 170.3 / 174.2 / 211.8 |
| `count_documents` | sync  |  382.2 / 11.6 / 8.6 | 658.5 / 25.7 / 26.3 |  0.077 / 0.006 / 0.006 |   0.091 / 0.000 / 0.000 | 168.9 / 169.3 / 209.2 |
| `count_documents` | async |   494.1 / 8.2 / 9.6 | 710.2 / 19.2 / 23.4 |  0.152 / 0.005 / 0.006 |   0.097 / 0.000 / 0.000 | 170.1 / 170.6 / 210.6 |
| `distinct`        | sync  | 317.6 / 14.0 / 11.4 | 534.8 / 76.2 / 29.1 |  0.076 / 0.008 / 0.007 |   0.063 / 0.000 / 0.000 | 169.0 / 173.1 / 210.6 |
| `distinct`        | async | 458.6 / 16.6 / 13.3 | 920.2 / 54.8 / 42.5 |  0.157 / 0.010 / 0.008 |   0.075 / 0.000 / 0.000 | 170.3 / 174.3 / 211.9 |

### Large results, cold

| Method            | API   |    Median µs D / I / S |        P99 µs D / I / S | Reader CPU s D / I / S | MongoDB CPU s D / I / S |     PSS MiB D / I / S |
| ----------------- | ----- | ---------------------: | ----------------------: | ---------------------: | ----------------------: | --------------------: |
| `find_one`        | sync  |  384.8 / 467.8 / 710.5 |  796.1 / 938.2 / 1334.1 |  0.106 / 0.143 / 0.262 |   0.057 / 0.061 / 0.067 | 169.1 / 171.0 / 214.0 |
| `find_one`        | async |  542.0 / 618.0 / 945.6 | 955.9 / 1119.3 / 1836.9 |  0.190 / 0.235 / 0.393 |   0.067 / 0.068 / 0.077 | 170.2 / 172.5 / 215.4 |
| `find`            | sync  |  382.2 / 507.0 / 801.5 |  578.3 / 780.0 / 1361.9 |  0.102 / 0.160 / 0.318 |   0.062 / 0.065 / 0.073 | 168.9 / 189.5 / 233.3 |
| `find`            | async | 503.4 / 661.6 / 1005.1 | 892.5 / 1174.3 / 1710.8 |  0.176 / 0.261 / 0.437 |   0.068 / 0.071 / 0.083 | 170.2 / 190.8 / 234.9 |
| `aggregate`       | sync  |  415.8 / 525.3 / 858.6 |  648.6 / 860.8 / 1358.8 |  0.104 / 0.158 / 0.313 |   0.081 / 0.081 / 0.091 | 168.9 / 189.6 / 232.0 |
| `aggregate`       | async | 503.3 / 687.3 / 1050.8 | 959.5 / 1087.1 / 1549.8 |  0.166 / 0.257 / 0.430 |   0.084 / 0.088 / 0.104 | 170.4 / 191.0 / 233.5 |
| `count_documents` | sync  |  382.0 / 413.0 / 638.5 |  597.0 / 653.2 / 1008.1 |  0.078 / 0.095 / 0.200 |   0.092 / 0.093 / 0.096 | 168.8 / 169.4 / 211.3 |
| `count_documents` | async |  510.7 / 565.3 / 806.0 | 857.9 / 1021.0 / 1202.0 |  0.157 / 0.186 / 0.310 |   0.097 / 0.105 / 0.112 | 170.2 / 170.6 / 212.8 |
| `distinct`        | sync  |  352.8 / 434.3 / 626.6 |  589.7 / 761.2 / 1015.8 |  0.083 / 0.125 / 0.230 |   0.068 / 0.069 / 0.077 | 169.0 / 189.3 / 230.4 |
| `distinct`        | async |  470.4 / 563.5 / 871.2 | 779.2 / 1020.3 / 1475.5 |  0.159 / 0.208 / 0.361 |   0.073 / 0.078 / 0.083 | 170.4 / 190.5 / 231.9 |

Hot hits took 5–31 µs at the median in both caching paths, against 210–650 µs for direct reads, and sent no reads to MongoDB; measured MongoDB CPU was zero in every hot caching window except 0.005 s in the larger-result shared async `find` window. Neither caching path was consistently faster than the other. A cold miss took 20–185 µs longer than a direct read with independent caches and 130–550 µs longer with the shared cache, which also used 1.3–2.1 times the reader CPU of independent misses. With only 32 hot query keys, the owner adds about 40 MiB to combined PSS instead of saving memory. These measurements support reusing shared results across workers while making the miss and small-working-set costs explicit.

## Concurrent writes at a matching read rate

Each window requests 2,000 reads per second across four workers for 256 calls per worker, with eight 256-byte-payload documents per group and 32 hot keys. A writer updates one document in group zero every 20 ms; every path completed 26 writes. Actual throughput was 1,998–2,005 reads per second in every window. The writer changes a field outside the group predicate, so broad namespace invalidation is deliberately conservative. The workload does not assert read-after-write correctness, so a hit rate here is not evidence of freshness; integration tests cover real-stream correctness and admission races.

CPU below sums reader, MongoDB, writer and harness-parent CPU during the interval. Memory remains worker-plus-owner PSS. Hit percentages are measured outcomes.

| Method                     | API   |   Median µs D / I / S |        P99 µs D / I / S | Total CPU s D / I / S |     PSS MiB D / I / S | Hit % I / S |   Writes |
| -------------------------- | ----- | --------------------: | ----------------------: | --------------------: | --------------------: | ----------: | -------: |
| `find_one`                 | sync  | 479.6 / 503.2 / 676.5 |   871.5 / 937.0 / 968.4 | 0.512 / 0.600 / 0.713 | 168.9 / 169.4 / 209.4 |   0.8 / 0.8 | 26/26/26 |
| `find_one`                 | async | 552.8 / 649.2 / 816.6 | 928.7 / 1188.3 / 1160.3 | 0.660 / 0.817 / 0.841 | 170.2 / 170.8 / 210.7 |  0.8 / 17.8 | 26/26/26 |
| `find`                     | sync  | 430.3 / 560.2 / 685.0 |  599.6 / 954.5 / 1141.9 | 0.439 / 0.634 / 0.720 | 168.8 / 169.5 / 209.5 |   2.0 / 2.4 | 26/26/26 |
| `find`                     | async | 539.6 / 643.9 / 739.5 | 876.4 / 1297.3 / 1132.9 | 0.637 / 0.812 / 0.754 | 170.3 / 170.8 / 210.9 |  1.6 / 27.5 | 26/26/26 |
| `aggregate`                | sync  | 470.7 / 558.0 / 725.6 |  770.8 / 806.2 / 1242.5 | 0.515 / 0.640 / 0.764 | 169.0 / 169.5 / 209.5 |   1.6 / 2.3 | 26/26/26 |
| `aggregate`                | async | 596.5 / 660.8 / 774.5 | 896.2 / 1222.0 / 1269.8 | 0.685 / 0.835 / 0.794 | 170.4 / 170.8 / 210.9 |  2.0 / 23.2 | 26/26/26 |
| `count_documents`          | sync  | 525.9 / 571.5 / 719.1 |   843.5 / 779.8 / 957.1 | 0.557 / 0.639 / 0.727 | 168.8 / 169.5 / 209.4 |   1.6 / 1.6 | 26/26/26 |
| `count_documents`          | async | 635.0 / 721.5 / 786.1 | 917.2 / 1316.9 / 1455.2 | 0.722 / 0.870 / 0.808 | 170.2 / 170.7 / 210.8 |  2.0 / 22.9 | 26/26/26 |
| `estimated_document_count` | sync  |   320.6 / 13.3 / 17.2 |   568.1 / 604.0 / 857.4 | 0.333 / 0.213 / 0.184 | 169.0 / 169.4 / 209.3 | 89.8 / 89.8 | 26/26/26 |
| `estimated_document_count` | async |   389.7 / 22.3 / 20.1 |  689.1 / 663.9 / 1028.8 | 0.494 / 0.284 / 0.217 | 170.4 / 170.8 / 210.7 | 89.8 / 91.8 | 26/26/26 |
| `distinct`                 | sync  | 410.7 / 477.9 / 595.0 |   713.4 / 674.4 / 781.5 | 0.444 / 0.546 / 0.613 | 169.1 / 169.6 / 209.6 |   2.0 / 2.0 | 26/26/26 |
| `distinct`                 | async | 501.9 / 593.6 / 678.7 | 767.6 / 1183.2 / 1185.2 | 0.598 / 0.765 / 0.681 | 170.4 / 170.7 / 210.9 |  1.6 / 30.5 | 26/26/26 |

The filtered shapes lose their 32-key working set after each write: hit rates were 0.8–2.4% except for shared async windows, which reached 18–31%, and caching cost more latency and CPU than direct reads. Estimated counts reuse a single namespace key between writes and reached 90–92% hits, with much lower median latency and CPU than direct reads. [Selective invalidation](../../../user/usage/selective-invalidation.md) retains eligible `find()` and `count_documents()` results through writes that cannot affect them.

## Reproduce

Build the release wheel and run each configuration with a new output path:

```bash
just build
just benchmark-shared-cache -- --method find --repetitions 1 --samples 128 --hot-keys 32 --document-bytes 256 --diagnostics --output /tmp/agents/collection-read-find.json
```

Substitute each of `find_one`, `find`, `aggregate`, `count_documents`, `estimated_document_count` and `distinct`:

- Small: `--samples 128 --hot-keys 32 --document-bytes 256`.
- Larger: `--samples 128 --hot-keys 32 --result-documents 8 --document-bytes 4096`, excluding estimated counts.
- Writes: `--samples 256 --hot-keys 32 --result-documents 8 --document-bytes 256 --workloads hot --read-rate 2000 --write-interval 0.02`.

Keep `--repetitions 1` and `--diagnostics` for these bounded configurations. Models and paths default to both APIs and all three comparison paths. Cold estimated counts require at most 255 samples per worker because each call needs a distinct collection. Each configuration takes about 20 seconds.
