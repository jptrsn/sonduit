"""Frozen event-bus names for the HA command bridge.

Unit spec: .ai-dlc/ha-media-player-bridge/unit-01-ha-command-transport.md
("Frozen contract") — U2-U4 and U5's automation YAML consume these strings
verbatim; renaming one is a spec change, not a code change.
"""

COMMAND_EVENT = "sonduit_command"
COMMAND_RESULT_EVENT = "sonduit_command_result"
PLAYBACK_EVENT = "sonduit_playback"
