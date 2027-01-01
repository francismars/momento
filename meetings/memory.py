"""On-demand local retrieval over saved, non-trash recordings."""
from collections import Counter
import re
from . import store, semantic, insights
from .edits import load_capture_segments


def clock(t):
    return f"{int(t)//60:02}:{int(t)%60:02}"


def projects(meta):
    return [str(tag).strip() for tag in meta.get("tags",[]) if tag and str(tag).casefold()!="favorite"]


def recordings(day="",project=""):
    for folder in store.list_meetings():
        try:
            meta = store.read_json(folder/"meeting.json")
            if meta.get("state") in {"recording","processing","trash"}:
                continue
            date = str(meta.get("started") or folder.name)[:10]
            if day and date != day:
                continue
            if project and project.casefold() not in {p.casefold() for p in projects(meta)}:
                continue
            yield folder, meta, date
        except (OSError,ValueError,TypeError,AttributeError):
            continue


def source(folder, meta, date, row):
    return dict(row, folder=folder, title=str(meta.get("title") or folder.name),
                date=date, project=", ".join(projects(meta)))


def digest(day="",project=""):
    groups = []
    for folder,meta,date in recordings(day,project):
        items = []
        if not meta.get("notes_stale"):
            items = [dict(start=h["time"],speaker=h["kind"],text=h["text"])
                     for h in meta.get("highlights",[]) if h.get("kind") in ("Action","Decision","Finding")]
        notes = [dict(start=m.get("time",0),speaker="My note",text=m["text"])
                 for m in meta.get("moments",[]) if m.get("kind") in ("note","personal") and m.get("text")]
        if not items:
            try:
                segments = load_capture_segments(folder)
                items = [dict(start=h["time"],speaker=h["kind"],text=h["text"])
                         for h in insights.highlights(segments,[])]
                if not items and not notes:
                    items = insights.combined_sources(segments,meta)[:1]
            except (OSError,ValueError,TypeError):
                pass
        items.extend(notes)
        if not items:
            items = [dict(start=0,speaker="Recording",text="No saved text")]
        groups.extend(source(folder,meta,date,r) for r in sorted(items,key=lambda r:r["start"]))
    groups.sort(key=lambda r:(r["date"],r["folder"].name,r["start"]))
    counts = Counter(r["speaker"] for r in groups)
    def count(n,label):
        return f"{n} {label}" + ("" if n==1 else "s")
    summary = "   ·   ".join([count(len({r["folder"] for r in groups}), "recording"),
                             count(counts["Decision"],"decision"), count(counts["Action"],"action"),
                             count(counts["My note"],"note")])
    for kind in ("Decision","Action","Finding","My note"):
        pair = next(((i,r) for i,r in reversed(list(enumerate(groups,1))) if r["speaker"]==kind),None)
        if pair:
            i,row = pair
            summary+=f'\n[{i}] Latest {kind.lower()} · {row["text"][:230]}'
    if not groups:
        summary = "No saved recordings match this date and project."
    return summary,groups


def retrieve(question,project="",cancelled=lambda:False,folders=None):
    from .live_mind import content_words
    from .settings import load_settings
    persist = load_settings().get("persist_vectors",False)
    q = semantic.vector(question)
    terms = content_words(question)
    phrases = question.casefold().strip()
    hits = []
    for folder,meta,date in recordings(project=project):
        if cancelled():
            return []
        if folders is not None and folder not in folders:
            continue
        try:
            rows = insights.combined_sources(load_capture_segments(folder),meta)
        except (OSError,ValueError,TypeError):
            continue
        if folders is not None and len(folders)==1 and rows and re.fullmatch(
                r"(?:please )?(?:summari[sz]e|recap|give me a summary)(?: (?:this|the)(?: recording| meeting| call)?)?[.!?]*",phrases):
            # Spread the answer budget across the recording, including the end.
            return [source(folder,meta,date,rows[i]) for i in
                    sorted({round(k*(len(rows)-1)/14) for k in range(15)})]
        labels = " ".join([str(meta.get("title","")),*projects(meta)])
        title_hits = len(terms & content_words(labels))
        matches = []
        texts=(" ".join(r["text"] for r in rows[i:i+5]) for i in range(0,len(rows),5))
        vectors=semantic.block_vectors(folder,texts,persist,cancelled) if q is not None else (None for _ in texts)
        for block_index,vec in enumerate(vectors):
            i=block_index*5
            if cancelled():
                return []
            block = rows[i:i+5]
            similarity = float(vec @ q) if vec is not None else 0
            for row in block:
                text = row["text"]
                overlap = len(terms & content_words(text))
                exact = int(phrases in text.casefold())
                if not (exact or overlap or title_hits or similarity>=.34):
                    continue
                score = exact + (overlap+.4*title_hits)/max(1,len(terms)) + max(0,similarity)
                matches.append((score,source(folder,meta,date,row)))
        if cancelled():
            return []
        hits.extend(sorted(matches,key=lambda h:-h[0])[:5])
    # Rerank actual passages so the relevant phrase wins over a nearby turn.
    shortlist = sorted(hits,key=lambda h:-h[0])[:90]
    def rank(hit):
        score,r = hit
        v = semantic.vector(r["text"]) if q is not None else None
        return score + (float(v@q) if v is not None else 0)
    return [r for _,r in sorted(shortlist,key=rank,reverse=True)[:30]]


