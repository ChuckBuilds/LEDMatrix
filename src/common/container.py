"""Whether LEDMatrix runs from the Docker image (docs/DOCKER.md)."""
import os

#: How to update, by HOST_OS. Unraid sets that itself; installers/ sets the others.
_UPDATES = {
    'Unraid': 'To update LEDMatrix, use the Docker tab in Unraid.',
    'Home Assistant': 'To update LEDMatrix, use Settings > Apps in Home Assistant.',
    'Proxmox': 'To update LEDMatrix, run the command "update" in its Proxmox container.',
}


def in_container() -> bool:
    """True in our own image; docker/Dockerfile sets the variable."""
    return os.environ.get('LEDMATRIX_CONTAINER') == '1'


def update_message() -> str:
    """What to tell someone who asks for an update there."""
    return _UPDATES.get(os.environ.get('HOST_OS', ''),
                        'LEDMatrix runs in Docker here. To update it, pull the new image: '
                        'docker compose pull && docker compose up -d')
