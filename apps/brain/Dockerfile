FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY apps/brain /app
COPY config/brain/redaction.yaml /app/brain/redaction.yaml
COPY config/brain/skill-map-starter.yaml /app/brain/skill-map-starter.yaml
RUN pip install . && useradd --create-home --uid 10001 brain \
    && mkdir /data && chown brain:brain /data
USER brain
ENTRYPOINT ["brain"]
CMD ["serve"]
