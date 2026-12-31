"""Times several versions in turns on one core and prints a table.
usage: turns.py <rounds> <folder of pictures> <python with Pillow> <python with pillow-allsimd> [another checkout, built, to show as "before", which uses AVX-512 where there is any]
MORE=1 adds the cases of other.py.
Taking turns spreads a slow spell of the machine over all of them. The figure is the best round of each version."""
import json
import os
import platform
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))
rounds, folder, pillow, allsimd = int(sys.argv[1]), *sys.argv[2:5]
VERSIONS = {"BloodPill": ("bloodpill", pillow, {}), "Pillow": ("pillow", pillow, {}), "pillow-allsimd": ("pillow", allsimd, {}), "allsimd, exact": ("allsimd-exact", allsimd, {})}
cpu = subprocess.run("lscpu", capture_output=True, text=True).stdout
model = " ".join(next((v.split(":")[1] for v in cpu.splitlines() if v.startswith(k)), "").strip() for k in ("Vendor ID", "Model name"))
if "avx512_vnni" in cpu:
    VERSIONS = {"BloodPill": ("bloodpill", pillow, {"BLOODPILL_NO_AVX512": "1"}), "with AVX-512": ("bloodpill", pillow, {}), **dict(list(VERSIONS.items())[1:])}
if len(sys.argv) > 5:
    VERSIONS = {"before": ("bloodpill", pillow, {"BLOODPILL_FROM": os.path.abspath(sys.argv[5])}), **VERSIONS}
SCRIPTS = [("agents.py", [], 0), ("timing.py", ["whole job"], 1)] + ([("other.py", [], 2)] if os.environ.get("MORE") else [])
best = {}
order = list(VERSIONS)
for r in range(rounds):
    for v in order:
        kind, python, env = VERSIONS[v]
        for script, more, _ in SCRIPTS:
            p = subprocess.run([python, "-P", os.path.join(here, script), kind, folder, *more], capture_output=True, text=True, env={**os.environ, **env})
            if p.returncode:
                sys.exit(f"{v}: {p.stderr[-2000:]}")
            for k, t in json.loads(p.stdout[p.stdout.rindex("{"):]).items():
                best.setdefault(k, {}).setdefault(v, []).append(t)
    order = order[1:] + order[:1]
show = lambda t: f"{t:.3f}" if t < .1 else f"{t:.2f}" if t < 10 else f"{t:.1f}"
print(f"### Milliseconds per picture on {model} ({platform.machine()})\n")
print(f"Best of {rounds} short round{'s' * (rounds > 1)} on made-up screenshots, on a shared machine. A first look, not figures to quote.\n")
print("| |", " | ".join(VERSIONS), "|\n|" + "---|" * (len(VERSIONS) + 1))
count = {v: [0, 0, 0] for v in VERSIONS if v not in ("BloodPill", "with AVX-512", "before")}
for k, row in best.items():
    row = {v: min(t) for v, t in row.items()}
    print(f"| {k} |", " | ".join(show(row[v]) for v in VERSIONS), "|")
    mine = row.get("with AVX-512", row["BloodPill"])
    for v in count:
        count[v][0 if mine < row[v] / 1.1 else 2 if mine > row[v] * 1.1 else 1] += 1
print()
for v, (a, b, c) in count.items():
    print(f"- Against {v}: faster in {a}, ties in {b}, slower in {c}. A tie is within 10%.")
