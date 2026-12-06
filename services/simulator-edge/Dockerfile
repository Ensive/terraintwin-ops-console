FROM python:3.12.7-slim@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d
WORKDIR /app
COPY services/simulator-edge/geo.py services/simulator-edge/simulation.py services/simulator-edge/spool.py services/simulator-edge/main.py ./
COPY apps/operator-ui/public/site/site.json apps/operator-ui/public/site/heightmap.json /app/site/
ENV SITE_DIR=/app/site PYTHONUNBUFFERED=1
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s CMD ["python","main.py","health"]
CMD ["python","main.py"]
