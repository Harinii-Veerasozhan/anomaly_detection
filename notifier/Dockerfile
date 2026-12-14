FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY requirements.txt .
RUN pip install --default-timeout=120 --retries 10 -r requirements.txt
COPY notifier ./notifier
CMD ["python", "-m", "notifier.main"]
