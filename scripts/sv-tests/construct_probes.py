"""Measure constructs that the general sv-tests corpus may not exercise."""

import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def measure_constructs(formatter="verihogg-format"):
    fixtures = Path(__file__).with_name("construct_probes.json").read_bytes()
    suite = hashlib.sha256(Path(__file__).read_bytes() + fixtures).hexdigest()
    results = {}
    with TemporaryDirectory() as directory:
        source = Path(directory) / "probe.sv"
        for name, unformatted, expected in json.loads(fixtures):
            source.write_text(unformatted, encoding="utf-8")
            run = subprocess.run(
                [formatter, "--inplace", str(source)], capture_output=True, text=True, timeout=30
            )
            clean = f"verihogg-format: {source} written." in run.stderr.splitlines()
            formatted = source.read_text(encoding="utf-8")
            results[name] = (
                run.returncode == 0 and clean and formatted != unformatted
                and all(fragment in formatted for fragment in expected)
            )
    return {"suite": suite, "results": results}
