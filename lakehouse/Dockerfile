FROM eclipse-temurin:17-jdk-jammy
ENV DEBIAN_FRONTEND=noninteractive SPARK_LOCAL_IP=127.0.0.1
RUN apt-get update -qq && apt-get install -y --no-install-recommends python3-pip python3-venv curl ca-certificates && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/venv
COPY requirements.txt /app/requirements.txt
RUN /opt/venv/bin/pip install --no-cache-dir -r /app/requirements.txt
RUN mkdir -p /opt/jars && curl -fL --retry 3 https://repo.maven.apache.org/maven2/org/apache/iceberg/iceberg-spark-runtime-3.5_2.12/1.10.0/iceberg-spark-runtime-3.5_2.12-1.10.0.jar -o /opt/jars/iceberg.jar && curl -fL --retry 3 https://repo.maven.apache.org/maven2/org/xerial/sqlite-jdbc/3.45.3.0/sqlite-jdbc-3.45.3.0.jar -o /opt/jars/sqlite.jar
ENV PYSPARK_PYTHON=/opt/venv/bin/python LAKEHOUSE_JARS=/opt/jars
COPY pipeline.py schema.json restore_check.py compare_top10_hw3.py export_tables.py /app/
COPY reference/ /app/reference/
WORKDIR /app
ENTRYPOINT ["/opt/venv/bin/python", "-u", "/app/pipeline.py"]
