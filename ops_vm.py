"""Runs INSIDE the sandbox. Same operations as ops_gvisor.py, on the VM runtime.

The only difference on a real kernel is that mmap works. What still fails is
S3 semantics rather than the kernel.
"""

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


# mountpoint answers ENOSYS to FUSE CREATE; the kernel retries as MKNOD+OPEN.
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


# Still fails: mountpoint's uploader is sequential-from-zero. Not a kernel limit.
def append():
    fd = os.open(f"{M}/greeting.txt", os.O_WRONLY | os.O_APPEND)
    try:
        return f"wrote {os.write(fd, b'more')}"
    finally:
        os.close(fd)


show("append", append)  # expect EPERM


# Works on a real kernel; ENOSYS under gVisor, see ops_gvisor.py.
def mmap_direct():
    fd = os.open(f"{M}/greeting.txt", os.O_RDONLY)
    try:
        m = mmap.mmap(fd, 0, prot=mmap.PROT_READ)
        head = m[:5]
        m.close()
        return head
    finally:
        os.close(fd)


show("mmap on the mount", mmap_direct)
