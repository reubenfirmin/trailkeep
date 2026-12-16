"""Removable media discovery. Use UDisks for desktop session permissions."""

from dataclasses import dataclass
from pathlib import Path


LSBLK = [
    "--json", "--bytes", "--tree", "--output",
    "NAME,PATH,RM,TYPE,SIZE,UUID,FSTYPE,LABEL,MOUNTPOINT,DISK-SEQ",
]


@dataclass(frozen=True)
class Card:
    device: str
    uuid: str | None
    sequence: int | None
    name: str
    root: Path | None
    filesystem: str

    @property
    def key(self):
        # Readers often reuse the same /dev path when the card changes.
        return (self.device, self.uuid, self.sequence)

    @property
    def camera_format(self):
        return self.filesystem in {"vfat", "fat", "msdos", "exfat"}

    def command(self):
        if self.root:
            return ["unmount", "--block-device", self.device]
        return ["mount", "--block-device", self.device, "--options", "ro"]


def cards_from(data: dict) -> list[Card]:
    cards = []
    for disk in data["blockdevices"]:
        if disk["type"] != "disk" or not disk["rm"]:
            continue
        volumes = disk.get("children") or [disk]
        for volume in volumes:
            fs = volume["fstype"]
            mount = volume["mountpoint"]
            if not fs or not volume["size"] or volume.get("children"):
                continue
            if fs in {"iso9660", "swap", "crypto_LUKS", "LVM2_member"}:
                continue
            if mount and not mount.startswith(("/media/", "/run/media/", "/mnt/")):
                continue
            label = volume["label"] or disk["name"]
            size = volume["size"] / 1e9
            cards.append(Card(
                volume["path"], volume["uuid"], disk.get("disk-seq"),
                f"{label}  ·  {size:.1f} GB  ({volume['path']})",
                Path(mount) if mount else None, fs,
            ))
    return cards


class Arrivals:
    """Try each insertion once, including cards present on startup."""

    def __init__(self):
        self.seen = set()

    def next(self, cards: list[Card], auto: bool) -> Card | None:
        self.seen.intersection_update(c.key for c in cards)
        for card in cards:
            if card.key in self.seen:
                continue
            if card.root or (auto and card.camera_format):
                self.seen.add(card.key)
                return card
        return None


def start_folder(root: Path) -> Path:
    for path in root.iterdir():
        if path.name.casefold() == "dcim" and not path.is_symlink() and path.is_dir():
            return path
    return root
