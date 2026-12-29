# Worker fault recovery study

The timing study ended inconclusively at the observer-overhead check. The
[V8 registration](https://github.com/alessio-locatelli/client-query-cache/blob/26716105f2429d9d95841b1e2a3c7516ac228215/reports/worker-fault-recovery/v8/registration.md)
preserves the protocol and reproduction commands at the measured revision.
The full fault matrix never ran.

At 250 ms sampling intervals, four of six comparisons exceeded the 10% limit
on worker CPU per request. At one-second intervals, one independent-worker
comparison still exceeded that limit. One direct-read comparison exceeded the
allowance for 99th-percentile request latency, the larger of 10% or 0.2 ms
above the uninstrumented control. The preregistered stop rule required ending
the study after that retry. These results establish no operational recovery bound.
