"""Applying the image on the device: chunked WIM upload and the Windows permission check."""
import hashlib, os, struct, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import woa_ntfs as n

FULL, READ_EXEC = 0x1F01FF, 0x1200A9
EVERYONE, SYSTEM, APP_PACKAGES = "S-1-1-0", "S-1-5-18", "S-1-15-2-1"


def sid(text):
    parts = text.split("-")[2:]
    subs = [int(x) for x in parts[1:]]
    return struct.pack("<BB", 1, len(subs)) + int(parts[0]).to_bytes(6, "big") + \
        b"".join(struct.pack("<I", x) for x in subs)


def descriptor(*aces):
    """Self-relative security descriptor with allow ACEs given as (sid, mask[, flags])."""
    body = b""
    for a in aces:
        who, mask, flags = a[0], a[1], a[2] if len(a) > 2 else 0
        body += struct.pack("<BBHI", 0, flags, 8 + len(sid(who)), mask) + sid(who)
    acl = struct.pack("<BBHHH", 2, 0, 8 + len(body), len(aces), 0) + body
    return struct.pack("<BBHIIII", 1, 0, 0x8004, 0, 0, 0, 20) + acl


def dump(data):
    """The hex lines `ntfssecaudit -v` prints."""
    out = ["File /Windows/System32/ntdll.dll", "Windows descriptor :"]
    for i in range(0, len(data), 16):
        words = " ".join(data[j:j + 4].hex() for j in range(i, min(i + 16, len(data)), 4))
        out.append("    %06x  %s" % (i, words))
    return "\n".join(out + ["Computed hash : 0x1234", "    Owner SID"])


def check_parsing():
    sd = descriptor((SYSTEM, FULL), (APP_PACKAGES, READ_EXEC))
    assert n.parse_hexdump(dump(sd)) == sd
    assert n.parse_hexdump("no descriptor here") == b""
    assert n.parse_dacl(sd) == [(0, 0, FULL, SYSTEM), (0, 0, READ_EXEC, APP_PACKAGES)]


def check_rules():
    good = descriptor((SYSTEM, FULL), (APP_PACKAGES, READ_EXEC))
    broken = descriptor((EVERYONE, FULL))                        # what the tar copy produced
    inherit_only = descriptor((SYSTEM, FULL), (APP_PACKAGES, READ_EXEC, 0x08))
    assert n.permission_problems("/Windows/System32/ntdll.dll", good) == []
    assert len(n.permission_problems("/Windows/System32/ntdll.dll", broken)) == 2
    assert n.permission_problems("/Windows/System32/ntdll.dll", inherit_only)
    assert n.permission_problems("/Windows", good) == []
    assert n.permission_problems("/Windows", broken)
    assert n.permission_problems("/Windows", b"")                # unreadable is a failure


class FakePhone:
    """Runs the device commands locally."""
    def __init__(self):
        self.procs, self.syncs = 0, 0

    def stream_in(self, cmd):
        self.procs += 1
        return subprocess.Popen(["sh", "-c", cmd], stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    def su(self, cmd, check=True, mutating=False):
        if cmd == "sync":
            self.syncs += 1
            return ""
        if cmd.startswith("sha256sum "):
            f = cmd.split()[1]
            return "%s  %s" % (hashlib.sha256(Path(f).read_bytes()).hexdigest(), f)
        return subprocess.run(["sh", "-c", cmd], stdout=subprocess.PIPE, check=check).stdout.decode()


def check_upload_and_overlay():
    if sys.platform == "win32":
        print("upload test skipped (needs a POSIX shell)")
        return
    with tempfile.TemporaryDirectory() as t:
        src, dst = Path(t, "install.wim"), Path(t, "remote.wim")
        src.write_bytes(os.urandom(3_500_000))
        dst.write_bytes(b"stale data from an earlier run")
        ph = FakePhone()
        n.send_file(ph, src, str(dst), lambda: 1_000_000)
        assert dst.read_bytes() == src.read_bytes()
        assert ph.procs == 4 and ph.syncs == 4, (ph.procs, ph.syncs)

        class Corrupting(FakePhone):
            def su(self, cmd, check=True, mutating=False):
                return "0" * 64 if cmd.startswith("sha256sum") else super().su(cmd, check, mutating)
        try:
            n.send_file(Corrupting(), src, str(dst), lambda: 1_000_000)
            raise AssertionError("a corrupted upload was accepted")
        except n.ImageError:
            pass

        over, win = Path(t, "overlay"), Path(t, "win")
        (over / "Windows" / "Panther").mkdir(parents=True)
        (over / "Windows" / "Panther" / "unattend.xml").write_text("<x/>")
        (over / "Drivers" / "a b").mkdir(parents=True)
        (over / "Drivers" / "a b" / "d $1.inf").write_text("inf")
        win.mkdir()
        n.copy_overlay(FakePhone(), str(over), str(win))
        assert (win / "Windows" / "Panther" / "unattend.xml").read_text() == "<x/>"
        assert (win / "Drivers" / "a b" / "d $1.inf").read_text() == "inf"


check_parsing()
check_rules()
check_upload_and_overlay()
print("ntfs OK")
