#!/bin/sh
# Explicit client preparation only. No ZooGlass service build or test execution.
set -eu
cd "$(dirname "$0")"
../../zooglass/mvnw -B -f pom.xml clean test-compile dependency:copy-dependencies -DincludeScope=runtime -DoutputDirectory=target/dependency
python3 artifacts.py --record
