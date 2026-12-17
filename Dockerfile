# The API as a small private service: non-root, no published secret, and no
# fetching of remote URLs unless the deployment turns it on.
FROM python:3.12-slim

# RapidOCR pulls in the full OpenCV build, which links against these.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --create-home ocr

WORKDIR /srv
# The exact versions the image was tested with, so a rebuild is the same image.
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt
COPY app.py gunicorn.conf.py ./
COPY src ./src

# Threads and page size are set for a 2-vCPU host and a 640 MB memory limit.
# ORT_DISABLE_TELEMETRY: ONNX Runtime would otherwise report usage to Microsoft.
ENV ORT_DISABLE_TELEMETRY=1 \
    MALLOC_ARENA_MAX=2 \
    MALLOC_TRIM_THRESHOLD_=65536 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    OCR_THREADS=2 \
    OCR_MAX_SIDE=1600 \
    DOCUMENT_URL_ENABLED=0

USER ocr
EXPOSE 5005
CMD ["gunicorn", "--config", "gunicorn.conf.py", "app:app"]
