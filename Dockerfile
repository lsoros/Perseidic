# Local OpenEnv server (no Hugging Face Spaces).
FROM python:3.12-slim

WORKDIR /app

# Install deps first for better layer caching when only app code changes
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY configs ./configs
COPY data ./data
COPY scripts ./scripts

RUN pip install --no-cache-dir . \
    && python scripts/generate_placeholder_stills.py \
    && python -c "from perseidic.server import app; print('import_ok')"

ENV PYTHONUNBUFFERED=1
WORKDIR /app
EXPOSE 8000

CMD ["perseidic-server", "--host", "0.0.0.0", "--port", "8000"]
