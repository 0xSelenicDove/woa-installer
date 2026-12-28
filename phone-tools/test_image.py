"""End to end on image files, no phone: capture an NTFS volume with Windows-like permissions,
apply it with the built wimlib, add setup files, and check the permissions that come out.

Run as root on aarch64 Linux:  sudo python3 phone-tools/test_image.py dist/stage"""
import os, struct, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import woa_ntfs as n

FULL, READ_EXEC = 0x1F01FF, 0x1200A9
SYSTEM, ADMINS, APP_PACKAGES = "S-1-5-18", "S-1-5-32-544", "S-1-15-2-1"


def sid(text):
    parts = text.split("-")[2:]
    subs = [int(x) for x in parts[1:]]
    return struct.pack("<BB", 1, len(subs)) + int(parts[0]).to_bytes(6, "big") + \
        b"".join(struct.pack("<I", x) for x in subs)


def descriptor():
    """What a Windows system folder roughly looks like: inheritable, apps may read and run."""
    body = b""
    for who, mask in ((SYSTEM, FULL), (ADMINS, FULL), (APP_PACKAGES, READ_EXEC)):
        body += struct.pack("<BBHI", 0, 0x03, 8 + len(sid(who)), mask) + sid(who)
    acl = struct.pack("<BBHHH", 2, 0, 8 + len(body), 3, 0) + body
    owner = group = sid(ADMINS)
    return struct.pack("<BBHIIII", 1, 0, 0x8004, 20, 20 + len(owner), 0,
                       20 + len(owner) + len(group)) + owner + group + acl


class LocalPhone:
    """The installer's device commands, run here."""
    def su(self, cmd, check=True, mutating=False):
        return subprocess.run(["sh", "-c", cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              check=check).stdout.decode(errors="replace").strip()


def run(*cmd):
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True)


def main(tools):
    tools = Path(tools).resolve()
    ntfs3g, wimlib, secaudit = tools / "ntfs-3g", tools / "wimlib-imagex", tools / "ntfssecaudit"
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        mnt, wim = t / "mnt", t / "test.wim"
        src, dst = t / "src.img", t / "dst.img"
        mnt.mkdir()
        for img in (src, dst):
            run("truncate", "-s", "64M", img)
            run(tools / "mkntfs", "-F", "-Q", "-s", "4096", img)

        run(ntfs3g, src, mnt)
        try:
            windows = mnt / "Windows"
            (windows / "System32").mkdir(parents=True)
            for path in n.APP_FILES:
                (mnt / path.lstrip("/")).write_bytes(b"MZ")
            for item in [mnt, windows] + sorted(windows.rglob("*")):     # mnt: the volume root
                os.setxattr(item, "system.ntfs_acl", descriptor())
        finally:
            run("umount", mnt)

        run(wimlib, "capture", src, wim)
        run(wimlib, "apply", wim, "1", dst)
        ph = LocalPhone()
        n.check_permissions(ph, secaudit, str(dst))
        print("applied image: permissions OK")

        setup = t / "overlay"
        (setup / "Windows" / "Panther").mkdir(parents=True)
        (setup / "Windows" / "Panther" / "unattend.xml").write_text("<x/>")
        (setup / "Drivers").mkdir()
        (setup / "Drivers" / "x.inf").write_text("inf")
        run(ntfs3g, "-o", "rw," + n.setup_mount_options(ph, str(t / "usermap")), dst, mnt)
        try:
            n.copy_overlay(ph, str(setup), str(mnt))
        finally:
            run("umount", mnt)
        added = ("/Windows/Panther/unattend.xml", "/Drivers", "/Drivers/x.inf")
        for path in added:
            print(ph.su('%s -v %s "%s"' % (secaudit, dst, path), check=False))
        n.check_permissions(ph, secaudit, str(dst), added)
        print("after adding setup files: permissions OK")


if __name__ == "__main__":
    main(sys.argv[1])
