"""Log startup and background failures without including meeting text."""
import ctypes
import os
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path


def report(kind, value, tb):
    location = Path(os.environ.get("MOMENTO_DATA", Path(__file__).resolve().parents[1])) / "desktop-errors.log"
    try:
        with location.open("a", encoding="utf-8") as log:
            log.write(f"{datetime.now().isoformat()} {kind.__name__}\n")
            for frame in traceback.extract_tb(tb):
                log.write(f"{Path(frame.filename).name} {frame.name} {frame.lineno}\n")
    except OSError:
        pass
    if sys.stderr:
        traceback.print_exception(kind, value, tb)
    if threading.current_thread() is threading.main_thread():
        ctypes.windll.user32.MessageBoxW(0, f"{kind.__name__}. Check {location} or run Setup-Desktop.cmd.", "Momento", 16)


if __name__ == "__main__":
    sys.excepthook = report
    threading.excepthook = lambda args: report(args.exc_type, args.exc_value, args.exc_traceback)
    from meetings.app import main
    main()
