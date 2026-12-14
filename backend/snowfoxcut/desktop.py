"""Native system dialogs. Only the local picker grants a new project or output path."""

import subprocess
import sys
from pathlib import Path


def _choose(script, args=(), task=None):
    cmd = ["osascript", "-e", script, *args]
    if task is None:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    else:
        with task.process(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        ) as picker:
            out, err = picker.communicate()
            proc = subprocess.CompletedProcess(cmd, picker.returncode, out, err)
    if proc.returncode:
        if "-128" in proc.stderr:
            return None
        raise ValueError("无法打开系统文件选择器，请检查本机权限")
    return Path(proc.stdout.rstrip("\n"))


def choose_project(folder=False, *, task=None):
    if sys.platform == "darwin":
        kind = "folder" if folder else "file"
        return _choose(
            f'POSIX path of (choose {kind} with prompt "SnowFoxCut · Camtasia (.tscproj)")',
            task=task,
        )
    from tkinter import Tk, filedialog

    root = Tk()
    root.withdraw()
    try:
        name = (
            filedialog.askdirectory()
            if folder
            else filedialog.askopenfilename(filetypes=[("Camtasia", "*.tscproj")])
        )
        return Path(name) if name else None
    finally:
        root.destroy()


def choose_output(default, *, task=None):
    if sys.platform == "darwin":
        return _choose(
            """on run argv
            set targetDir to POSIX file (item 1 of argv) as alias
            return POSIX path of (choose file name with prompt "SnowFoxCut · MP4" default location targetDir default name (item 2 of argv))
        end run""",
            [str(default.parent), default.name],
            task=task,
        )
    from tkinter import Tk, filedialog

    root = Tk()
    root.withdraw()
    try:
        name = filedialog.asksaveasfilename(
            initialdir=default.parent, initialfile=default.name, defaultextension=".mp4"
        )
        return Path(name) if name else None
    finally:
        root.destroy()


def reveal(path):
    if not path.is_file():
        raise ValueError("找不到文件，请确认磁盘已连接")
    if sys.platform == "darwin":
        cmd = ["open", "-R", str(path)]
    elif sys.platform == "win32":
        cmd = ["explorer", "/select,", str(path)]
    else:
        cmd = ["xdg-open", str(path.parent)]
    subprocess.Popen(cmd)
