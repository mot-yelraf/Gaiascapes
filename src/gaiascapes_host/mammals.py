"""Fixed-site mammal recordings with bundled audio and retained attribution.

Only explicitly curated files participate in rotation. Audio is copied into the
selected installation's media directory, so playback needs no external lookup,
account, or editable search region. Published site coordinates are approximate.
"""

from pathlib import Path

from .bundled_recordings import BundledRecordingClient


MAMMAL_LABELS = {
    "bear_calls": "Bears",
    "feline_calls": "Feline Calls",
    "canine_calls": "Canine Calls",
    "elephant_calls": "Elephants",
    "primate_calls": "Primates",
}
MAMMAL_KINDS = tuple(MAMMAL_LABELS)
CATALOG_PATH = Path(__file__).with_name("mammal_catalog.json")


class MammalRecordingClient(BundledRecordingClient):
    """Rotate a group's fixed recording sites without network searches."""

    def __init__(self, data_dir: Path, kind: str):
        if kind not in MAMMAL_LABELS:
            raise ValueError("Unsupported mammal recording group")
        super().__init__(data_dir, kind, CATALOG_PATH)
