# SENTRY backend container, used for the Hugging Face Spaces deployment (Docker SDK).
# It also runs on any other container host: set PORT if the host requires a specific port.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Hugging Face Spaces runs containers as user 1000, which must own the app and data folders.
RUN useradd --create-home --uid 1000 user \
    && mkdir -p /home/user/app/data \
    && chown -R user:user /home/user/app

WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install -r requirements.txt

COPY --chown=user app ./app

USER user

# Public demo defaults. FIN06_PSEUDONYM_SECRET and FIN06_CORS_ORIGINS are set as Space
# secrets and variables, never in this file. On an empty database the app generates the
# default synthetic dataset at startup, then runs detection in the background.
ENV FIN06_DEMO_MODE=true \
    FIN06_AUTO_GENERATE_ON_STARTUP=true \
    PORT=7860

EXPOSE 7860

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips '*'"]
