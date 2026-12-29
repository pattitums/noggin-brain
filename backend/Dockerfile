FROM python:3.13-slim

WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data HF_HUB_DISABLE_TELEMETRY=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
# entrypoint.sh installs extra plugins' packages, then runs the backend as PUID:PGID (not root).
COPY entrypoint.sh /usr/local/bin/noggin-start
RUN chmod +x /usr/local/bin/noggin-start && command -v setpriv >/dev/null
CMD ["noggin-start"]