def answer(question,project="",cancelled=lambda:False,folders=None,on_sources=None):
    from .intelligence import claims
    rows = retrieve(question,project,cancelled,folders)
    if not rows:
        return "No matching sources found.",[]
    if on_sources and not cancelled():
        on_sources(rows)
    if cancelled():
        return "",[]
    sample = [dict(r,speaker=f'{r["date"]} • {r["title"]} • {r.get("speaker","")}',text=r["text"][:360])
              for r in rows[:15]]
    try:
        facts = claims(sample,question,context="Answer the exact question, not a generic action summary. When asked when, explicitly include the stated day or date. When asked who, include the stated name. Distinguish separate projects.")
    except Exception:
        return "Local AI unavailable. Ranked excerpts appear below.",rows
    def citation(fact):
        i = fact["source"]
        quote = rows[i]["text"]
        text = fact["text"]
        if quote.casefold() not in text.casefold():
            text += f'\n“{quote[:400]}”'
        return f"[{i+1}] {rows[i]['title']} · {clock(rows[i]['start'])}\n{text}"
    body = "\n\n".join(citation(f) for f in facts[:8])
    return body or "No supported answer. Review the closest excerpts.",rows


ACTION = re.compile(r"\b(click|choose|select|open|press|enter|install|save|type|drag|create|run|enable|disable|add|set|configure|first|next|finally|clique|abra|selecione)\b",re.I)


def guide(view,study):
    """Extract source-linked steps or cloze questions, even without an LLM."""
    segments = view["segments"]
    shots = view["shots"]
    examples = []
    seen = set()
    for row in segments:
        t = row.get("start",0)
        for sentence in re.split(r"(?<=[.!?])\s+",row.get("text","")):
            sentence = " ".join(sentence.split())
            if len(sentence.split())<3 or sentence.casefold() in seen:
                continue
            if not study and not ACTION.search(sentence):
                continue
            prompt = sentence
            answer = ""
            if study:
                words = re.findall(r"\b[\w-]{4,}\b|\d+(?:\.\d+)?%?",sentence)
                candidates = [s for s in words if s.casefold() in insights.content_words(sentence) or s[0].isdigit()]
                if not candidates:
                    continue
                answer = max(candidates,key=lambda s:(s[0].isdigit(),s[0].isupper() and not sentence.startswith(s),len(s)))
                prompt = re.sub(r"(?<!\w)"+re.escape(answer)+r"(?!\w)","____",sentence,flags=re.I)
            seen.add(sentence.casefold())
            nearest = min(range(len(shots)),key=lambda i:abs(shots[i]["time"]-t),default=None)
            if nearest is not None and abs(shots[nearest]["time"]-t)>10:
                nearest = None
            examples.append((t,prompt,answer,nearest))
            if len(examples)>=24:
                return examples
    if not study and not examples:
        examples = [(s["time"],s["description"],"",i) for i,s in enumerate(shots) if s.get("description")][:24]
    return examples

def compare_recent(project=""):
    """Keep quotes linked to original times. Never infer completion from silence."""
    captures=sorted(recordings(project=project),
                    key=lambda r:(str(r[1].get("started","")),r[0].name),reverse=True)
    if len(captures)<2:
        return "Choose a project with at least two recordings.",[]
    rows=[]
    summary=[]
    for label,(folder,meta,date) in zip(("Latest","Previous"),captures):
        items=[] if meta.get("notes_stale") else meta.get("highlights",[])
        items=[h for h in items if h.get("kind") in ("Decision","Action","Finding")]
        if not items:
            items=insights.highlights(load_capture_segments(folder),[])
        start=len(rows)
        for h in items[:8]:
            rows.append(source(folder,meta,date,dict(start=h["time"],speaker=h["kind"],text=h.get("quote") or h["text"])))
        refs=" ".join(f"[{i+1}]" for i in range(start,len(rows)))
        summary.append(f'{label} · {date} · {meta.get("title",folder.name)}  {refs or "No highlights"}')
    return "\n".join(summary),rows

