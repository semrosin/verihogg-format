#!/usr/bin/env bash
# Run from the root of the pinned sv-tests checkout.
set -euo pipefail

generators_dir=${1:?Pass the directory containing the two report generators}
: "${FORMATTER_SHA:?Set FORMATTER_SHA to the tested formatter commit}"
: "${FORMATTER_REPOSITORY:?Set FORMATTER_REPOSITORY to owner/repository}"
formatter_dir="$GITHUB_WORKSPACE/formatter"
snapshot="${RUNNER_TEMP:-out}/formatter-history-snapshot.json"

command -v verihogg-format
command -v slang-driver
slang-driver --version

# The runner embeds its URL into every test log. Its default is the gitlink
# recorded by sv-tests, not necessarily the formatter binary being tested.
python3 - <<'PY'
import os
from pathlib import Path
import sys
import tempfile

runner = Path('tools/runners/VerihoggFormat.py')
source = runner.read_text(encoding='utf-8')
old = 'self.url = f"https://github.com/verihogg/verihogg-format/tree/{self.get_commit()}"'
new = 'self.url = "https://github.com/{}/tree/{}".format(os.environ["FORMATTER_REPOSITORY"], os.environ["FORMATTER_SHA"])'
if source.count(old) != 1:
    raise SystemExit('Unexpected VerihoggFormat runner URL; review the pinned runner')
source = source.replace(old, new)
# The formatter lexes each file directly and does not accept -I or -D.
# Keep include paths and defines for the separate Slang CST comparison.
old_args = '''        fmt_cmd += include_args(formatted_dir)
        fmt_cmd += [f"-D{d}" for d in params['defines']]
'''
if source.count(old_args) != 1:
    raise SystemExit('Unexpected VerihoggFormat arguments; review the pinned runner')
source = source.replace(old_args, '')
# Newer formatter versions print an aggregated summary instead of individual
# Warning lines. Keep both formats so warning statuses remain meaningful.
old_warnings = '''        warning_count = len(re.findall(r"^Warning(?: in\\b|:)", fmt_log,
                                       re.MULTILINE))'''
new_warnings = '''        warning_count = len(re.findall(r"^Warning(?: in\\b|:)", fmt_log,
                                       re.MULTILINE))
        if "The formatter does not support these constructs yet" in fmt_log:
            warning_count += sum(int(count) for count in re.findall(
                r"^  - .+?\\s{2,}(\\d+) occurrences?,\\s+first at ",
                fmt_log, re.MULTILINE))'''
if source.count(old_warnings) != 1:
    raise SystemExit('Unexpected VerihoggFormat warning handling; review the pinned runner')
runner.write_text(source.replace(old_warnings, new_warnings), encoding='utf-8')

# A successful exit code alone is insufficient: the CLI can return zero when
# rejecting arguments. Exercise the real runner and verify changed output.
sys.path.insert(0, str(Path('tools').resolve()))
from runners.VerihoggFormat import VerihoggFormat

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    test_input = root / 'input.sv'
    test_input.write_text('module m; initial assert (1); endmodule\n')
    check_runner = VerihoggFormat()
    repository, sha = os.environ['FORMATTER_REPOSITORY'], os.environ['FORMATTER_SHA']
    if check_runner.url != f'https://github.com/{repository}/tree/{sha}':
        raise SystemExit(f'Runner labels the report with the wrong formatter: {check_runner.url}')
    params = {
        'files': [str(test_input)], 'incdirs': [str(root)], 'defines': ['TEST=1'],
        'timeout': '30',
    }
    log, code = check_runner.run(str(root / 'work'), params)[:2]
    if code != 0 or check_runner.warning_count == 0:
        raise SystemExit(f'Runner did not format and compare a warning test:\n{log}')
    formatted = root / 'work' / 'formatted' / test_input.name
    if not formatted.is_file() or formatted.read_text() == test_input.read_text():
        raise SystemExit('Formatter did not modify the test input')
    print('Formatter runner smoke test passed')
PY
make info

# Match the sv-tests CI order; fusesoc and black-parrot use more resources.
generators=$(make list-generators)
for generator in $generators; do
  case "$generator" in
    fusesoc|black-parrot) continue ;;
  esac
  make "generate-$generator"
  make
done
for generator in $generators; do
  case "$generator" in
    fusesoc|black-parrot)
      make "generate-$generator"
      make
      ;;
  esac
done

test -s out/logs/VerihoggFormat/version
test -s out/logs/VerihoggFormat/url
make report

test -n "$(find out/report/results/verihoggformat -name '*.config.js' -print -quit)"
test -d out/report/logs
test -d out/report/tests
python3 "$formatter_dir/scripts/sv-tests/prepare-report.py" out/report \
    "$generators_dir" "$formatter_dir" "$snapshot"
