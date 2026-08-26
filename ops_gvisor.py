"""Runs INSIDE the sandbox. Exercises the main file operations on /mnt/s3."""

import errno
import mmap
import os

M = "/mnt/s3"


def show(label, fn):
    try:
        print(f"{label:24s} OK    {fn()}")
    except OSError as e:
        print(f"{label:24s} FAIL  {errno.errorcode.get(e.errno, e.errno)}: {e.strerror}")


show("list", lambda: os.listdir(M))
show("read", lambda: open(f"{M}/greeting.txt").read().strip())


# The one thing gVisor breaks. mountpoint-s3 does not implement the FUSE CREATE
# opcode and answers ENOSYS; Linux catches that, sets fc->no_create and retries
# as MKNOD+OPEN, but gVisor has no such fallback and returns ENOSYS to userspace.
# This matters in practice because ~every program creates files this way:
# shell `>`, open(path, "w"), cp, tar, git.
def create_the_normal_way():
    fd = os.open(f"{M}/new.txt", os.O_WRONLY | os.O_CREAT, 0o644)
    os.close(fd)
    return "created"


show("open(O_CREAT)", create_the_normal_way)  # expect ENOSYS


# Workaround: do the fallback by hand. mknod(2) enters gVisor through a
# different path that sends FUSE_MKNOD directly, which mountpoint implements.
def create_and_write():
    os.mknod(f"{M}/new.txt", 0o100644)
    fd = os.open(f"{M}/new.txt", os.O_WRONLY)
    try:
        return f"wrote {os.write(fd, b'written from the sandbox')} bytes"
    finally:
        os.close(fd)


show("mknod + write", create_and_write)
show("read back", lambda: open(f"{M}/new.txt").read())
show("delete", lambda: (os.unlink(f"{M}/new.txt"), "deleted")[1])


# Overwriting an existing object needs --allow-overwrite, which cannot be used
# here: it requires the FUSE_ATOMIC_O_TRUNC capability that gVisor never
# advertises, so mount-s3 panics at INIT and wedges the mount.
def overwrite():
    fd = os.open(f"{M}/greeting.txt", os.O_WRONLY | os.O_TRUNC)
    try:
        return f"wrote {os.write(fd, b'replaced')}"
    finally:
        os.close(fd)


show("overwrite existing", overwrite)  # expect EPERM


# Appending is rejected on every runtime: mountpoint uploads strictly
# sequentially from offset 0, so this is S3 semantics, not a gVisor limit.
def append():
    fd = os.open(f"{M}/greeting.txt", os.O_WRONLY | os.O_APPEND)
    try:
        return f"wrote {os.write(fd, b'more')}"
    finally:
        os.close(fd)


show("append", append)  # expect EPERM, on any runtime


# gVisor returns ENOSYS from ConfigureMMap for FUSE files, so nothing on the
# mount can be memory-mapped. This hits any FUSE filesystem, not just mount-s3,
# and breaks mmap-based readers (SQLite, safetensors, numpy.memmap, Arrow).
def mmap_direct():
    fd = os.open(f"{M}/greeting.txt", os.O_RDONLY)
    try:
        m = mmap.mmap(fd, 0, prot=mmap.PROT_READ)
        head = m[:5]
        m.close()
        return head
    finally:
        os.close(fd)


show("mmap on the mount", mmap_direct)  # expect ENOSYS


# Workaround: copy off the mount first. Local files map fine; only FUSE is
# affected. The cost is a full read plus the disk space.
def mmap_after_copy():
    with open(f"{M}/greeting.txt", "rb") as src, open("/tmp/local.txt", "wb") as dst:
        dst.write(src.read())
    fd = os.open("/tmp/local.txt", os.O_RDONLY)
    try:
        m = mmap.mmap(fd, 0, prot=mmap.PROT_READ)
        head = m[:5]
        m.close()
        return head
    finally:
        os.close(fd)


show("mmap after copy", mmap_after_copy)
