"""previs-pro temp voiceover: Chinese TTS per dialogue line (edge-tts), distinct voice per character.
Voices from sets.json actors[*].voice = {"voice":"zh-CN-XiaoyiNeural","rate":"-5%","pitch":"+10Hz"}.
Writes PROJECT/audio/<SHOT>_<i>.wav + manifest.json {key:{dur}} (durations feed timing.py).
usage: python tts.py PROJECT_DIR   (needs `edge-tts` on PATH or EDGE_TTS env pointing to the binary)"""
import json, os, sys, subprocess, shutil
P = sys.argv[1]; d = json.load(open(os.path.join(P, "director.json"))); sets = json.load(open(os.path.join(P, "sets.json")))
EXE = os.environ.get("EDGE_TTS") or shutil.which("edge-tts") or "edge-tts"
A = os.path.join(P, "audio"); os.makedirs(A, exist_ok=True)
mf = os.path.join(A, "manifest.json"); man = json.load(open(mf)) if os.path.exists(mf) else {}
for sh in d["shots"]:
    for i, ln in enumerate(sh.get("dialogue", [])):
        key = f'{sh["id"]}_{i}'; v = sets["actors"][ln["char"]].get("voice", {})
        sig = f'{v}|{ln["line"]}|{ln.get("delivery","")}'
        wav = os.path.join(A, key + ".wav")
        if man.get(key, {}).get("sig") == sig and os.path.exists(wav): continue
        mp3 = os.path.join(A, key + ".mp3")
        rate = ln.get("rate", v.get("rate", "+0%")); pitch = v.get("pitch", "+0Hz")
        subprocess.run([EXE, "--voice", v.get("voice", "zh-CN-XiaoxiaoNeural"), f"--rate={rate}", f"--pitch={pitch}",
                        "--text", ln["line"], "--write-media", mp3], check=True, capture_output=True)
        # trim leading/trailing silence so timing is honest
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp3, "-af",
                        "silenceremove=start_periods=1:start_threshold=-45dB,areverse,silenceremove=start_periods=1:start_threshold=-45dB,areverse",
                        "-ar", "48000", "-ac", "1", wav], check=True)
        dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", wav]).decode())
        man[key] = dict(dur=round(dur, 3), sig=sig, char=ln["char"], line=ln["line"]); os.remove(mp3)
        print(key, ln["char"], f"{dur:.2f}s", ln["line"])
json.dump(man, open(mf, "w"), ensure_ascii=False, indent=1)
