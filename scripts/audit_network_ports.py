"""Audit original APK port rules without changing or enforcing them."""
import collections
import ipaddress
import pathlib
import re
import sys
import zipfile

archive = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "Resources/AdGuard-Original-APK-Resources.zip")
with zipfile.ZipFile(archive) as z:
    names = [n for n in z.namelist() if pathlib.PurePosixPath(n).name == "filter_15.txt"]
    if len(names) != 1:
        raise SystemExit(f"Expected exactly one filter_15.txt, found {len(names)}")
    lines = z.read(names[0]).decode("utf-8-sig").splitlines()
ports = collections.Counter()
addresses = collections.Counter()
unsupported = []
for line in lines:
    line = line.strip()
    if not line.endswith("$network"):
        continue
    match = re.fullmatch(r"\*:([0-9]+)\$network", line)
    if match and 1 <= int(match[1]) <= 65535:
        ports[int(match[1])] += 1
    else:
        try:
            if not line.startswith('*:'):
                raise ValueError('unknown prefix')
            address = ipaddress.IPv4Address(line[2:-len('$network')])
            addresses[str(address)] += 1
        except ValueError:
            unsupported.append(line)
print("Numeric port rules:", sum(ports.values()))
print("Unique ports:", len(ports))
print("Duplicate rules:", sum(ports.values()) - len(ports))
print("IPv4 address rules:", sum(addresses.values()))
print("Unique IPv4 addresses:", len(addresses))
print("Unsupported rules:", len(unsupported))
print("Common service ports present:", sorted(set(ports) & {22, 53, 80, 123, 443, 853, 993, 5223}))
for line in unsupported:
    print("Unsupported:", repr(line))
