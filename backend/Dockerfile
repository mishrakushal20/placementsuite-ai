FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

# Default is the lightweight install (Gemini does the grading).
# Build with --build-arg REQUIREMENTS=requirements.txt for the full
# sentence-transformers fallback evaluator (much larger image).
ARG REQUIREMENTS=requirements-lite.txt
COPY requirements.txt requirements-lite.txt ./
RUN pip install --no-cache-dir -r ${REQUIREMENTS}

COPY . .

EXPOSE 8000
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
