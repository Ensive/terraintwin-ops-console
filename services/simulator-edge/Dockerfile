FROM python:3.12.7-slim@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d
WORKDIR /app
RUN useradd --uid 10001 --home /app --no-create-home terrain
COPY services/simulator-edge/geo.py services/simulator-edge/simulation.py services/simulator-edge/spool.py services/simulator-edge/main.py ./
COPY services/simulator-edge/entrypoint.py /usr/local/bin/edge-entrypoint.py
COPY apps/operator-ui/public/site/site.json apps/operator-ui/public/site/heightmap.json /app/site/
ENV SITE_DIR=/app/site PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# Start as root so the entrypoint can claim the /data volume, then drop to uid 10001.
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s CMD ["python","/usr/local/bin/edge-entrypoint.py","--health"]
ENTRYPOINT ["python", "/usr/local/bin/edge-entrypoint.py"]
CMD ["python", "main.py"]
