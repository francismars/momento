"""First-run choices and readable explanations of the effective capture options."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QWidget, QFrame, QVBoxLayout, QHBoxLayout, QLabel,
                               QScrollArea, QPushButton, QButtonGroup)
from .design import button

# Sources are microphone, app audio, window preview and automatic frames.
GOALS = (
    ("Video or class", "Lecture", (False,True,False,False),
     "Understand a video without recording your room",
     "Choose the player or browser. For slides, turn on Window and Auto screenshots before starting.",
     "Ask “What did I miss?” while watching. Afterward, open Learn for study cards."),
    ("Meeting", "Meeting", (True,True,False,False),
     "Keep track of decisions and next steps",
     "Choose your call window. Test levels while someone speaks to check both sides of the call.",
     "Mark a decision during the call. Open Summary afterward and check names before sharing."),
    ("Podcast or interview", "Interview", (False,True,False,False),
     "Follow a conversation between several voices",
     "Choose the player. If you’re interviewing someone yourself, add Microphone. Set a speaker limit in Capture options.",
     "Open the transcript and select a speaker to correct a name or label."),
    ("Screen walkthrough", "Screen review", (False,True,True,True),
     "Connect spoken steps to what changed on screen",
     "Choose a demo window. For your own narration, use Microphone. Enable live screen context if you want AI to see the window.",
     "Open Learn for an illustrated tutorial. Ask → Visual history finds text in saved frames."),
    ("Voice note", "Voice note", (True,False,False,False),
     "Talk through an idea",
     "Use your microphone. You can speak without choosing a window or saving images.",
     "Give the idea a project tag in Capture options. Later, use Ask → Project timeline to find related notes."),
)


def label(text="",style="muted"):
    item=QLabel(text)
    item.setTextFormat(Qt.PlainText)
    item.setWordWrap(True)
    item.setObjectName(style)
    return item


def retention(options):
    if options.get("temporary_audio"):
        return "Recovery audio for 24 hours"
    return "Keep replay audio" if options.get("keep_audio") else "Delete audio after processing"


def sources(values):
    mic,app,screen,shots=values
    return "  ·  ".join(("Mic on" if mic else "Mic off","App audio on" if app else "App audio off",
                         "Window + auto screenshots" if screen and shots else "Window preview + manual shots" if screen else "Window off"))


def details(options):
    screen=options.get("capture_screen")
    captions=options.get("live_captions")
    def state(enabled):
        return "On" if enabled else "Off"
    limit=options.get("expected_speakers")
    speakers="Off" if not (options.get("capture_app") and options.get("speaker_labels")) else ("One narrator" if limit==1 else f"Up to {limit}" if limit else "Automatic")
    rows=[sources([options.get(k) for k in ("capture_mic","capture_app","capture_screen","auto_screenshots")]),
          retention(options), "",
          "Live captions  ·  "+state(captions),
          "App speaker labels  ·  "+speakers,
          "Match saved voices  ·  "+state(options.get("match_voices")),
          "Live AI summaries  ·  "+state(captions and options.get("live_ai")),
          "Live screen context  ·  "+state(screen and options.get("screen_context")),
          "Read text in saved images  ·  "+state(screen and options.get("read_screenshots")),
          "AI image descriptions  ·  "+state(screen and options.get("describe_images")),
          "AI notes after Stop  ·  "+state(options.get("write_notes")),
          "Audio rewind  ·  "+(f"{options['rewind']} seconds" if options.get("rewind") else "Off"),
          "", "The transcript and saved images stay in Library. App audio may include other tabs.",
          "These switches show what’s enabled. Optional AI uses local Ollama when available."]
    return "\n".join(rows)


class Guide(QScrollArea):
    model_checked=Signal(str)

    def __init__(self,owner):
        super().__init__()
        self.owner=owner
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        body=QWidget()
        self.setWidget(body)
        layout=QVBoxLayout(body)
        layout.setContentsMargins(26,14,26,12)
        box=QWidget()
        self.box=box
        layout.addWidget(box,0,Qt.AlignHCenter)
        main=QVBoxLayout(box)
        main.setSpacing(10)
        top=QHBoxLayout()
        top.addWidget(label("GET STARTED","eyebrow"),1)
        top.addWidget(button("Import a file",owner._import))
        top.addWidget(button("Open Library",owner._browse))
        main.addLayout(top)
        main.addWidget(label("What would you like to remember?","pageTitle"))
        main.addWidget(label("Momento turns speech into searchable notes. Pick a starting point, check your sources, then press Start."))
        group=QHBoxLayout()
        group.setSpacing(16)
        choices=QVBoxLayout()
        self.goals=QButtonGroup(self)
        for i,(name,*_) in enumerate(GOALS):
            choice=QPushButton(name)
            choice.setObjectName("goal")
            choice.setCheckable(True)
            self.goals.addButton(choice,i)
            choices.addWidget(choice)
        self.goals.button(0).setChecked(True)
        self.goals.idClicked.connect(self.refresh)
        choices.addStretch()
        group.addLayout(choices)
        card=QFrame()
        card.setObjectName("card")
        right=QVBoxLayout(card)
        right.setContentsMargins(18,16,18,16)
        right.setSpacing(10)
        self.title=label(style="cardTitle")
        self.inputs=label(style="annotation")
        self.inputs.setMinimumHeight(40)
        self.before=label()
        self.after=label()
        for item in (self.title,self.inputs,self.before,self.after):
            right.addWidget(item)
        right.addStretch()
        self.review=button("Review recording setup",self.apply,"primary")
        right.addWidget(self.review,0,Qt.AlignLeft)
        group.addWidget(card,1)
        main.addLayout(group)
        main.addWidget(label("YOUR DEFAULTS   /   SELECT A SECTION TO CHANGE IT","eyebrow"))
        self.links=[]
        for title,section in (("Speech",2),("Saved images",1),("AI notes",3),("Storage && privacy",0)):
            row=QHBoxLayout()
            link=button(title,lambda _,s=section:self.configure(s))
            link.setMinimumWidth(146)
            row.addWidget(link)
            status=label()
            row.addWidget(status,1)
            self.links.append(status)
            main.addLayout(row)
        foot=QHBoxLayout()
        self.model_status=label("Optional AI uses local Ollama. You can record and transcribe without it.")
        foot.addWidget(self.model_status,1)
        self.check_model=button("Check local AI",self.check_ai,"secondary")
        self.model_checked.connect(self.show_ai)
        foot.addWidget(self.check_model)
        main.addLayout(foot)
        main.addWidget(label("FIND IT LATER","eyebrow"))
        main.addWidget(label("Search Library by words or meaning. Use Ask to revisit a topic across recordings, compare two meetings or read your daily digest. Follow-ups holds your reminders."))
        layout.addStretch()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.box.setFixedWidth(min(920,max(300,self.viewport().width()-56)))

    def check_ai(self):
        import threading
        self.check_model.setEnabled(False)
        self.model_status.setText("Looking for the notes model in local Ollama…")
        def check():
            from .notes import ollama_status, MODEL
            try:
                ok,_=ollama_status()
                if not ok:
                    message=f"Start Ollama and install {MODEL} for AI notes. Basic notes still work."
                else:
                    message=f"Ollama lists {MODEL}. Use Test notes in AI notes to try a sample."
            except Exception:
                message="Could not check Ollama. You can still record and transcribe."
            try:
                self.model_checked.emit(message)
            except RuntimeError:
                pass  # The user closed the window during the check.
        threading.Thread(target=check,daemon=True).start()

    def show_ai(self,message):
        self.model_status.setText(message)
        self.check_model.setEnabled(True)

    def refresh(self):
        w=self.owner
        _,mode,default,title,before,after=GOALS[self.goals.checkedId()]
        saved=w.settings["source_presets"].get(mode)
        self.title.setText(title if not saved else f"{mode} with your saved sources")
        self.inputs.setText(("Saved  ·  " if saved else "Suggested  ·  ")+sources(saved or default))
        self.before.setText(before if not saved else "Review your sources before recording. You can change them in setup. Momento remembers them for this format.")
        self.after.setText(after)
        self.review.setEnabled(not (w.session or w._busy))
        self.review.setText("Recording in progress" if w.session else "Wait for saving" if w._busy else "Review recording setup")
        s=w.settings
        def state(value):
            return "on" if value else "off"
        self.links[0].setText(f"Live captions {state(s['live_captions'])}  ·  Speaker labels {state(s['speaker_labels'])}")
        self.links[1].setText(f"Read text {state(s['read_screenshots'])}  ·  AI descriptions {state(s['describe_images'])} when images are saved")
        self.links[2].setText(f"Live summaries {state(s['live_ai'] and s['live_captions'])}  ·  Notes after Stop {state(s['write_notes'])}")
        self.links[3].setText(retention(dict(s,temporary_audio=s["temporary_audio"] and not s["keep_audio"]))+
                              "  ·  Windows protection for text and images "+state(s["protect_library"]))

    def configure(self,section):
        self.owner._show_page(2)
        self.owner.settings_group.setCurrentIndex(section)
        self.owner.statusBar().showMessage("Save settings to return to the guide.",5000)
        self.owner._return_to_guide=True
        self.owner.save_preferences.setText('Save and return to Guide')

    def apply(self):
        w=self.owner
        if w.session or w._busy or w._starting:
            return
        _,mode,*_=GOALS[self.goals.checkedId()]
        w._set_mode(mode)
        w._show_page(0)


def show_activity(owner):
    """Keep pause and stop accessible while the user checks the current session."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog
    from .inference import snapshot
    panel=getattr(owner,"activity_panel",None)
    if panel is not None:
        panel.raise_()
        return
    session=owner.session
    panel=QDialog(owner)
    owner.activity_panel=panel
    panel.setWindowTitle("What’s in use?")
    panel.setAttribute(Qt.WA_DeleteOnClose)
    layout=QVBoxLayout(panel)
    activity=label(style="annotation")
    layout.addWidget(activity)
    settings=label(details(session.options),"")
    layout.addWidget(settings)
    layout.addWidget(button("Close",panel.close),0,Qt.AlignRight)
    panel.resize(420,420)
    timer=QTimer(panel)

    def update():
        if owner.session is not session or owner._busy:
            panel.close()
            return
        stats=snapshot()
        status="Paused · capture suspended" if session.paused else "Recording"
        speech="Transcribing" if stats["speech"] else "Speech engine idle"
        task=stats["task"]
        ai=f"{task} · {int(stats['elapsed'])}s" if task else "Local AI idle"
        activity.setText(f"{status}\n{speech}  ·  {ai}")

    def release():
        timer.stop()
        owner.activity_panel=None

    timer.timeout.connect(update)
    panel.finished.connect(release)
    timer.start(500)
    panel.show()
    update()
