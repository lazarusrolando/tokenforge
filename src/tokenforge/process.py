from __future__ import annotations

import codecs
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Thread
from typing import BinaryIO

CAPTURE_LIMIT = 2 * 1024 * 1024


class LaunchError(Exception):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def launch(argv: Sequence[str], *, capture: bool = False, cwd=None, isolated_input=False) -> subprocess.Popen[bytes]:
    command = list(argv)
    if os.name == "nt":
        # Windows can implicitly invoke cmd.exe for batch files even with shell=False.
        # Pass an absolute executable path to CreateProcess rather than letting it search.
        located = shutil.which(command[0])
        if located is None:
            raise LaunchError("executable not found. Use a native .exe or .com file on Windows.", 127)
        executable = Path(located).absolute()
        try:
            target = executable.resolve(strict=True)
        except (OSError, RuntimeError) as error:
            raise LaunchError("could not resolve the executable.", 126) from error
        native_suffixes = {".exe", ".com"}
        if executable.suffix.lower() not in native_suffixes or target.suffix.lower() not in native_suffixes:
            raise LaunchError("Windows batch files and scripts require an explicitly chosen native interpreter.", 126)
        command[0] = str(executable)

    pipe = subprocess.PIPE if capture else None
    try:
        return subprocess.Popen(command, shell=False, stdout=pipe, stderr=pipe, cwd=cwd,
                                start_new_session=isolated_input and os.name == 'posix',
                                stdin=subprocess.DEVNULL if isolated_input else None)
    except FileNotFoundError as error:
        raise LaunchError("executable not found.", 127) from error
    except (OSError, ValueError) as error:
        raise LaunchError("could not start the executable.", 126) from error


class Output:
    def __init__(self) -> None:
        self.streams = (sys.stdout, sys.stderr)
        self.decoders = tuple(
            codecs.getincrementaldecoder("utf-8")(errors="replace")
            if os.name == "nt" and stream.isatty() else None
            for stream in self.streams
        )

    def write(self, channel: int, data: bytes, *, final: bool = False) -> None:
        stream = self.streams[channel]
        decoder = self.decoders[channel]
        if decoder is None:
            stream.buffer.write(data)
        else:
            stream.write(decoder.decode(data, final=final))
        stream.flush()


@dataclass(frozen=True)
class Capture:
    returncode: int
    byte_count: int
    streams: tuple[bytes, bytes] | None


def windows_job(process):
    """Best-effort process grouping. Nested job assignment can be denied."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateJobObjectW(None, None)
    if not handle:
        return None
    # CPython's Popen keeps the process handle open until finalization.
    if not kernel.AssignProcessToJobObject(handle, int(process._handle)):
        kernel.CloseHandle(handle)
        return None
    return kernel, handle


def collect(argv: Sequence[str], output: Output, limit: int = CAPTURE_LIMIT, *, cwd=None,
            timeout: float | None = None, isolated_input=False) -> Capture:
    process = launch(argv, capture=True, cwd=cwd, isolated_input=isolated_input)
    job = windows_job(process) if os.name == "nt" and isolated_input else None
    deadline = time.monotonic() + timeout if timeout is not None else None
    assert process.stdout is not None and process.stderr is not None
    queue: Queue[tuple[int, bytes | OSError]] = Queue(maxsize=8)
    stopped = Event()

    def send(channel: int, data: bytes | OSError) -> bool:
        while not stopped.is_set():
            try:
                queue.put((channel, data), timeout=0.1)
                return True
            except Full:
                continue
        return False

    def read_pipe(channel: int, pipe: BinaryIO) -> None:
        try:
            with pipe:
                while not stopped.is_set():
                    chunk = pipe.read1(64 * 1024)
                    if not send(channel, chunk) or not chunk:
                        break
        except OSError as error:
            send(channel, error)

    buffers = (bytearray(), bytearray())
    byte_count = 0
    finished = 0
    streaming = False
    try:
        for channel, pipe in enumerate((process.stdout, process.stderr)):
            Thread(target=read_pipe, args=(channel, pipe), daemon=True).start()
        while finished < 2:
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError("Command exceeded its time limit")
            try:
                channel, chunk = queue.get(timeout=0.2)
            except Empty:
                # A finite wait allows Ctrl+C to interrupt an idle Windows pipe reader.
                continue
            if isinstance(chunk, OSError):
                raise chunk
            if not chunk:
                finished += 1
                continue
            byte_count += len(chunk)
            if not streaming and byte_count > limit:
                for index, buffered in enumerate(buffers):
                    output.write(index, bytes(buffered))
                    buffered.clear()
                streaming = True
            if streaming:
                output.write(channel, chunk)
            else:
                buffers[channel].extend(chunk)
        remaining = max(0.01, deadline - time.monotonic()) if deadline is not None else None
        try:
            returncode = process.wait(timeout=remaining)
        except subprocess.TimeoutExpired as error:
            raise TimeoutError("Command exceeded its time limit") from error
    except BaseException:
        if job:
            job[0].TerminateJobObject(job[1], 1)
        if isolated_input and os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass  # Group already exited.
        if process.poll() is None:
            process.kill()
            process.wait()
        raise
    finally:
        if job:
            job[0].CloseHandle(job[1])
        stopped.set()

    if streaming:
        for channel in range(2):
            output.write(channel, b"", final=True)
        return Capture(returncode, byte_count, None)
    return Capture(returncode, byte_count, (bytes(buffers[0]), bytes(buffers[1])))


def run_raw(argv: Sequence[str]) -> int:
    with launch(argv) as process:
        return process.wait()


def shell_status(returncode: int) -> int:
    if os.name != "nt" and returncode < 0:
        return 128 - returncode
    if os.name == "nt" and returncode >= 2**31:
        # SystemExit accepts a signed C int on Windows; retain the DWORD bit pattern.
        return returncode - 2**32
    return returncode
