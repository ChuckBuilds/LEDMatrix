# LEDMatrix server: runs the plugins and the web interface, and sends the
# picture to a network display. See docs/DOCKER.md.
#
#   docker build -f docker/Dockerfile -t ledmatrix .
FROM python:3.13-slim-bookworm

# git: installing a plugin from a repository address. curl: installing Pixlet.
# tini: reaps what plugins leave behind and passes signals on.
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl git tini tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 1000 --create-home ledmatrix

WORKDIR /app
COPY requirements.txt requirements.txt
COPY web_interface/requirements.txt web_interface/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt -r web_interface/requirements.txt

COPY --chown=ledmatrix:ledmatrix . .

# What has to outlive the container lives in /data. The supervisor copies the
# bundled part there on every start. Downloaded logos go into assets/ and are
# fetched again after an update; Unraid runs this as another user than ours.
RUN set -e; mkdir -p docker/bundled /data /var/cache; \
    keep() { mkdir -p "$2"; mv "$2" "docker/bundled/$1"; ln -s "/data/$1" "$2"; }; \
    keep config config; keep plugins plugin-repos; keep fonts assets/fonts; \
    keep uploads assets/plugins; keep starlark-apps starlark-apps; keep bin bin; keep data data; \
    ln -s /data/cache /var/cache/ledmatrix; \
    mkdir -m 1777 /run/ledmatrix; \
    find assets -type d -exec chmod a+w {} +; \
    chmod 755 docker/supervisor.py scripts/download_pixlet.sh; \
    for tool in sudo systemctl journalctl; do ln -s /app/docker/supervisor.py "/usr/local/bin/$tool"; done; \
    chown -h ledmatrix:ledmatrix /app /data docker/bundled

# HOME and PYTHONUSERBASE: plugins' own dependencies are installed at run time,
# as this user, and kept with the rest.
ENV HOME=/data/home \
    PYTHONUSERBASE=/data/python \
    PYTHONDONTWRITEBYTECODE=1 \
    USE_THREADING=1 \
    MALLOC_ARENA_MAX=2 \
    LEDMATRIX_CONTAINER=1 \
    LEDMATRIX_CONTROL_SOCKET=/tmp/ledmatrix-control.sock

USER ledmatrix
VOLUME /data
EXPOSE 5000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD ["python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/generate_204', timeout=4)"]
ENTRYPOINT ["tini", "--", "python3", "/app/docker/supervisor.py"]
