"""Voice probe: speak vendor questions with Microsoft's free Tamil voices (edge-tts), hear them back with our Whisper,
and check the agent still gives the SAME answer as for the typed question. Prints every question whose meaning was lost
on the way, with what Whisper heard - those words go into tanglish_normalizer.fix_voice_words / VOICE repairs.

Read-only (questions only, vendor 2). Audio stays in memory and is never saved. Needs internet for edge-tts.

    python tests/voice_probe.py            # all questions, both voices
    python tests/voice_probe.py --quick    # first 10, one voice
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

VOICES = ["ta-IN-PallaviNeural", "ta-IN-ValluvarNeural"]
VENDOR = 2

# (agent, question as the vendor would say it in Tamil)
QUESTIONS = [
    ("hr", "நம்மகிட்ட எத்தனை ஸ்டாஃப் இருக்காங்க"),
    ("hr", "என்கிட்ட வேலை செய்றவங்க எத்தனை பேர்"),
    ("hr", "ஸ்டாஃப் லிஸ்ட் காட்டு"),
    ("hr", "இன்னைக்கு யார் யார் வந்திருக்காங்க"),
    ("hr", "இன்னைக்கு யார் வரல"),
    ("hr", "இன்னைக்கு யாரு லீவு"),
    ("hr", "எத்தனை வேலை போஸ்ட் போட்டிருக்கேன்"),
    ("hr", "அப்ளை பண்ணவங்க லிஸ்ட் காட்டு"),
    ("hr", "ஷார்ட்லிஸ்ட் ஆனவங்க எத்தனை பேர்"),
    ("hr", "இந்த மாசம் அட்டெண்டன்ஸ் ரிப்போர்ட்"),
    ("sales", "இன்னைக்கு சேல்ஸ் எவ்வளவு"),
    ("sales", "இன்னைக்கு எவ்வளவு வியாபாரம் ஆச்சு"),
    ("sales", "இந்த மாசம் எவ்வளவு சேல்ஸ்"),
    ("sales", "போன மாசம் இந்த மாசம் கம்பேர் பண்ணு"),
    ("sales", "எது அதிகமா விக்குது"),
    ("sales", "எது கம்மியா விக்குது"),
    ("sales", "என் ரேட்டிங் என்ன"),
    ("sales", "மோசமான ரிவ்யூ காட்டு"),
    ("sales", "இன்னைக்கு எத்தனை பில்"),
    ("sales", "நேத்து சேல்ஸ் எவ்வளவு"),
    ("accounting", "பெண்டிங் பில்ஸ் எவ்வளவு"),
    ("accounting", "சம்பளம் பாக்கி எவ்வளவு"),
    ("accounting", "ஒவ்வொரு ஸ்டாஃப்க்கும் சம்பளம் எவ்வளவு"),
    ("accounting", "கேஷ் எவ்வளவு யுபிஐ எவ்வளவு"),
    ("admin", "என் கடை வெரிஃபை ஆயிடுச்சா"),
    ("admin", "எத்தனை வாக் இன்"),
    ("admin", "எத்தனை ஃபாலோவர்ஸ் இருக்காங்க"),
    ("admin", "என் பிளான் எப்போ முடியும்"),
    ("secretary", "மெனுல எத்தனை டிஷ் இருக்கு"),
    ("secretary", "இப்போ என்ன ஆஃபர் இருக்கு"),
    ("secretary", "கடை எப்போ திறக்கும்"),
    ("secretary", "கடை அட்ரஸ் சொல்லு"),
    ("secretary", "சிக்கன் பிரியாணி விலை என்ன"),
    ("secretary", "என் கடை பேர் என்ன"),
    ("secretary", "மெனு காட்டு"),
]


async def _speak(voice: str, text: str) -> bytes:
    import edge_tts
    out = bytearray()
    async for chunk in edge_tts.Communicate(text, voice).stream():
        if chunk.get("type") == "audio":
            out += chunk["data"]
    return bytes(out)


def main() -> int:
    os.environ.setdefault("SLM_UNRECOGNIZED_LOG", os.devnull)      # probe questions are not the vendor's own
    quick = "--quick" in sys.argv
    import voice_stt
    from secretary import Secretary
    if not voice_stt.load():
        print("Whisper is not available:", voice_stt.status())
        return 2
    first = lambda a: (a or "").split("\n")[0][:60]
    qs = QUESTIONS[:10] if quick else QUESTIONS
    voices = VOICES[:1] if quick else VOICES
    lost, n, t0 = [], 0, time.time()
    for role, q in qs:
        want = first(Secretary(VENDOR, role).ask(q, lang="ta"))
        for v in voices:
            n += 1
            try:
                audio = asyncio.run(_speak(v, q))
                heard = voice_stt.transcribe(audio, "ta", VENDOR)
            except Exception as e:
                print(f"SKIP {v} {q}: {e}")
                continue
            text = heard.get("text") or ""
            got = first(Secretary(VENDOR, role).ask(text, lang="ta")) if text else ""
            ok = got == want
            print(f"{'OK  ' if ok else 'LOST'} [{role}] {q}\n      {v.split('-')[2]} heard: {heard.get('heard', text)!r}"
                  + ("" if ok else f"\n      got: {got!r}\n      want: {want!r}"))
            if not ok:
                lost.append({"role": role, "said": q, "voice": v, "heard": heard.get("heard", text), "cleaned": text})
    print(f"\nRESULT: {n - len(lost)}/{n} kept their meaning in {time.time() - t0:.0f}s")
    if lost:
        print(json.dumps(lost, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
