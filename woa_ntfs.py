"""Put the Windows image on the device without losing its NTFS permissions.

`wimlib-imagex apply` onto the *unmounted* partition keeps security descriptors and owners; a
`tar` copy does not. This module uploads the WIM and checks the result."""
import hashlib
import re
import struct

EVERYONE = "S-1-1-0"
APP_PACKAGES = "S-1-15-2-1"          # ALL APPLICATION PACKAGES; Start, search and taskbar need it
FILE_ALL_ACCESS = 0x1F01FF
FILE_READ_EXECUTE = 0x21             # FILE_READ_DATA | FILE_EXECUTE
GENERIC_ALL = 0x10000000
GENERIC_READ_EXECUTE = 0xA0000000
INHERIT_ONLY = 0x08
ACCESS_ALLOWED, ACCESS_DENIED = 0, 1
BLOCK = 1024 * 1024
# ntfs-3g only gives new files their parent folder's permissions when it has a user mapping, and
# `inherit` stops it building one itself, so without this line they get Everyone full control
USER_MAPPING = "::S-1-5-21-3141592653-589793238-462643383-10000"

# files every sandboxed app loads, and folders that must not be writable by everyone
APP_FILES = ("/Windows/System32/ntdll.dll", "/Windows/System32/combase.dll",
             "/Windows/System32/Windows.UI.Xaml.dll")
PROTECTED = ("/Windows",)


class ImageError(Exception):
    pass


def send_file(ph, local, remote, chunk_size, progress=None):
    """Copy a large file to the device in bounded chunks (one long stream makes `adbd` queue the
    whole file in RAM and crash the device), then compare SHA-256."""
    ph.su("rm -f %s" % remote)
    sent, digest = 0, hashlib.sha256()
    with open(local, "rb") as f:
        block = f.read(BLOCK)
        while block:
            left = chunk_size()
            proc = ph.stream_in("cat >> %s" % remote)
            try:
                while block and left > 0:
                    proc.stdin.write(block)
                    digest.update(block)
                    sent += len(block)
                    left -= len(block)
                    if progress:
                        progress(sent)
                    block = f.read(BLOCK)
                proc.stdin.close()
            except BrokenPipeError:
                pass                     # the exit status below says why
            err = proc.stderr.read().decode(errors="replace")
            if proc.wait() != 0:
                raise ImageError("copying the image to the device failed: " + err)
            ph.su("sync", check=False)
    got = ph.su("sha256sum %s" % remote, check=False).split()
    if not got or got[0] != digest.hexdigest():
        raise ImageError("the image on the device does not match the one on this computer "
                         "(SHA-256 differs); run the installer again")


def parse_hexdump(text):
    """The security descriptor bytes from the first hex dump in `ntfssecaudit -v` output."""
    data = b""
    for line in text.splitlines():
        m = re.match(r"\s*([0-9a-f]{6})((?:\s+[0-9a-f]{2,8})+)\s*$", line)
        if m and int(m.group(1), 16) == len(data):
            data += bytes.fromhex("".join(m.group(2).split()))
        elif data:
            break
    return data


def _sid(sd, off):
    count = sd[off + 1]
    subs = struct.unpack_from("<%dI" % count, sd, off + 8)
    authority = int.from_bytes(sd[off + 2:off + 8], "big")
    return "-".join(["S", str(sd[off]), str(authority)] + [str(s) for s in subs])


def parse_dacl(sd):
    """[(ace type, ace flags, access mask, sid)] of a self-relative security descriptor,
    or None if it has no DACL (which grants everyone everything)."""
    off = struct.unpack_from("<I", sd, 16)[0]
    if not off:
        return None
    count = struct.unpack_from("<H", sd, off + 4)[0]
    pos, aces = off + 8, []
    for _ in range(count):
        kind, flags, size, mask = struct.unpack_from("<BBHI", sd, pos)
        if kind in (ACCESS_ALLOWED, ACCESS_DENIED):      # mask, then SID
            aces.append((kind, flags, mask, _sid(sd, pos + 8)))
        pos += size
    return aces


def _is_full(mask):
    return bool(mask & GENERIC_ALL) or mask & FILE_ALL_ACCESS == FILE_ALL_ACCESS


def _can_run(mask):
    return (mask & FILE_READ_EXECUTE == FILE_READ_EXECUTE
            or mask & GENERIC_READ_EXECUTE == GENERIC_READ_EXECUTE or bool(mask & GENERIC_ALL))


def permission_problems(path, sd):
    try:
        aces = parse_dacl(sd)
    except (struct.error, IndexError):
        return ["%s: could not read its permissions" % path]
    if aces is None:
        return ["%s: has no access list, so anyone can change it" % path]
    allowed = [a for a in aces if a[0] == ACCESS_ALLOWED]
    problems = []
    if any(who == EVERYONE and _is_full(mask) for _, _, mask, who in allowed):
        problems.append("%s: Everyone has full control" % path)
    if path in APP_FILES and not any(
            who == APP_PACKAGES and not flags & INHERIT_ONLY and _can_run(mask)
            for _, flags, mask, who in allowed):
        problems.append("%s: ALL APPLICATION PACKAGES cannot run it" % path)
    return problems


def check_permissions(ph, tool, dev, extra=()):
    """Read descriptors from the unmounted partition and fail unless they look like Windows'."""
    problems = []
    for path in APP_FILES + PROTECTED + tuple(extra):
        out = ph.su('%s -v %s "%s" 2>&1' % (tool, dev, path), check=False)
        problems += permission_problems(path, parse_hexdump(out))
    if problems:
        raise ImageError("Windows file permissions are wrong:\n  " + "\n  ".join(problems))


def assert_unmounted(ph, dev):
    real = ph.su("readlink -f %s" % dev, check=False) or dev
    for line in ph.su("cat /proc/mounts", check=False).splitlines():
        if line.split(" ", 1)[0] in (dev, real):
            raise ImageError("%s is still mounted; unmount it and run the installer again" % dev)


def setup_mount_options(ph, mapping_file):
    """Write the user mapping and return the ntfs-3g options for adding files to the image."""
    ph.su("echo %s > %s" % (USER_MAPPING, mapping_file), mutating=True)
    return "inherit,usermapping=" + mapping_file


def copy_overlay(ph, src_dir, win_mp):
    """Copy our own files (unattend.xml, drivers) onto the mounted image. Plain `mkdir` + `cat`,
    so existing Windows folders keep their permissions."""
    ph.su('cd %s && find . -type f | while read -r f; do mkdir -p "%s/${f%%/*}" && '
          'cat "$f" > "%s/$f" || exit 1; done' % (src_dir, win_mp, win_mp), mutating=True)
