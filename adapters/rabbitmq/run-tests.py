#!/usr/bin/env python3
"""Verify prepared RabbitMQ foundation classes; never compile or download."""
import os
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
subprocess.run([sys.executable, str(root / 'artifacts.py'), '--check'], check=True, timeout=15)
classpath = os.pathsep.join(str(root / part) for part in
                           ('target/test-classes', 'target/classes', 'target/dependency/*'))
for test in ['FoundationTest', 'AdmissionContractTest', 'DeliverySessionTest']:
    subprocess.run(['java', '--enable-native-access=ALL-UNNAMED', '-Xmx128m', '-cp', classpath,
                    'io.zooglass.rabbitmq.' + test], check=True, timeout=60)
