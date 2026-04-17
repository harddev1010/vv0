FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY airtable_recovery.py /app/airtable_recovery.py
COPY run_partial_update.sh /app/run_partial_update.sh
RUN chmod +x /app/run_partial_update.sh

ENTRYPOINT ["/app/run_partial_update.sh"]
