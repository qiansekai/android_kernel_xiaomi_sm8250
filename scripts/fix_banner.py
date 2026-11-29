#!/usr/bin/env python3
"""Replace build-identity strings in kernel Image with stock MIUI values.

/proc/version and dmesg expose the build environment through:

  1. linux_banner: "Linux version <release> (<host>) (<compiler>) <version>"
     - release carries the upstream branch tag (cip13x-st2x-aptusitu) and the
       git hash; host carries the CI runner hostname.
  2. Compiler identity strings ("ZyC clang ...", "LLD 15.0.7").
  3. A bare git hash "<hash>-dirty" appended by scripts/setlocalversion.

This script rewrites all three. Padding is done with spaces, never NUL, so a
replacement can never split the banner string mid-way (the previous version
padded with NUL and truncated the banner to its first fragment).
"""
import sys
import os
import re

IMAGE_PATH = sys.argv[1] if len(sys.argv) > 1 else 'out/arch/arm64/boot/Image'

if not os.path.exists(IMAGE_PATH):
    print(f'Image not found: {IMAGE_PATH}')
    sys.exit(1)

with open(IMAGE_PATH, 'rb') as f:
    data = bytearray(f.read())

# Stock MIUI values for alioth (Redmi K40, V14.0.7.0.TKHCNXM).
# Taken verbatim from the stock boot image (images/bootbak.img) used by the
# KRT K40 workspace; length 236 bytes, keep it byte-identical.
STOCK_BANNER = (
    b'Linux version 4.19.157-perf-gf8cdf943b2b3 '
    b'(builder@pangu-build-component-vendor-96687-7t4pv-tshlp-g02mt) '
    b'(clang version 10.0.7 for Android NDK, GNU ld (binutils-2.27-bd24d23f) 2.27.0.20170315) '
    b'#1 SMP PREEMPT Wed Jun 7 08:25:17 UTC 2023\n'
)

patched = 0


def replace_in_banner(data, old, new):
    """Replace inside the linux_banner string only, padding with spaces."""
    global patched
    start = data.find(b'Linux version ')
    if start < 0:
        return
    end = data.find(b'\x00', start)
    if end < 0:
        return
    region = bytes(data[start:end])
    if old not in region:
        return
    count = region.count(old)
    new_padded = new + b' ' * (len(old) - len(new))
    for _ in range(count):
        idx = data.find(old, start, end)
        if idx < 0:
            break
        data[idx:idx + len(old)] = new_padded
        print(f'  Banner: "{old.decode()}" -> "{new.decode()}" at offset {idx}')
        patched += 1


# 1) Neutralize compiler identity inside the banner first (space padded).
for old, new in [
    (b'ZyC clang version 15.0.7', b'clang version 10.0.7'),
    (b'ZyC clang', b'clang'),
    (b'LLD 15.0.7', b'LLD 10.0.1'),
]:
    replace_in_banner(data, old, new)

# 2) Replace the whole banner with the stock string.
start = data.find(b'Linux version ')
if start >= 0:
    end = data.find(b'\x00', start)
    if end < 0:
        print('  WARNING: unterminated banner')
    else:
        old_len = end - start
        if len(STOCK_BANNER) <= old_len:
            data[start:start + len(STOCK_BANNER)] = STOCK_BANNER
            data[start + len(STOCK_BANNER):end] = b'\x00' * (old_len - len(STOCK_BANNER))
            print(f'  Banner replaced ({old_len} -> {len(STOCK_BANNER)} bytes) at offset {start}')
            patched += 1
        else:
            print(f'  WARNING: stock banner ({len(STOCK_BANNER)}B) longer than original '
                  f'({old_len}B), banner not replaced')

# 3) Compiler identity strings outside the banner (space padded, same length).
for old, new in [
    (b'ZyC clang version 15.0.7', b'clang version 10.0.7'),
    (b'ZyC clang', b'clang'),
    (b'LLD 15.0.7', b'LLD 10.0.1'),
]:
    pos = 0
    while True:
        idx = data.find(old, pos)
        if idx < 0:
            break
        data[idx:idx + len(old)] = new + b' ' * (len(old) - len(new))
        print(f'  Patched "{old.decode()}" -> "{new.decode()}" at offset {idx}')
        patched += 1
        pos = idx + len(old)

# 4) linux_proc_banner: "%s version %s (<by>@<host>) (<compiler>) %s".
# /proc/version is formatted from this string, and the build host plus the
# compiler version are baked in at compile time (LINUX_COMPILE_BY/HOST and
# LINUX_COMPILER), so patching linux_banner alone leaves them exposed.
PROC_BANNER_OLD = b'%s version %s ('
PROC_BANNER_NEW = (b'%s version %s (builder@pangu-build) '
                   b'(clang version 10.0.7 for Android NDK) %s')

start = data.find(PROC_BANNER_OLD)
if start >= 0:
    end = data.find(b'\x00', start)
    old_len = end - start
    if len(PROC_BANNER_NEW) <= old_len:
        data[start:start + len(PROC_BANNER_NEW)] = PROC_BANNER_NEW
        data[start + len(PROC_BANNER_NEW):end] = b'\x00' * (old_len - len(PROC_BANNER_NEW))
        print(f'  proc_banner replaced ({old_len} -> {len(PROC_BANNER_NEW)} bytes) at offset {start}')
        patched += 1
    else:
        print(f'  WARNING: proc_banner replacement ({len(PROC_BANNER_NEW)}B) longer than '
              f'original ({old_len}B), skipped')
else:
    print('  WARNING: linux_proc_banner not found')

# 5) UTS_RELEASE / vermagic: "4.19.325-cipXXX-stXX-aptusitu-perf-g<hash>".
# KernelSU prints this verbatim ("Initialized on: ...") and the module loader
# compares it against each module's vermagic. Rewrite it to the stock release.
# The vermagic entry is followed by " SMP preempt mod_unload ..." in the SAME
# string, so that one must be space padded; the standalone copies are NUL padded.
UTS_PAT = re.compile(rb'4\.19\.325-cip\d+-st\d+-aptusitu-perf-g[0-9a-f]+')
STOCK_RELEASE = b'4.19.157-perf-gf8cdf943b2b3'

for m in reversed(list(UTS_PAT.finditer(bytes(data)))):
    s, e = m.span()
    is_vermagic = bytes(data[e:e + 4]) == b' SMP'
    pad = b' ' if is_vermagic else b'\x00'
    data[s:s + len(STOCK_RELEASE)] = STOCK_RELEASE
    data[s + len(STOCK_RELEASE):e] = pad * (e - s - len(STOCK_RELEASE))
    print(f'  UTS_RELEASE at offset {s}: {e - s} -> {len(STOCK_RELEASE)} bytes'
          f'{" (vermagic, space padded)" if is_vermagic else ""}')
    patched += 1

if patched > 0:
    with open(IMAGE_PATH, 'wb') as f:
        f.write(data)
    print(f'Banner patched ({patched} replacements)')
else:
    print('No patterns found, skipping')
