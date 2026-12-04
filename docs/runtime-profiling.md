# Runtime profiling

Use the runtime profiler to compare the Gaiascapes server, native desktop,
WebKit helpers, SuperCollider, and provider workers while an installation is running. It
samples hosts concurrently and writes the report on the machine where
you invoke it. Each target needs Python 3.8 or later and the system
`ps` command. For remote targets, configure SSH key authentication and
verify the host key first. The profiler streams the collector over SSH.

```sh
profile_output=$(mktemp -d)
python3 scripts/profile_runtime.py \
  --target local --target ff-gaiascapes \
  --seconds 120 --interval 2 --workload \
  --output "$profile_output/live.json"
```

Repeat `--target` with a hostname, SSH alias, or `user@hostname` for each
machine. Use `--port` if those installations use a different loopback
HTTP port. Run separate commands for hosts configured with different
ports. The program returns an error status if a target could not be
collected, had no healthy response, or did not have an identifiable
server process. When other targets succeed, their results still appear
in the JSON. Use a new output filename for each run.

For a hardware comparison, match Gaiascapes versions, sound and display
settings, playback state, and window size. Wait for the app to settle
before starting the capture. For an effect comparison, change one
setting in an isolated test installation and repeat the capture.

- **Process CPU** uses changes in cumulative CPU time over elapsed
  time. A value of 100% corresponds to one fully occupied logical CPU.
  Each role adds the processes tracked under that role in the same
  interval. The first sample and intervals with a newly observed process
  in that role use no CPU value for the role. A process that exits before
  the next sample may leave some CPU time unobserved.
- **RSS** shows resident memory. Group totals can count the same shared
  pages more than once.
- **Attribution** follows the application process tree. It also matches
  detached macOS WebKit helpers by resource coalition and start time when available and
  recognizes SuperCollider launched by the Gaiascapes GUI shell script.
  On macOS, launch Gaiascapes from its own terminal window or service to
  avoid attributing concurrent WebKit apps launched by the same shell.
  A separately launched renderer or an external browser can be absent
  from the report.
- **Health latency** measures successful loopback `GET /healthz` calls,
  including client and server overhead. The timestamp and server version
  help identify when and what was sampled. The collector does not measure
  frame rate, input latency, audio underruns, or functions inside WebKit.
- **Linux counters** include WebKit per-thread CPU, host CPU and I/O wait,
  and available memory. Firmware flags, temperature, and CPU frequency
  appear when the hardware exposes them. `--workload` adds a single
  playback and display settings snapshot after the time series. The JSON
  excludes process arguments and raw API payloads.

For isolated UI interaction and settings tests, see [UI profiling](ui-profiling.md).

## Audio gaps on Linux

Use `pw-top` during a reproducible playback run and log changes in its ERR
column for the output device, playback stream, and any recording tap.
Compare changes with capture timestamps and host CPU samples. A recording
tap can lose frames itself, so count device errors separately.

To check scheduling, run `ps -T -C pipewire -o pid,spid,comm,cls,rtprio` and
check the PipeWire service logs for realtime scheduling failures. A data-loop
thread running with the normal time-sharing policy can miss deadlines during
CPU bursts. On Debian-family desktops, check whether the system provides
RealtimeKit or grants PipeWire realtime priority through resource limits.
See [PipeWire realtime scheduling](https://docs.pipewire.org/page_module_rt.html).
