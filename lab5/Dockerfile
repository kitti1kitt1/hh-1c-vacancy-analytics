FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY hh_analytics/ hh_analytics/
COPY schema.json worker.py ./
ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "worker.py"]
