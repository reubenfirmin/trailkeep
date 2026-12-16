"""Content matching and lossless imports into a single destination directory."""

import ctypes
import fcntl
import hashlib
import os
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path


VIDEOS = {".mp4", ".mov", ".m4v", ".avi", ".mts", ".m2ts", ".ts", ".mkv",
          ".webm", ".mpg", ".mpeg", ".3gp", ".asf", ".wmv", ".mod"}
PHOTOS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".heic", ".avif"}


@dataclass(frozen=True)
class Notes:
    title: str = ""
    description: str = ""


@dataclass(frozen=True)
class File:
    path: Path
    device: int
    inode: int
    size: int
    modified: int

    @classmethod
    def at(cls, path: Path):
        st = path.stat()
        return cls(path, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)

    def check(self):
        if self != File.at(self.path):
            raise OSError(f"File changed. Reopen the folder to refresh {self.path.name}.")


def list_folder(folder: Path):
    """Flatten DCIM's numbered subfolders. Elsewhere show immediate children."""
    directories, files = [], []
    recursive = folder.name.casefold() == "dcim"

    def visit(parent):
        for path in parent.iterdir():
            if path.name.startswith(".") or path.is_symlink():
                continue
            if path.is_dir():
                if recursive:
                    visit(path)
                else:
                    directories.append(path)
            elif path.suffix.lower() in VIDEOS | PHOTOS and path.is_file():
                files.append(File.at(path))

    visit(folder)
    return sorted(directories), sorted(files, key=lambda f: str(f.path).casefold())


XMP = "{adobe:ns:meta/}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
DC = "{http://purl.org/dc/elements/1.1/}"
LANG = "{http://www.w3.org/XML/1998/namespace}lang"
for prefix, namespace in (("x", XMP), ("rdf", RDF), ("dc", DC)):
    ET.register_namespace(prefix, namespace[1:-1])


def sidecar(path: Path) -> Path:
    return path.with_name(path.name + ".xmp")


def _document(path):
    if path.is_symlink():
        raise OSError(f"Refusing to follow metadata link {path}")
    if path.exists():
        root = ET.parse(path).getroot()
        if root.find(f".//{RDF}Description") is None:
            raise ValueError(f"Unsupported metadata in {path}")
        return root
    root = ET.Element(XMP + "xmpmeta")
    rdf = ET.SubElement(root, RDF + "RDF")
    ET.SubElement(rdf, RDF + "Description", {RDF + "about": ""})
    return root


def read_notes(path: Path) -> Notes | None:
    xmp = sidecar(path)
    if not xmp.exists():
        return None
    root = _document(xmp)

    def field(name):
        node = root.find(f".//{DC}{name}")
        if node is None:
            return ""
        items = node.findall(f"{RDF}Alt/{RDF}li")
        default = next((item for item in items if item.get(LANG) == "x-default"), None)
        if default is not None:
            return default.text or ""
        return (items[0].text if items else node.text) or ""

    return Notes(field("title"), field("description"))


def write_notes(target: File, notes: Notes):
    target.check()
    xmp = sidecar(target.path)
    root = _document(xmp)
    description = root.find(f".//{RDF}Description")
    for name, value in (("title", notes.title), ("description", notes.description)):
        field = root.find(f".//{DC}{name}")
        if field is None:
            field = ET.SubElement(description, DC + name)
        field.text = None
        alt = field.find(RDF + "Alt")
        if alt is None:
            alt = ET.SubElement(field, RDF + "Alt")
        item = next((li for li in alt if li.get(LANG) == "x-default"), None)
        if item is None:
            item = ET.Element(RDF + "li", {LANG: "x-default"})
            alt.insert(0, item)
        item.text = value
    payload = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    ET.fromstring(payload)  # Refuse invalid XML control characters before replacing.
    with tempfile.NamedTemporaryFile(dir=xmp.parent, delete=False, prefix=".notes-") as out:
        tmp = Path(out.name)
        try:
            out.write(payload)
            out.flush()
            os.fsync(out.fileno())
            os.replace(tmp, xmp)
        finally:
            tmp.unlink(missing_ok=True)


def _digest(file: File):
    with file.path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").digest()
    file.check()
    return digest


def match(source: File, folder: Path) -> File | None:
    source.check()
    digest = None
    for entry in folder.iterdir():
        if entry.name.startswith(".") or entry.suffix.lower() == ".xmp":
            continue
        if entry.is_symlink() or not entry.is_file():
            continue
        candidate = File.at(entry)
        if candidate.size != source.size:
            continue
        if (source.device, source.inode) == (candidate.device, candidate.inode):
            return candidate
        if digest is None:
            digest = _digest(source)
        if digest == _digest(candidate):
            return candidate
    return None


def _publish(tmp: Path, path: Path):
    """Linux atomic no-clobber rename, including destinations without hard links."""
    libc = ctypes.CDLL(None, use_errno=True)
    if not hasattr(libc, "renameat2"):
        os.link(tmp, path)
        return
    at_fdcwd, rename_noreplace = -100, 1
    if libc.renameat2(at_fdcwd, os.fsencode(tmp), at_fdcwd, os.fsencode(path), rename_noreplace):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(path))


def _copy(source: File, folder: Path, progress) -> File:
    path = folder / source.path.name
    number = 1
    while os.path.lexists(path) or os.path.lexists(sidecar(path)):
        number += 1
        path = folder / f"{source.path.stem} ({number}){source.path.suffix}"
    with tempfile.NamedTemporaryFile(dir=folder, prefix=".import-", delete=False) as out:
        tmp = Path(out.name)
        try:
            with source.path.open("rb") as stream:
                while block := stream.read(2 ** 20):
                    out.write(block)
                    progress(out.tell(), source.size)
            if out.tell() != source.size:
                raise OSError(f"Incomplete read of {source.path.name}")
            source.check()
            out.flush()
            os.utime(tmp, ns=(source.modified, source.modified))
            os.fsync(out.fileno())
            _publish(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    return File.at(path)


def keep(source: File, folder: Path, notes: Notes, edited=False, progress=lambda *_: None):
    """Serialize imports across app instances. An existing copy keeps its own notes."""
    fd = os.open(folder, os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        target = match(source, folder)
        duplicate = target is not None
        if not target:
            target = _copy(source, folder, progress)
        existing = read_notes(target.path)
        if existing is None or edited:
            write_notes(target, notes)
        else:
            notes = existing
        os.fsync(fd)
        return target, notes, duplicate
    finally:
        os.close(fd)
