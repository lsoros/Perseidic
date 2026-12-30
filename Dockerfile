# Local OpenEnv server (no Hugging Face Spaces).
# Locale packs are not in the image. Mount them under /app/data/locales at container start.
FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir .

# Files that change more often come after the install so it stays cached.
COPY configs ./configs
COPY scripts ./scripts
COPY examples ./examples
RUN python -c "from perseidic.server import app; print('import_ok')"

ENV PYTHONUNBUFFERED=1
EXPOSE 8000

CMD ["perseidic-server", "--host", "0.0.0.0", "--port", "8000"]
