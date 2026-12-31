"""Run in a fresh process on Windows. Synthetic data only, no device access."""
import os
import tempfile
import time


def measure():
    from meetings import app, store, semantic
    qt = app.QApplication([])
    app.QSystemTrayIcon.show = lambda *_: None
    for name in ("refresh_windows", "_start_hotkeys", "_warmup_speech", "_refresh_setup_preview"):
        setattr(app.MainWindow, name, lambda *_: None)
    semantic.model = lambda: None
    window = app.MainWindow()
    window.setAttribute(app.Qt.WA_DontShowOnScreen)
    window.resize(1200, 820)
    window.show()
    window._search_id += 1
    window._show_page(0)
    window._set_recording_ui(True)
    qt.processEvents()
    folder = store.new_meeting_dir("Synthetic")
    rows = [dict(start=i*3, end=i*3+2.9, speaker=f"Speaker {i//3%2+1}",
                 text=f"Update number {i} on the latest team discussion. We need to review our roadmap for the coming year.")
            for i in range(2400)]
    lines = [f"[{i*3//60:02}:{i*3%60:02}] {row['speaker']}: {row['text']}" for i,row in enumerate(rows)]
    store.write_json(folder/"meeting.json",dict(title="Synthetic planning",duration_seconds=7200,
                                                started="2026-02-02",mode="Meeting"))
    store.write_json(folder/"transcript.json",rows)
    store.write_text(folder/"transcript.txt","\n".join(lines))

    def timed(action):
        start=time.perf_counter()
        action()
        qt.processEvents()
        return round((time.perf_counter()-start)*1000)

    print("Visible caption updates (ms)",[timed(lambda: window.replace_transcript(
        dict(lines=lines[:n],draft_from=7190))) for n in (2398,2399,2400)])
    window._set_recording_ui(False)
    window.pages.setCurrentIndex(1)
    item=app.QListWidgetItem("Demo")
    item.setData(app.Qt.UserRole,str(folder))
    window.library_list.addItem(item)
    window.library_list.setCurrentItem(item)
    qt.processEvents()
    start=time.perf_counter()
    print("Open through first event pass (ms)",timed(lambda: window._show_library_item(item)))
    while getattr(window,"_opening",None):
        if time.perf_counter()-start>30:
            raise TimeoutError("Reader timed out")
        qt.processEvents()
        time.sleep(.002)
    qt.processEvents()
    print("Reader ready (ms)",round(1000*(time.perf_counter()-start)))
    print("Visible / total cards",len(window._chapter_widgets),len(window._library_view["chapters"]))
    print("Playback at 0, 3600, 7100 seconds (ms)",[timed(lambda: window._position(t*1000)) for t in (0,3600,7100)])
    print("Search (ms)",timed(lambda: window.library_find.setText("number 1390")))


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as profile:
        os.environ["MOMENTO_DATA"]=profile
        measure()
