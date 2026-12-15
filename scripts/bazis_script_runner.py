"""Локальный запуск скрипта БАЗИС-Мебельщик с ASCII-путями и гашением
информационного диалога о версии базы материалов.

Библиотечные оригиналы не изменяются: входные файлы копируются в
``BazisAcceptanceGateway/temp``. Результат пишется в ``outbox`` —
именно туда ``system.writeTextFile`` разрешает запись из скрипта БАЗИС.
"""

from __future__ import annotations

import ctypes
import json
import shutil
import subprocess
import time
import uuid
from pathlib import Path

ROOT = Path(r"C:\Users\Public\BazisAcceptanceGateway")
EXE = Path(r"C:\Program Files (x86)\BazisSoft\Bazis\Bazis.exe")
TEMP = ROOT / "temp"
SCRIPTS = ROOT / "scripts"
OUTBOX = ROOT / "outbox"


def stage_inputs(paths: dict[str, str | Path]) -> dict[str, str]:
    """Копировать файлы под ASCII-именами и вернуть карту name → путь."""
    TEMP.mkdir(parents=True, exist_ok=True)
    staged: dict[str, str] = {}
    for name, source in paths.items():
        suffix = Path(source).suffix.lower()
        safe = "".join(ch if ch.isalnum() else "_" for ch in name)
        target = TEMP / f"{uuid.uuid4().hex}_{safe}{suffix}"
        shutil.copy2(source, target)
        staged[name] = str(target).replace("\\", "/")
    return staged


def _text(hwnd: int) -> str:
    user32 = ctypes.windll.user32
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def _dismiss_dialogs(pid: int) -> int:
    user32 = ctypes.windll.user32
    enum_windows = user32.EnumWindows
    enum_child = user32.EnumChildWindows
    get_pid = user32.GetWindowThreadProcessId
    is_visible = user32.IsWindowVisible
    send = user32.SendMessageW
    wnd_enum = ctypes.WINFUNCTYPE(
        ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p
    )
    clicked = 0

    def click(child: int, _: int) -> bool:
        nonlocal clicked
        label = _text(child).upper().replace("&", "")
        if label in {"OK", "ОК"}:
            send(child, 0x00F5, 0, 0)  # BM_CLICK
            clicked += 1
        return True

    def top(hwnd: int, _: int) -> bool:
        nonlocal clicked
        owner = ctypes.c_ulong()
        get_pid(hwnd, ctypes.byref(owner))
        if owner.value != pid or not is_visible(hwnd):
            return True
        title = _text(hwnd)
        if title in {"Информация", "Предупреждение"} or "материал" in title.lower():
            enum_child(wnd_enum(click), hwnd, 0)
            if not clicked:
                send(hwnd, 0x0111, 1, 0)  # WM_COMMAND IDOK
                clicked += 1
            print(f"BAZIS dialog dismissed: {title!r}")
        return True

    enum_windows(wnd_enum(top), 0)
    return clicked


def run_script(
    script_body: str,
    *,
    inputs: dict[str, str | Path] | None = None,
    timeout: float = 180.0,
    label: str = "bazis",
) -> dict:
    """Выполнить JS-скрипт через ``Bazis.exe --eval`` и вернуть JSON."""
    TEMP.mkdir(parents=True, exist_ok=True)
    SCRIPTS.mkdir(parents=True, exist_ok=True)
    OUTBOX.mkdir(parents=True, exist_ok=True)
    staged = stage_inputs(inputs or {})
    job_id = uuid.uuid4().hex
    script_path = SCRIPTS / f"{label}_{job_id}.js"
    result_path = OUTBOX / f"{label}_{job_id}.json"
    prefix = (
        "var INPUTS = "
        + json.dumps(staged, ensure_ascii=True)
        + ";\nvar OUT = "
        + json.dumps(str(result_path).replace("\\", "/"), ensure_ascii=True)
        + ";\n"
        + "var result = {status:'start'};\n"
    )
    suffix = (
        "\nsystem.writeTextFile(OUT, JSON.stringify(result, null, 2));\n"
    )
    script_path.write_text(prefix + script_body + suffix, encoding="ascii")
    process = subprocess.Popen([str(EXE), "--eval", str(script_path)])
    started = time.monotonic()
    parsed: dict | None = None
    try:
        while time.monotonic() - started < timeout:
            if result_path.exists():
                try:
                    parsed = json.loads(
                        result_path.read_bytes().decode("cp1251", errors="replace")
                    )
                    break
                except json.JSONDecodeError:
                    pass
            _dismiss_dialogs(process.pid)
            if process.poll() is not None:
                break
            time.sleep(0.25)
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
    if parsed is None:
        raise TimeoutError(f"Bazis script did not finish within {timeout}s")
    if parsed.get("status") == "error":
        raise RuntimeError(parsed.get("error") or "Bazis script failed")
    return parsed


__all__ = ["run_script", "stage_inputs"]
