"""Sending finished frames to a display over the network.

- :mod:`src.frame_stream.ddp` -- pictures to DDP packets and back. Standard
  library only, no hardware and no sockets.
- :mod:`src.frame_stream.settings` -- reads ``display.output``.
- :mod:`src.frame_stream.network_matrix` -- what the display service draws to
  in place of a panel.

See docs/NETWORK_DISPLAY.md for the format and how to try it.
"""
