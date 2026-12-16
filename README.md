# <img src="trailkeep/trailkeep.png" width="56" alt=""> TrailKeep

TrailKeep is a Linux desktop app for reviewing wildlife camera cards. It uses
Qt 6 Widgets, the desktop's current theme, and Qt Multimedia.

## Install for your account

With Python 3.11 or newer and PySide6 installed, run

```sh
./install.py
```

Launch **TrailKeep** from the applications menu or run `~/.local/bin/trailkeep`.
The installer copies the app and icon to `~/.local/share/trailkeep` and writes
`~/.local/share/applications/trailkeep.desktop`. Both locations respect
`XDG_DATA_HOME`. Run the installer again to pick up code changes. It uses the
Python interpreter you run it with, so keep that environment available.

## Run from source

From this directory, with Python 3.11 or newer and PySide6 installed, run

```sh
python3 -m trailkeep
```

Pass a folder to start there, for example `python3 -m trailkeep ~/Videos`.
If PySide6 is missing, create a virtual environment and install the project.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/trailkeep
```

The package includes a desktop entry for installations where the desktop
can find the installed `trailkeep` command and the prefix's `share/applications`.
Playback depends on the installed Qt Multimedia backend and codecs. Card
discovery uses a recent util-linux `lsblk` with `DISK-SEQ` support. Mounting
uses `udisksctl` from UDisks2 and your desktop session's permissions.

## Review a card

1. Insert a card. Auto-mount is on by default and tries removable FAT and
   exFAT volumes read-only, including USB sticks. Turn it off to mount
   manually. A volume mounted by the desktop keeps its existing mount options.
2. TrailKeep opens `DCIM` and lists media from all its subfolders. Hover over
   a filename to see its relative path. Without `DCIM`, double-click folders
   in the card root. Source navigation appears above the list for manual
   browsing. Right-click the list or use Ctrl+O to switch folders from a card.
3. Click the folder button beside **Keep in** to set or change the destination.
   The button shows your choice, such as `~/Videos/Ecochontales/1`. Hover
   over it for the full path. The last choice is shared across cards and
   remembered between launches. Check it when switching cameras.
4. Click a video to play it or a photo to preview it. Edit the title and
   description and check **Keep** beside **Title**. You can continue reviewing while it copies.
   Click **Show** beside the title to find the actual saved media file in
   your file manager. Desktops without file selection support open its folder.
   Drafts for unchecked items last until you leave or refresh the source folder.
5. Wait for pending work to finish and click **Unmount** before pulling the
   card. Wait for the success message. The next insertion is detected
   automatically while TrailKeep is open.

## Search a clip

Click anywhere on the timeline or drag to scan through the footage. Dragging
pauses the video and shows the frame under the pointer. Release to resume if
it was playing. The speed menu ranges from 0.25× to 4×. The final frame
stays visible when a clip ends.

Use the playback shortcuts with the file list or video controls focused.
The title and description fields keep their usual editing keys.

| Shortcut | Action |
| --- | --- |
| Ctrl+O | Browse for a source folder |
| Alt+Up | Open the parent folder, up to the card root |
| Up and Down in the list | Move between files |
| Space | Play or pause |
| Left or Right | Jump back or forward 0.5 seconds |
| Shift+Left or Shift+Right | Jump back or forward 5 seconds |
| Comma or period | Pause and step back or forward one frame |
| Ctrl+K | Keep the selected item |
| F5 | Refresh the folder |

## What gets saved

The media copy preserves its original bytes and modification time. If you sort
by date modified, the video can appear much earlier than its new metadata.
A companion file such as `DSCF0001.MP4.xmp` stores the title and description as Dublin Core
XMP fields. Keep these two files together. Players that read only embedded tags
will still see the camera's original metadata. TrailKeep saves later edits to
the companion file automatically.

TrailKeep checks the selected destination directory for matching content on
selection and again before copying. It compares sizes and then SHA-256 hashes,
including renamed files. Existing matches show **Kept** when selected. The
checkbox locks after saving so clearing it cannot accidentally delete footage.
Different footage with a reused name gets a numbered suffix. Imports use a
temporary file in the destination, then publish the completed file without
overwriting an existing name. A retry after a metadata failure can reuse the
completed media file.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The tests use temporary folders, simulated volume changes and offscreen Qt.
Install `ffmpeg` to include the generated video playback test. The suite never
mounts or unmounts hardware.
