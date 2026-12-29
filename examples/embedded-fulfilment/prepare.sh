#!/bin/sh
set -eu
cd "$(dirname "$0")"
lib=../../zooglass/embedded/target/proof/lib
test -d "$lib" || { echo 'Prepare the embedded proof first (see README.md).' >&2; exit 1; }
mkdir -p target/classes target/test-classes
javac --release 25 -proc:none -cp "$lib/*" -d target/classes src/main/java/example/*.java
javac --release 25 -proc:none -cp "target/classes:$lib/*" -d target/test-classes src/test/java/example/*.java
