FROM python:3.13-slim
LABEL org.opencontainers.image.source=https://github.com/tedeler/rush
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY . /app
WORKDIR /app
CMD ["python", "/app/start.py"]
