# SENTRY backend container, used by the free Render deployment (render.yaml at the
# repository root). It runs on any container host: the host sets PORT (default 10000).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Run as an unprivileged user that owns the app and data folders.
RUN useradd --create-home --uid 1000 user \
    && mkdir -p /home/user/app/data \
    && chown -R user:user /home/user/app

WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=user app ./app
COPY --chown=user scripts/__init__.py scripts/prepare_demo_data.py ./scripts/

USER user

# Build the demo database into the image: the default synthetic dataset (seed 42) with
# detection results and review cases. A free server sleeps and restarts often, so it is
# ready as soon as it wakes. A random pseudonym secret is used for this step only.
RUN python -m scripts.prepare_demo_data

# Public demo defaults. FIN06_PSEUDONYM_SECRET and FIN06_CORS_ORIGINS come from the host's
# environment settings, never from this file.
ENV FIN06_DEMO_MODE=true \
    FIN06_AUTO_GENERATE_ON_STARTUP=true \
    PORT=10000

EXPOSE 10000

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips '*'"]
