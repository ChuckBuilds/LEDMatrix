# hadolint global ignore=DL3002
# The normal LEDMatrix image. The one difference: Home Assistant's /data belongs
# to root, and LEDMatrix doesn't run as root, so start.sh hands it over first.
ARG IMAGE=ghcr.io/chuckbuilds/ledmatrix:latest
FROM ${IMAGE}
# Only start.sh is root; it goes on as the user ledmatrix.
# nosemgrep
USER root
ENV HOST_OS="Home Assistant"
COPY --chmod=755 start.sh /start.sh
ENTRYPOINT ["tini", "--", "/start.sh"]
