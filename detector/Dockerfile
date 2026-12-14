FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
COPY requirements.txt .
COPY wheels ./wheels
RUN pip install --no-index --find-links ./wheels -r requirements.txt
COPY detector ./detector
CMD ["python", "-m", "detector.main"]
