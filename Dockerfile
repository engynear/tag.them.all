FROM python:3.12-slim-bookworm

WORKDIR /app

COPY bot.py .

RUN useradd --system --no-create-home botuser \
    && mkdir -p /app/data \
    && chown -R botuser:botuser /app

USER botuser

ENV DATA_PATH=/app/data/data.json
ENV PYTHONUNBUFFERED=1

CMD ["python3", "bot.py"]
