"""Animated word-by-word captions as an ASS file."""


def stamp(t):
    cs = int(round(max(t, 0) * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def safe(text):
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def build(segments, start, end, hook, watermark, font):
    head = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, "
        "Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Cap,{font},82,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,7,2,2,90,150,470,1\n"
        f"Style: Hook,{font},74,&H0000FFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,7,2,8,80,80,260,1\n"
        f"Style: Mark,{font},36,&H80FFFFFF,&H80FFFFFF,&H80000000,&H80000000,0,0,0,0,100,100,0,0,1,2,0,8,40,40,170,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    dur = end - start
    lines = []

    def event(a, b, style, text):
        lines.append(f"Dialogue: 0,{stamp(a)},{stamp(b)},{style},,0,0,0,,{text}")

    if hook:
        event(0, min(3.0, dur), "Hook",
              r"{\fad(80,200)\fscx60\fscy60\t(0,180,\fscx100\fscy100)}" + safe(hook).upper())
    if watermark:
        event(0, dur, "Mark", safe(watermark))
    words = [w for s in segments for w in s["words"] if w["end"] > start and w["start"] < end]
    words = [w for w in words if safe(w["word"])]
    groups, group = [], []
    for w in words:
        if group and (len(group) == 3 or w["start"] - group[-1]["end"] > 0.6):
            groups.append(group)
            group = []
        group.append(w)
    if group:
        groups.append(group)
    for gi, group in enumerate(groups):
        limit = groups[gi + 1][0]["start"] - start if gi + 1 < len(groups) else dur
        for i, w in enumerate(group):
            a = w["start"] - start
            b = group[i + 1]["start"] - start if i + 1 < len(group) else min(w["end"] - start + 0.25, limit)
            b = min(b, dur)
            if b - a < 0.02:
                continue
            text = [safe(x["word"]).upper() for x in group]  # upper-case words only: ASS tags are case-sensitive
            parts = [(r"{\c&H00FFFF&}" + t + r"{\c&HFFFFFF&}") if j == i else t for j, t in enumerate(text)]
            pop = r"{\fscx80\fscy80\t(0,100,\fscx100\fscy100)}" if i == 0 else ""
            event(max(a, 0), b, "Cap", pop + " ".join(parts))
    return head + "\n".join(lines) + "\n"
