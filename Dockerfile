FROM python:3.12-slim

WORKDIR /app

# Playwright needs a few system libs; install browser after pip deps.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && playwright install --with-deps chromium

COPY . .

ENV HOST=0.0.0.0 \
    PORT=8321 \
    PYTHONUNBUFFERED=1

EXPOSE 8321

CMD ["python", "run.py"]
