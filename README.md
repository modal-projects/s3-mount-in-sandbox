# Mounting S3 inside a Modal Sandbox

Minimal, runnable examples of mounting an S3 bucket **from inside a Sandbox**
with [mountpoint-s3](https://github.com/awslabs/mountpoint-s3), on both runtimes.

This is not the same thing as a `CloudBucketMount`. A CBM's `mount-s3` runs on
the worker **host** and the result is bind-mounted into the container, so the
sandbox kernel is never a FUSE client. These examples run the FUSE daemon
*inside* the sandbox, which is the only way to attach a bucket **after** the
sandbox has been created.

```
mount_gvisor.py   driver — default runtime            ops_gvisor.py   runs inside
mount_vm.py       driver — vm_runtime                 ops_vm.py       runs inside
```

Each driver starts a MinIO server in its own sandbox and exposes it over an
HTTPS tunnel, so the mount talks to a genuinely remote endpoint. Point the
endpoint and credentials at real S3 and nothing else changes.

## Results

| operation | gVisor | VM |
|---|---|---|
| list, read | ✅ | ✅ |
| `open(O_CREAT)` | ❌ `ENOSYS` | ✅ |
| `mknod(2)` + write | ✅ | ✅ |
| read back, delete | ✅ | ✅ |
| overwrite existing | ❌ `EPERM` | ✅ (needs `--allow-overwrite`) |
| append | ❌ `EPERM` | ❌ `EPERM` |
| `mmap` on the mount | ❌ `ENOSYS` | ✅ |
| `mmap` after copying to `/tmp` | ✅ | ✅ |

## What you need to know before using this

**A default sandbox cannot mount anything at all.** There is no `CAP_SYS_ADMIN`
in the capability bounding set, so `mount(2)` fails outright — even `tmpfs`.
`experimental_options={"enable_docker_in_gvisor": True}` grants it. That option
also enables raw sockets, which is worth weighing for untrusted workloads.

**Never pass `--allow-overwrite` on gVisor.** It is the only flag that requires
a kernel *capability*: mount-s3 calls `add_capabilities(FUSE_ATOMIC_O_TRUNC)`,
gVisor advertises only `FUSE_MAX_PAGES`, so the call returns `Err(8)` and
mount-s3's `.expect()` panics. The panic happens during `INIT`, before the reply
is written, so the mount succeeds from the kernel's point of view and then every
access to it blocks forever. A wedged mount cannot be `umount`ed — discard the
sandbox.

**`open(O_CREAT)` is the one operation gVisor genuinely breaks.** mountpoint
does not implement the FUSE `CREATE` opcode and answers `ENOSYS`. Linux catches
that, sets `fc->no_create`, and retries as `MKNOD` + `OPEN`; gVisor has no such
fallback and returns `ENOSYS` to userspace. Calling `mknod(2)` yourself performs
that fallback by hand and works — but almost no real program creates files that
way, so in practice creation is broken for anything you don't control.

**`mmap` does not work on any FUSE mount under gVisor.** `ConfigureMMap`
returns `ENOSYS` unconditionally, which also rules out `execve` of a binary on
the mount. Copy to local disk first; only the FUSE mount is affected.

**Append and seek-then-write fail everywhere.** mountpoint uploads strictly
sequentially from offset zero, so these are S3 semantics rather than a runtime
limitation, and no patch or flag changes them.

## Flags

| flag | what it gates | enforced where |
|---|---|---|
| *(default)* | create new objects only | — |
| `--allow-delete` | `unlink` | mountpoint, a plain config check |
| `--allow-overwrite` | replacing an existing object; requires `O_TRUNC` | needs a kernel capability — panics on gVisor |
| `--read-only` | everything becomes `EROFS` | the kernel, via `MS_RDONLY` |

`--allow-delete` and `--allow-overwrite` are separate because the risks differ:
a delete destroys without replacement, an overwrite is a full-object replace
that S3 cannot roll back.