def visual_search(query,project="",folders=None,cancelled=lambda:False):
    """Match saved visual evidence only. Never borrow words from nearby speech."""
    from .live_mind import content_words
    from . import vault
    from io import BytesIO
    phrase=query.casefold().strip()
    terms=content_words(query)
    vector=semantic.vector(query) if phrase else None
    hits=[]
    for folder,meta,date in recordings(project=project):
        if folders is not None and folder not in folders:
            continue
        for shot in meta.get("screenshots",[]):
            if cancelled():
                return "",[]
            if shot.get("blank"):
                continue
            text=" · ".join(filter(None,[shot.get("description"),shot.get("ocr")]))
            score=0.
            if phrase:
                if not text:
                    continue
                score=2.*(phrase in text.casefold())+len(terms & content_words(text))/max(1,len(terms))
                if vector is not None and score<1:
                    candidate=semantic.vector(text)
                    if candidate is not None:
                        score+=max(0.,float(candidate@vector))
                if score<.32:
                    continue
            row=source(folder,meta,date,dict(start=shot.get("time",0),speaker="Screen",
                       text=text[:500] or "Saved frame without description"))
            hits.append((score,date,row,shot.get("file","")))
    results=[]
    for _,_,row,filename in sorted(hits,key=lambda h:(h[0],h[1],h[2]["start"]),reverse=True)[:40]:
        if cancelled():
            return "",[]
        if filename:
            try:
                root=(row["folder"]/"screenshots").resolve()
                path=(root/filename).resolve()
                if root.parent==row["folder"].resolve() and path.parent==root and path.suffix.lower() in (".png",".jpg",".jpeg",".webp"):
                    with vault.open_image(path) as image:
                        image.thumbnail((180,106))
                        buffer=BytesIO()
                        image.convert("RGB").save(buffer,"JPEG")
                        row["preview"]=buffer.getvalue()
            except Exception:
                pass
        results.append(row)
    return (f"Showing {len(results)} of {len(hits)} saved frames. Search uses descriptions and visible text." if hits
            else "No matching frames. Try another term or describe saved screenshots from More."),results

def briefing(project="",collection=False,cancelled=lambda:False):
    from .moments import load_reminders
    captures=sorted(recordings(project=project),key=lambda r:str(r[1].get("started",r[2])),reverse=True)
    reminders=load_reminders()
    results=[]
    previous={}
    changes=[]
    date_words=re.compile(r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|\d{1,4}[-/]\d{1,2}(?:[-/]\d{1,4})?)\b",re.I)
    for folder,meta,date in (captures if collection else captures[:8]):
        if cancelled():
            return "",[]
        items=[] if meta.get("notes_stale") else meta.get("highlights") or []
        if not items:
            try:
                items=insights.highlights(load_capture_segments(folder),[])
            except (OSError,ValueError,TypeError):
                continue
        def add(kind,at,text):
            results.append(source(folder,meta,date,dict(start=at,text=text,speaker=kind,
                                  capture_id=meta.get("id",""),started=meta.get("started",""))))
        known=set()
        for reminder in reminders:
            if meta.get("id") and reminder.get("capture_id")==meta["id"]:
                known.add(reminder.get("time",0))
                if not reminder.get("done"):
                    add("Open reminder",reminder.get("time",0),reminder["text"])
        for h in items:
            kind=h["kind"]
            if kind not in ("Decision","Action","Finding") or h["time"] in known:
                continue
            text=h.get("quote") or h["text"]
            add(kind,h["time"],text)
            dates=date_words.findall(text.casefold())
            if dates and kind in ("Action","Decision"):
                key=(kind,date_words.sub("",re.sub(r"\s+"," ",text.casefold())).strip())
                if key in previous:
                    pair,other,idx=previous[key]
                    if other!=folder and pair!=dates:
                        changes.append(f"Check dates in [{idx}] and [{len(results)}].")
                previous[key]=dates,folder,len(results)
        if not collection:
            for note in meta.get("moments",[]):
                if note.get("kind") in ("personal","note") and note.get("text"):
                    add("My note",note.get("time",0),note["text"])
    if collection:
        results.sort(key=lambda r:r["speaker"])
        counts=Counter(r["speaker"] for r in results)
        return "   ·   ".join(f"{n} {kind}" for kind,n in counts.items()) or "No highlights yet.",results
    summary=[f"Last {min(8,len(captures))} recordings · verify commitments with their sources."]
    for kind in ("Open reminder","Decision","Action","Finding"):
        match=next(((i,r) for i,r in enumerate(results,1) if r["speaker"]==kind),None)
        if match:
            i,row=match
            summary.append(f'{kind} [{i}]  {row["text"][:150]}')
    return "\n".join(summary+changes[:3]),results


def redact_copy(text):
    text=re.sub(r"(?i)\b[\w.%+-]+@[\w.-]+\.[a-z]{2,}\b","[email]",text)
    text=re.sub(r"(?i)https?://\S+","[link]",text)
    return re.sub(r"(?<!\w)\+?\d(?:[ ().-]*\d){8,14}(?!\w)","[number]",text)
