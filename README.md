# woa-installer

One-command installer for **Windows on ARM + edk2-msm UEFI** on rooted Android devices, run from a **Windows or macOS** PC. It automates the manual dual-boot flow: back up the running boot slot, put Windows on the ESP + NTFS partitions, copy the boot slot into the other slot, run the UEFI installer zip against it, and boot it.

You supply a **Windows 11 ARM64 ISO** and, for your device, a **UEFI installer zip** (`*_UEFI.fd` + `BootShim.Dualboot.bin` + `update-binary`, the edk2-msm format). A UEFI installer is always required and nothing is built in: pass `--uefi-zip PATH`, or `--repo` with `owner/name` or a full github.com link to download that repository's latest `uefi-installer*.zip` (the wizard has a field for it that checks the release before you continue).

> The installer is device-agnostic, but the UEFI firmware is not: Windows only boots on a device if someone has ported edk2 to it. The installer refuses a zip whose target device name does not match the connected one (`--force-device` overrides).

> [!WARNING]
> **Known issue:** releases up to v0.1.17 do not preserve Windows file permissions. The Start menu, search and taskbar menus may not open, and any program can modify Windows system files. Avoid using these installs for sensitive accounts. A fix is in progress. **If you already installed with one of these versions, your Windows is affected.**

## Before you start

* Unlocked bootloader, Magisk root (grant the `adb shell` user superuser), USB debugging on.
* An **A/B** device (recommended): Android keeps running from the current slot and the UEFI goes in the other one. Non-A/B devices need `--allow-non-ab` and the UEFI replaces your only boot image.
* ESP and Windows partitions: auto-detected by label (`esp`, `win`, ...) or via `--esp-part` / `--win-part`. If they don't exist, run once with `--create-partitions` (see below).
* ~25 GB free on the PC for the extracted image.

PC requirements: Python 3.8+. macOS also needs `brew install wimlib`; on Windows `wimlib`, `adb` and `fastboot` are downloaded automatically (into `~/.woa-installer`).

## Use

**Guided GUI:** `python3 woa_gui.py` (macOS: double-click `install-macos.command`; Windows: `install-windows.bat`). A nine-step wizard (Welcome, Device, Files, Storage, Setup, Review, Pre-check, Install, Done) checks the device, validates your ISO and UEFI zip, explains what will be erased, and runs a read-only **pre-check** before the real install (if it finds a problem you see a warning and can only continue by ticking "install anyway"). Follows the system light/dark theme. Release downloads: `woa-installer-macos.dmg` (Apple Silicon) and `woa-installer-windows.exe`, both bundling Python and unsigned (macOS: right-click > Open the first time; Windows SmartScreen: More info > Run anyway); from source the GUI needs Tk (included with python.org Python).

**Command line**

macOS (`install-macos.command --cli` also works):

```bash
python3 woa_installer.py --iso ~/Downloads/Win11_ARM64.iso
```

Windows:

```bat
py -3 woa_installer.py --iso C:\Users\me\Downloads\Win11_ARM64.iso
```

Useful flags: `--uefi-zip PATH`, `--repo owner/name|github-link`, `--esp-part`, `--win-part`, `--allow-non-ab`, `--image-index N` (default: Pro), `--bcd PATH`, `--create-partitions`, `--esp-size`, `--win-size`, `--phone-tools`, `--pre-check` / `--dry-run` (verify everything, change nothing), `--skip-windows` (UEFI only), `--no-reboot`.

## Unattended first boot

By default the installer writes an `unattend.xml` into the Windows image so the first boot needs no network and shows no setup screens:

* creates a local administrator (`--user`, `--password`, default `user` / blank) and signs in automatically, straight to the desktop;
* skips the network, Microsoft-account, EULA and privacy screens (`BypassNRO`, `DisablePrivacyExperience`, `ProtectYourPC=3`, hidden online-account and wireless pages);
* turns off first-logon animation, consumer extras and automatic BitLocker device encryption;
* sets the device name, display language, region & format and time zone (`--hostname`, `--language`, `--locale`, `--timezone`). The display language must exist in the image; the wizard reads the image's editions and languages: an Edition picker (multi-version ISOs) and a Language picker, each disabled when the image offers only one choice. Region & format (dates, numbers, keyboard) is a separate picker, and the time zone is a list of Windows time zone names (the host's, when running on Windows).

`--drivers DIR` copies a folder of `.inf` drivers (e.g. WiFi) to `C:\Drivers` and installs them at first logon with `pnputil`. `--no-unattend` turns all of this off. The password is stored in plain text in the install files, so use a throwaway one. This is not yet verified on a real boot; `tests/test_unattend.py` checks the generated XML.

## Creating partitions

`--create-partitions` (sizes: `--esp-size 512M`, `--win-size 64G`) edits the GPT of the disk holding `userdata`:

