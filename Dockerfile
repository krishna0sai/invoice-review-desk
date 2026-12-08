FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils tesseract-ocr tesseract-ocr-eng && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py extraction.py invoice_layout.py model_fallback.py registry.py ./
COPY static ./static
RUN useradd --system --uid 10001 invoice && install -d -o invoice /app/data
USER invoice
ENV INVOICE_DB=/app/data/history.sqlite3
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]
