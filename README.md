# Mounting S3 inside a Modal Sandbox

Mount an S3 bucket as a filesystem **from inside a running Sandbox**, using
[mountpoint-s3](https://github.com/awslabs/mountpoint-s3). Unlike a
`CloudBucketMount`, which is fixed when the Sandbox is created, this lets you
attach a bucket to a Sandbox that is already running.

```
mount_gvisor.py   default runtime         ops_gvisor.py   file operations, runs inside
mount_vm.py       runtime="vm"            ops_vm.py       file operations, runs inside
```

Each script starts a MinIO server in a second Sandbox so the example is
self-contained. To use real S3, point `--endpoint-url` and the credentials at
your bucket — nothing else changes.

## Setup

**1. Install mount-s3 in your image.**

```python
image = modal.Image.debian_slim().apt_install("curl", "fuse3").run_commands(
    "curl -fsSL -o /tmp/m.deb https://s3.amazonaws.com/mountpoint-s3-release/latest/x86_64/mount-s3.deb",
    "apt-get update && apt-get install -y /tmp/m.deb",
)
```

**2. Create the Sandbox with mount permission.** A default Sandbox cannot mount
filesystems. Pass `enable_docker_in_gvisor` to allow it:

```python
sb = modal.Sandbox.create(
    "sleep", "infinity", image=image, app=app,
    experimental_options={"enable_docker_in_gvisor": True},
)
```

**3. Mount the bucket from inside the Sandbox.**

```bash
mkdir -p /mnt/s3
AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=... \
  mount-s3 my-bucket /mnt/s3 --allow-delete --allow-overwrite
```

`--allow-delete` and `--allow-overwrite` are mount-s3 flags; without them the
mount is create-only. Use `--prefix path/to/dir/` to mount a subdirectory of
the bucket. For short-lived credentials, use an AWS profile with
`credential_process`; mount-s3 refreshes them automatically.

## What works

| operation | default runtime | `runtime="vm"` |
|---|---|---|
| list, read, stat | ✅ | ✅ |
| create a new file | ✅ | ✅ |
| write to a new file | ✅ | ✅ |
| delete (`--allow-delete`) | ✅ | ✅ |
| overwrite an existing file (`--allow-overwrite`) | ✅ | ✅ |
| append, or write in place | ❌ | ❌ |
| `mmap` a file on the mount | ❌ | ✅ |

Writing works the way S3 does: a file is written once, in order, from the
start, and becomes an object when it is closed. Append and in-place edits are
not possible on any runtime — write a new object instead.

Files can be created with whatever tool you like — `open(path, "w")`, shell
`>`, `cp`, `tar` — on both runtimes.

## Default runtime: one thing to know

**Copy files off the mount before `mmap`-ing or executing them.** Memory-mapping
a file on the mount fails with `ENOSYS` on the default runtime. Libraries that
do this include SQLite, safetensors, `numpy.memmap`, and Arrow. Copy to local
disk first:

```python
shutil.copy("/mnt/s3/model.safetensors", "/tmp/model.safetensors")
```

## Choosing a runtime

Use the **default runtime** unless your workload `mmap`s files on the mount and
you cannot copy them to local disk first. In that case use **`runtime="vm"`**,
which does not support GPUs.
