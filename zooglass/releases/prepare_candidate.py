#!/usr/bin/env python3
"""Explicit two-clean-build preparation; never signs, uploads, tags or publishes."""
import argparse
from pathlib import Path
import tempfile

from candidate import assemble, common_version
from distribution import assemble as assemble_distribution
from prepare_release import build_one, toolchain
from release import git, source_identity


def build_properties(version, commit, timestamp):
    return [f'-Drevision={common_version(version)}', f'-Dzooglass.sourceCommit={commit}',
            f'-Dproject.build.outputTimestamp={timestamp}']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seed', type=Path)
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    version = common_version(args.version)
    identity, tools = source_identity(), toolchain()
    properties = build_properties(version, identity['commit'], git('show', '-s', '--format=%ct', 'HEAD'))
    output = args.output.resolve()
    if output.exists():
        raise ValueError('Preparation output already exists')
    seed = args.seed.resolve(strict=True) if args.seed else None
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='release-preparation-') as temporary:
        work = Path(temporary)
        result = work / 'result'
        result.mkdir()
        for name in ('first', 'second'):
            build_one(work / (name + '-checkout'), result / name, identity['commit'],
                      version, seed, args.offline, tools, build_properties=properties)
        if source_identity() != identity or toolchain() != tools:
            raise ValueError('Source or toolchain changed during preparation')
        assemble(result / 'first', result / 'second', result / 'combined')
        assemble_distribution(result / 'distribution', result / 'combined', result / 'first', result / 'second')
        result.rename(output)
    print(f'Prepared unsigned coordinated candidate in {output}; qualification and publication pending')


if __name__ == '__main__':
    main()
