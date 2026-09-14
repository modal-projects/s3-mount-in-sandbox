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


# Creating a file the normal way: open(O_CREAT), which is also what shell `>`,
# cp and tar do. mountpoint answers ENOSYS to FUSE CREATE and gVisor
# retries as MKNOD+OPEN, the same fallback Linux does.
def create_and_write():
    fd = os.open(f"{M}/new.txt", os.O_WRONLY | os.O_CREAT, 0o644)
    try:
        return f"wrote {os.write(fd, b'written from the sandbox')} bytes"
    finally:
        os.close(fd)


show("open(O_CREAT) + write", create_and_write)
show("read back", lambda: open(f"{M}/new.txt").read())
show("delete", lambda: (os.unlink(f"{M}/new.txt"), "deleted")[1])


# Needs --allow-overwrite on the mount; without it mount-s3 answers EPERM.
def overwrite():
    fd = os.open(f"{M}/greeting.txt", os.O_WRONLY | os.O_TRUNC)
    try:
        return f"wrote {os.write(fd, b'replaced')}"
    finally:
        os.close(fd)


show("overwrite existing", overwrite)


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
