"""Whether LEDMatrix runs from the Docker image (docs/DOCKER.md)."""
import os

#: What to tell someone who asks for an update there.
UPDATE_MESSAGE = ('LEDMatrix runs in Docker here. To update it, pull the new image: '
                  'docker compose pull && docker compose up -d')


def in_container() -> bool:
    """True in our own image; docker/Dockerfile sets the variable."""
    return os.environ.get('LEDMATRIX_CONTAINER') == '1'
