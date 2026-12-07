#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends python3-pip python3-venv curl ca-certificates
python3 -m venv /lakehouse/venv
/lakehouse/venv/bin/pip install --no-cache-dir -r /setup/requirements.txt
mkdir -p /lakehouse/jars /lakehouse/project /lakehouse/logs /lakehouse/results
curl -fL --retry 3 https://repo.maven.apache.org/maven2/org/apache/iceberg/iceberg-spark-runtime-3.5_2.12/1.10.0/iceberg-spark-runtime-3.5_2.12-1.10.0.jar -o /lakehouse/jars/iceberg.jar
curl -fL --retry 3 https://repo.maven.apache.org/maven2/org/xerial/sqlite-jdbc/3.45.3.0/sqlite-jdbc-3.45.3.0.jar -o /lakehouse/jars/sqlite.jar
touch /lakehouse/setup-ready
echo 'LAKEHOUSE ENVIRONMENT READY'
sleep infinity
