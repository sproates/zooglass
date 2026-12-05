#!/bin/sh
# Prepare client + adapter in one reactor; never install or build the ZooGlass service.
set -eu
cd "$(dirname "$0")"
../../zooglass/mvnw -B -f preparation/pom.xml clean package org.apache.maven.plugins:maven-dependency-plugin:3.9.0:copy-dependencies -DskipTests -DincludeScope=runtime -DoutputDirectory=target/dependency
cmp ../../clients/java/target/zooglass-publication-client-0.1.0-SNAPSHOT.jar target/dependency/zooglass-publication-client-0.1.0-SNAPSHOT.jar
cmp ../storage/target/zooglass-adapter-storage-0.1.0-SNAPSHOT.jar target/dependency/zooglass-adapter-storage-0.1.0-SNAPSHOT.jar
python3 ../../clients/java/artifacts.py --record
python3 ../storage/artifacts.py --record
python3 artifacts.py --record
