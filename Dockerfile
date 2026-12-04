FROM python:3.10-slim

# Force Rebuild: 2025-11-30
RUN apt-get update && apt-get install -y \
    poppler-utils \
    tesseract-ocr \
    libtesseract-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements and install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the application code
COPY . .

# Download the RapidOCR models (PP-OCRv5 mobile) into the image, so no visitor's request waits for them
RUN python -c "from app.pipeline.ocr import _engine; _engine()"

# Cloud Run sets $PORT (8080); Render and local docker runs use 10000
ENV PORT=10000
EXPOSE 10000

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
