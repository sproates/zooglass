#!/bin/sh
# Explicit preparation only. The probe runner never compiles or downloads artifacts.
set -eu
if [ "$#" -ne 1 ]; then echo 'Usage: prepare.sh ABSOLUTE_OUTPUT_DIRECTORY' >&2; exit 2; fi
case "$1" in /*) ;; *) echo 'Output directory must be absolute' >&2; exit 2;; esac
output=$1
mkdir "$output"
mkdir "$output/lib" "$output/classes"
image='apache/kafka@sha256:9516fb7634bad307d17c33b589fde9023003b0cb761374f500002b980a3149b9'
container=$(docker create --pull=never --label zooglass.task=kafka-client-qualification "$image")
trap 'docker rm -v "$container" >/dev/null' EXIT
for jar in kafka-clients-4.2.0.jar slf4j-api-1.7.36.jar lz4-java-1.10.1.jar snappy-java-1.1.10.7.jar zstd-jni-1.5.6-10.jar; do
    docker cp "$container:/opt/kafka/libs/$jar" "$output/lib/$jar"
done
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
(cd "$output" && javac -cp 'lib/*' -d classes "$source_dir/ClientProbe.java")
printf '%s\n' "$image" > "$output/broker-image.txt"
python3 - "$source_dir/ClientProbe.java" "$output" <<'PY'
import hashlib, json, pathlib, sys
source, root = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
manifest = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob('*')) if p.is_file()}
manifest['sourceSha256'] = hashlib.sha256(source.read_bytes()).hexdigest()
(root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
PY