* If there is enough free space after the last partition, it just adds `esp` and `win` there.
* Otherwise it shrinks `userdata` (it must be the last partition). **That erases all device data**, so you must type `WIPE DATA`. The installer then runs `fastboot erase userdata` + `erase metadata` and reboots; finish Android setup, re-enable USB debugging, make sure root works, and run the installer again.
* The old GPT is saved to `~/.woa-installer/backup/`, both copies are rewritten with valid CRCs, and the result is re-read and verified before rebooting. Always run the pre-check (`--pre-check`) first.

## NTFS and FAT on the device

Android has no NTFS-3G, so the installer pushes static aarch64 `mkntfs`, `ntfs-3g`, `ntfssecaudit`, `wimlib-imagex` and `mkfs.fat` if the device lacks them. They come from this repo's release asset `phone-tools-aarch64.tar.gz` (checksum-verified), built by `.github/workflows/phone-tools.yml` / `phone-tools/build.sh`, or from a folder via `--phone-tools DIR`. Both partitions are formatted fresh (NTFS quick-format with the device's sector size).

The Windows image (`install.wim` / `install.esd`, several GB) is copied to `/data/local/tmp` and applied by `wimlib-imagex` straight to the unmounted Windows partition, which keeps the NTFS permissions and owners. The installer then reads them back and stops if sandboxed apps cannot run system files or `Everyone` has full control, and deletes the copy. Android needs room for the image plus 1 GB.

## BCD (boot configuration)

A normal Windows install runs `bcdboot`, which builds `\EFI\Microsoft\Boot\BCD` from the `BCD-Template` inside the image. macOS cannot run `bcdboot`, so `woa_bcd.py` repeats its steps by editing the template registry hive directly: it removes the Setup-only entries, adds the Windows loader and resume entries (partition-independent "locate" devices, with the optimal settings from the main repo's *Optimal BCD Configuration*: testsigning, nointegritychecks, hypervisor/VSM off, ...) and points the boot manager at them. The device values are byte-identical to a BCD that boots Windows on a real device. The store is also marked as the *system store* (`Description\KeyName=BCD00000000`, `System=1`, `TreatAsSystem=1`) as `bcdboot` does. Without that mark Windows still boots, but its first-boot setup fails with "File is not system store" (0xC0000098) and reports that it "could not configure Windows to run on this computer's hardware". The result is checked by `woa_bcd.validate_bcd` during the pre-check, before anything is written, and independently with `hivex`. **It booted Windows to the desktop on a Redmi K40S / POCO F4 (`munch`).**

`--bcd FILE` (or the wizard's BCD picker) overrides it with your own hive, with a warning if it lacks what a boot needs. If the image has no template, the BCD already on the device's ESP is reused.

## What is verified

* **UEFI zip:** must contain `*_UEFI.fd`, `BootShim.Dualboot.bin` and the `update-binary`; its device name must match the connected device (`--force-device` overrides); its own script re-checks the device and must report success before slots are switched.
* **UEFI zip integrity:** SHA-256 is compared with `--sha256`, a `<zip>.sha256` file next to it, or the checksum published in the GitHub release (`<asset>.sha256`, `SHA256SUMS`, `checksums.txt`). A mismatch stops the install. With no checksum available it warns and prints the hash; `--require-checksum` turns that into an error. The wizard has an optional SHA-256 field and shows the state.
* **Windows image:** only ARM64 editions are offered (from the image's metadata), `--image-index` must be an ARM64 one, and the extracted `bootmgfw.efi` / `winload.efi` are checked to be ARM64 PE binaries, so an x64 ISO is rejected.

## Safety

* The running boot image is saved to `~/.woa-installer/backup/` (and `/sdcard`) before anything is touched, and the running slot is never modified.
* Wiping ESP/Windows requires typing `ERASE`.
* Slots are only switched if the UEFI installer reports success.
* Recover Android with `fastboot set_active <original slot> && fastboot reboot`.

## Status

Tested end to end, from the wizard, on one device: a Redmi K40S / POCO F4 (`munch`, 12 GB, Magisk root, 4096-byte sectors) with an ARM64 Windows 11 IoT Enterprise LTSC 2024 ISO. The install ran, Windows setup finished unattended, signed in automatically and reached the desktop. Other devices and images are untested, so run `--pre-check` first.

Things worth knowing:
* **Copy speed vs. memory:** the Windows image is copied in chunks (a quarter of the device's free memory, 32-512 MB), with a `sync` between them. One long stream lets `adbd` queue the whole copy in RAM, which crashed the test phone after about 9 GB.
* **Blue screen at shutdown:** on `munch`, Windows ends every restart and shutdown with `INTERNAL_POWER_ERROR` at the very last step. It is a firmware issue, not a failed install: hold the power button to restart and setup carries on.
* **Failed first boot:** if first-boot setup fails once, Windows records it and later boots keep failing ("restart the installation"). Patching that state did not recover; reinstalling does.

`tests/` check the GPT editor, unattend.xml, repo parsing, checksums, the chunked streaming, the WIM upload and permission check, and the BCD builder and validator (set `WOA_BCD_TEMPLATE` to the image's `BCD-Template` for the hive tests). Known limits: no Qualcomm driver injection is done, and split images (`install.swm`) are not supported.
