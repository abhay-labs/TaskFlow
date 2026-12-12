FROM python:3.13-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/taskflow

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 --system taskflow \
    && useradd --uid 10001 --gid taskflow --system --create-home --home-dir /home/taskflow --shell /usr/sbin/nologin taskflow \
    && mkdir -p /app /var/lib/celery \
    && chown -R taskflow:taskflow /app /var/lib/celery /home/taskflow

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=taskflow:taskflow . .

USER 10001:10001

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
