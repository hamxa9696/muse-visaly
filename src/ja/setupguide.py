"""Agent-led setup guide (Bit 31).

One plain-words state machine shared by Claude Code/Codex, the app and docs.
The agent does technical work; the person only clicks Yes, signs in, or
copies a ready-made prompt. State lives in the candidate data folder.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import sys
from pathlib import Path

from .db import data_root

STEPS = [
    {
        "key": "computer", "icon": "💻", "title": "Check this computer",
        "plain": "Your helper checks this computer is ready. You do not need to do anything.",
        "who": "agent", "permission": None,
        "visual": ["💻  Your computer", "      ↓  helper checks", "✅  Ready"],
        "manual": ["Wait a moment.", "If a box asks a question, click Yes."],
        "prompt": "Set up Visaly for me. Read AGENTS.md and docs/SETUP-FOR-AGENTS.md in this project and follow them exactly. Do every technical step yourself. Only ask me to click Yes, sign in, or choose between simple options. Never ask me for a password, code or technical detail.",
    },
    {
        "key": "install", "icon": "📦", "title": "Put Visaly on this computer",
        "plain": "Your helper puts Visaly on this computer. This can take a few minutes.",
        "who": "agent", "permission": "Your computer may ask: allow this? Click Yes.",
        "visual": ["📦  Visaly", "      ↓  helper puts it here", "🏠  This computer"],
        "manual": ["Wait while Visaly is put on this computer.", "If a box asks a question, click Yes."],
        "prompt": "Install Visaly for me by following AGENTS.md and docs/SETUP-FOR-AGENTS.md. Run the correct installer for this computer yourself, wait until it finishes, fix simple problems yourself, and tell me only in plain words when it is ready or if I must click Yes or sign in.",
    },
    {
        "key": "writer", "icon": "✍️", "title": "Connect your writing helper",
        "plain": "Visaly uses Claude or Codex to write for you. You sign in yourself.",
        "who": "you", "permission": "A sign-in page may open. Sign in there. Never give your password to Visaly.",
        "visual": ["✍️  Claude or Codex", "      ↓  you sign in", "✅  Ready to write"],
        "manual": ["A sign-in page opens.", "Sign in as you normally do.", "Come back to Visaly."],
        "prompt": "Check whether Claude Code or Codex is ready for Visaly. If sign-in is needed, open the sign-in page for me and tell me in one simple sentence to sign in. Never ask for, read or type my password or code.",
    },
    {
        "key": "app", "icon": "🌐", "title": "Open Visaly",
        "plain": "Visaly opens in your browser. It stays on this computer.",
        "who": "agent", "permission": None,
        "visual": ["🌐  Your browser", "      ↓", "🏠  Visaly home page"],
        "manual": ["Look for the Visaly page in your browser.", "If you cannot see it, copy the help words below to Claude Code or Codex."],
        "prompt": "Start Visaly for me and open its home page in my browser. Check it answers. Tell me in plain words that it is open, or fix the problem yourself and try again.",
    },
    {
        "key": "extension", "icon": "🧩", "title": "Add Visaly to Chrome",
        "plain": "This lets Visaly fill forms in your own Chrome, where you are already signed in.",
        "who": "you", "permission": "Chrome will ask: allow Visaly on employer sites? Click Allow. You can turn this off any time.",
        "visual": ["🧩  Visaly in Chrome", "      ↓  you click Allow", "📝  Forms fill as they open"],
        "manual": ["Open the Visaly page in Chrome.", "Click Allow when Chrome asks.", "That is all."],
        "prompt": "Set up the Visaly Chrome extension for me from the extension folder in this project. Pair it with Visaly on this computer yourself. Then show me the one Allow button I must click, in plain words. Do not ask me for technical details.",
    },
    {
        "key": "about-you", "icon": "🙋", "title": "Tell Visaly about you",
        "plain": "Add your CV and answer a few simple questions. Visaly fills in the rest where it safely can.",
        "who": "you", "permission": None,
        "visual": ["🙋  You", "      ↓  your CV", "📄  Visaly knows your story"],
        "manual": ["Add your CV.", "Check the simple answers Visaly shows you.", "Change anything that is wrong."],
        "prompt": "Guide me through Visaly set-up one simple question at a time. Read my CV, fill in what it already says, and only ask me what you cannot safely work out. Explain every answer you worked out in plain words.",
    },
    {
        "key": "check", "icon": "✅", "title": "Final check",
        "plain": "Your helper checks everything works before you apply for a job.",
        "who": "agent", "permission": None,
        "visual": ["✅  Visaly", "✅  Writing helper", "✅  Chrome", "🎉  Ready"],
        "manual": ["Wait for the final check.", "You are ready when Visaly says Ready."],
        "prompt": "Run Visaly's health check and setup check for me. Fix simple problems yourself. Then tell me in plain words: Ready, or the one simple thing I must click or sign in to.",
    },
]
KEYS = [s["key"] for s in STEPS]

def system_name(value=None):
    value = (value or sys.platform).lower()
    if value.startswith("win"): return "windows"
    if value == "darwin": return "mac"
    return "other"

def _state_path(root=None):
    return Path(root or data_root()) / "setup-guide.json"

def load_state(root=None):
    try:
        data = json.loads(_state_path(root).read_text("utf-8"))
        done = [k for k in data.get("done", []) if k in KEYS]
    except Exception:
        done = []
    return {"done": done}

def save_state(done, root=None):
    path = _state_path(root); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"done": [k for k in KEYS if k in done]}, indent=1)+"\n", "utf-8")
    os.replace(tmp, path)
    try: os.chmod(path, 0o600)
    except OSError: pass
    return load_state(root)

def mark(key, root=None, done=True):
    if key not in KEYS: raise ValueError("Unknown setup step.")
    state = load_state(root)["done"]
    if done and key not in state: state.append(key)
    if not done and key in state: state.remove(key)
    return save_state(state, root)

def detected():
    return {
        "system": system_name(),
        "python_ready": sys.version_info >= (3, 11),
        "git_ready": bool(shutil.which("git")),
        "chrome_ready": bool(shutil.which("google-chrome") or shutil.which("chrome") or shutil.which("chromium")),
        "writer_ready": bool(shutil.which("claude") or shutil.which("codex")),
        "computer_name": platform.system(),
    }

def guide(root=None, facts=None):
    done = load_state(root)["done"]; facts = facts or detected()
    steps=[]
    for i,s in enumerate(STEPS):
        steps.append({**s, "number": i+1, "done": s["key"] in done,
                      "state": "done" if s["key"] in done else "next" if all(k in done for k in KEYS[:i]) else "later"})
    nxt = next((s for s in steps if not s["done"]), None)
    return {"system": facts.get("system"), "facts": facts, "steps": steps,
            "done_count": len(done), "total": len(STEPS), "ready": nxt is None,
            "next": nxt,
            "headline": "Visaly is ready." if nxt is None else f"Step {nxt['number']} of {len(STEPS)}: {nxt['title']}",
            "help_prompt": (nxt or STEPS[-1])["prompt"]}

def failure_prompt(step_key, problem=""):
    step = next((s for s in STEPS if s["key"] == step_key), STEPS[0])
    extra = f" The problem shown was: {problem.strip()[:300]}" if problem.strip() else ""
    return (f"Visaly set-up stopped at: {step['title']}.{extra} "
            "Please read AGENTS.md and docs/SETUP-FOR-AGENTS.md, work out what went wrong, "
            "fix it yourself if you safely can, and continue set-up. Only ask me to click Yes, "
            "sign in, or choose a simple option. Explain in plain words with no technical terms.")
