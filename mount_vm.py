"""Mount an S3 bucket inside a Modal Sandbox — the VM runtime.

The S3 endpoint is a MinIO server running in a separate sandbox, reached over
the network, so this exercises a real remote endpoint. Point ENDPOINT and the
credentials at real S3 and nothing else changes.

Same as mount_gvisor.py on a real kernel. The one difference is that files on
the mount can be mmap-ed. The trade-offs are no GPUs and no
Sandbox.reload_volumes().

Run:  python mount_vm.py
"""

from pathlib import Path

import modal

app = modal.App.lookup("s3-mount-example", create_if_missing=True)

KEY, SECRET, BUCKET = "admin", "password123", "data"

server_image = modal.Image.debian_slim().apt_install("curl").run_commands(
    "curl -fsSL -o /usr/local/bin/minio https://dl.min.io/server/minio/release/linux-amd64/minio",
    "curl -fsSL -o /usr/local/bin/mc https://dl.min.io/client/mc/release/linux-amd64/mc",
    "chmod +x /usr/local/bin/minio /usr/local/bin/mc",
)

client_image = modal.Image.debian_slim().apt_install("curl", "fuse3").run_commands(
    "curl -fsSL -o /tmp/m.deb https://s3.amazonaws.com/mountpoint-s3-release/latest/x86_64/mount-s3.deb",
    "apt-get update && apt-get install -y /tmp/m.deb",
)


def start_store():
    """A MinIO server in its own sandbox, exposed over an HTTPS tunnel."""
    store = modal.Sandbox.create(
        "bash", "-c",
        f"mkdir -p /data && MINIO_ROOT_USER={KEY} MINIO_ROOT_PASSWORD={SECRET} "
        "minio server /data --address :9000",
        image=server_image, app=app, encrypted_ports=[9000], timeout=1800,
    )
    store.exec("bash", "-c", f"""
until curl -sf http://localhost:9000/minio/health/live; do sleep 1; done
mc alias set local http://localhost:9000 {KEY} {SECRET}
mc mb --ignore-existing local/{BUCKET}
echo 'hello from s3' | mc pipe local/{BUCKET}/greeting.txt
""").wait()
    return store, store.tunnels()[9000].url


def main():
    store, endpoint = start_store()
    print("minio endpoint:", endpoint)

    # A real kernel, so /dev/fuse and CAP_SYS_ADMIN come with the runtime.
    sb = modal.Sandbox.create(
        "sleep", "1200", image=client_image, app=app, timeout=1500,
        experimental_options={"vm_runtime": True},
    )
    print("sandbox:", sb.object_id)

    # --allow-delete enables unlink; --allow-overwrite lets open(O_TRUNC) replace
    # an existing object. Both are off by default in mount-s3.
    p = sb.exec("bash", "-c", f"""
mkdir -p /mnt/s3
AWS_ACCESS_KEY_ID={KEY} AWS_SECRET_ACCESS_KEY={SECRET} \
setsid nohup mount-s3 {BUCKET} /mnt/s3 \
  --endpoint-url {endpoint} --force-path-style --allow-delete --allow-overwrite \
  --foreground >/var/log/mount.log 2>&1 </dev/null &
sleep 8
grep -q /mnt/s3 /proc/mounts && echo MOUNTED || {{ echo FAILED; tail -5 /var/log/mount.log; }}
""")
    print(p.stdout.read().rstrip())
    p.wait()

    ops = (Path(__file__).parent / "ops_vm.py").read_text()
    sb.filesystem.write_text(ops, "/root/ops.py")
    p = sb.exec("python3", "/root/ops.py")
    print("\n" + p.stdout.read().rstrip())
    p.wait()

    # Confirm from the server side that writes really reached the bucket.
    p = store.exec("bash", "-c", f"mc ls -r local/{BUCKET}")
    print("\nobjects in the bucket:\n" + p.stdout.read().rstrip())
    p.wait()

    sb.terminate()
    store.terminate()


if __name__ == "__main__":
    main()
