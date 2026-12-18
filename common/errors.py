"""One way to report a failure, so every error in the console says WHAT broke, during WHICH step, and WHERE.

    [chat] FAILED while understanding the question
           AttributeError: module 'backend.retrieval.query_router' has no attribute 'understand'
           at  backend/ai/answer.py:23 in route
           via backend/chat/stream.py:88 in _answer

Only this project's own files are listed (not Python's or the libraries'), innermost first, so the first
"at" line is the file to open. Officers only ever see a short message; the details go to the console.
"""
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _project_frames(exc: BaseException) -> list[str]:
    """'file:line in function' for each frame inside this project, innermost first."""
    frames = []
    for fr in traceback.extract_tb(exc.__traceback__):
        path = Path(fr.filename).resolve()
        if ROOT in path.parents and ".venv" not in path.parts:
            frames.append(f"{path.relative_to(ROOT).as_posix()}:{fr.lineno} in {fr.name}")
    return frames[::-1]


def short(exc: BaseException) -> str:
    """One line: 'TypeError: message (at preprocessing/extractors.py:88 in read_pdf)'."""
    first = (str(exc).splitlines() or [""])[0][:250]
    frames = _project_frames(exc)
    return f"{type(exc).__name__}: {first}" + (f" (at {frames[0]})" if frames else "")


def report(area: str, exc: BaseException, step: str = "") -> None:
    """Print a failure to the console: area, step, error and the project files it went through."""
    lines = [f"[{area}] FAILED" + (f" while {step}" if step else ""),
             f"{type(exc).__name__}: {(str(exc).splitlines() or [''])[0][:500]}"]
    for i, frame in enumerate(_project_frames(exc)[:6]):
        lines.append(("at  " if i == 0 else "via ") + frame)
    print("\n       ".join(lines), flush=True)
