#!/usr/bin/env python3
"""Generate site pages and a history snapshot from a completed sv-tests run."""

import argparse
from datetime import datetime, timezone
import hashlib
import html
import os
from pathlib import Path
import shutil
import subprocess
import sys

from construct_probes import measure_constructs
from history import make_snapshot, write_json


def write_snapshot(tests, unsupported, formatter, snapshot):
    sha = os.environ['FORMATTER_SHA']
    subject, date = subprocess.check_output(
        ['git', '-C', formatter, 'show', '-s', '--format=%s%n%cI', sha], text=True
    ).splitlines()
    config = {
        'sv_tests': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
        'slang': subprocess.check_output(['slang-driver', '--version'], text=True).strip(),
        'diagnostics': hashlib.sha256(unsupported.read_bytes()).hexdigest(),
    }
    current = make_snapshot(tests, sha, subject, date, config)
    current['construct_probes'] = measure_constructs()
    write_json(snapshot, current)
    return config


def generate_compact_report(root, generators, tests, render_page):
    if any(test.status == 'warning' for test in tests):
        subprocess.run(
            [sys.executable, str(generators / 'sv_tests_warning_constructs.py'),
             '--report', str(root)],
            check=True,
        )
    else:
        output = root / 'constructs.html'
        output.write_text(render_page({}, root, output), encoding='utf-8')
        print('Report: no warning constructs')


def generate_construct_reports(root, generators, formatter, snapshot):
    sys.path.insert(0, str(generators))
    from sv_tests_unsupported_report import load_tests
    from sv_tests_warning_constructs import render_page

    unsupported = generators / 'sv_tests_unsupported_report.py'
    subprocess.run([sys.executable, str(unsupported), '--report', str(root)], check=True)
    tests = load_tests(root)
    if not tests:
        raise SystemExit('No VerihoggFormat tests in report')

    config = write_snapshot(tests, unsupported, formatter, snapshot)
    generate_compact_report(root, generators, tests, render_page)
    return config


def add_report_metadata(page, config):
    if not all(tag in page for tag in ('<head>', '<body>', '</body>')):
        raise SystemExit('Cannot add navigation to the sv-tests report')
    repository = html.escape(os.environ['FORMATTER_REPOSITORY'], quote=True)
    sha = html.escape(os.environ['FORMATTER_SHA'], quote=True)
    sv_tests_sha = html.escape(config['sv_tests'])
    slang_version = html.escape(config['slang'])
    generated = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
    links = (
        '<p style="padding: 1em">'
        '<a href="index.html">All reports</a> · '
        f'<a href="https://github.com/{repository}/commit/{sha}">Formatter {sha}</a><br>'
        f'sv-tests {sv_tests_sha} · {slang_version} · {generated}'
        '</p>\n'
    )
    header = (
        '<header class="report-header"><p class="report-brand">'
        '<a class="report-back" href="index.html" aria-label="Back to reports"></a>'
        '<a href="index.html">verihogg <span>/ reports</span></a></p></header>\n'
    )
    return (page.replace('<head>', '<head>\n<link rel="stylesheet" href="sv-tests-reports.css">', 1)
            .replace('<body>', '<body>\n' + header, 1)
            .replace('</body>', links + '</body>', 1))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path, help='Generated report directory')
    parser.add_argument('generators', type=Path, help='Directory containing the report generators')
    parser.add_argument('formatter', type=Path, help='Formatter checkout')
    parser.add_argument('snapshot', type=Path, help='Output path for the current snapshot')
    args = parser.parse_args()
    root = args.report.resolve()
    index = root / 'index.html'
    table = root / 'report.html'
    if not index.is_file() or index.stat().st_size == 0:
        parser.error(f'Missing or empty sv-tests report: {index}')
    if table.exists():
        parser.error(f'Refusing to overwrite existing file: {table}')
    templates = Path(__file__).resolve().parent / 'templates'
    template = templates / 'home.html'
    stylesheet = templates / 'sv-tests-reports.css'
    for asset in (template, stylesheet):
        if not asset.is_file():
            parser.error(f'Missing landing page asset: {asset}')

    config = generate_construct_reports(root, args.generators.resolve(), args.formatter, args.snapshot)
    report_page = add_report_metadata(index.read_text(encoding='utf-8'), config)
    updated_reports = {}
    stylesheet_link = f'<link rel="stylesheet" href="{stylesheet.name}">\n'
    for name, parent, label in (
        ('constructs.html', 'unsupported.html', 'Back to full report'),
        ('unsupported.html', 'history.html', 'Back to support history'),
    ):
        path = root / name
        head, style, rest = path.read_text(encoding='utf-8').partition('<style>')
        brand = '<p class="report-brand">'
        if not style or rest.count(brand) != 1:
            parser.error(f'Missing report styles or header in {path}')
        back = f'<a class="report-back" href="{parent}" aria-label="{label}"></a>'
        updated_reports[path] = head + stylesheet_link + style + rest.replace(brand, brand + back, 1)

    table.write_text(report_page, encoding='utf-8')
    shutil.copyfile(template, index)
    shutil.copyfile(stylesheet, root / stylesheet.name)
    for path, page in updated_reports.items():
        path.write_text(page, encoding='utf-8')


if __name__ == '__main__':
    main()
