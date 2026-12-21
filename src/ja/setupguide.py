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

from . import desktop, hosts
import sys
from pathlib import Path

from .db import data_root

STEPS = [
    {
        "key": "computer", "icon": "💻", "title": "Check this computer",
        "plain": "Visaly checks this computer is ready. If something is missing, this step says the one thing to do.",
        "who": "agent", "permission": None,
        "visual": ["💻  Your computer", "      ↓  helper checks", "✅  Ready"],
        "manual": ["If this step asks you to install Chrome, install it, then click \u201cI did it \u2014 check again\u201d.", "If a box asks a question, click Yes."],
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
        "plain": "Visaly opens in its own window on this computer. It stays on this computer.",
        "who": "agent", "permission": None,
        "visual": ["🪟  Visaly window", "      ↓", "🏠  Visaly home page"],
        "manual": ["Look for the Visaly window on this computer.", "If you cannot see it, copy the help words below to Claude Code or Codex."],
        "prompt": "Start Visaly for me and open its window on this computer. Check it answers. Tell me in plain words that it is open, or fix the problem yourself and try again.",
    },
    {
        "key": "extension", "icon": "🧩", "title": "Add Visaly to Chrome",
        "plain": "This lets Visaly fill forms in your own Chrome, where you are already signed in.",
        "who": "you", "permission": "Chrome asks for a few clicks only you can make, one at a time below. The last one is Allow. You can turn Allow off any time.",
        "visual": ["🧩  Visaly in your Chrome", "      ↓  one screen, pictures never swap", "📝  Forms fill as they open"],
        "manual": ["Click “Get the folder ready”. Visaly makes a folder in your Downloads. It is named Visaly-extension. You will see “✓ Your folder is ready.”", "If Visaly asks which Chrome profile you use for job sites, pick it.", "Click “Open Manage extensions in my Chrome”.", "Turn ON “Developer mode”. Top right corner.", "Click “Load unpacked”. Top left. A window opens.", "Click Downloads on the left. Pick the folder named Visaly-extension. Click “Select Folder” one time. Can't see it? Press Ctrl+V in the bottom box, then Enter.", "The Visaly app shows you a code here on this screen. The code is in the box below. Click “Copy the code”. Go to the extension page. Chrome opened it for you. Paste the code in the box there. Click “Check and save code”.", "Click “Allow Visaly on employer sites”. Then click Allow."],
        "prompt": "Set up Visaly in my Chrome for me. Read AGENTS.md and docs/SETUP-FOR-AGENTS.md in this project and follow them. Do every technical step yourself. Show me each click only I can make, one at a time, in super simple words: click “Get the folder ready” (Visaly makes a folder in my Downloads; it is named Visaly-extension), pick my Chrome profile if Visaly asks, click “Open Manage extensions in my Chrome”, turn ON “Developer mode” (top right corner), click “Load unpacked” (top left; a window opens), click Downloads on the left, pick the folder named Visaly-extension and click “Select Folder” one time, the Visaly app shows me a code here on its screen, in the highlighted box, so I can click “Copy the code”, then go to the extension page Chrome opened for me, paste the code in the box there and click “Check and save code”, wait for the green “Code saved” message, then click Continue, then click “Allow Visaly on employer sites” and Allow. Chrome must open only from that one button, never by itself. Do not ask me for technical details.",
    },
    {
        "key": "about-you", "icon": "🙋", "title": "Tell Visaly about you",
        "plain": "Add your CV and answer a few simple questions. Visaly fills in the rest where it safely can.",
        "who": "you", "permission": None,
        "visual": ["🙋  You", "      ↓  your CV", "📄  Visaly knows your story"],
        "manual": ["Add your CV.", "Check the simple answers the Visaly app shows you here.", "Change anything that is wrong."],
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

# Bit 32: same steps, each computer's own words, pop-ups and places.
SYSTEM_WORDS = {
    "mac": {
        "computer_name": "Mac", "folder": "on your computer",
        "install_permission": "Your Mac may offer to add its helper tools, or ask: allow this? Click Install or Yes.",
        "install_manual": ["Wait while Visaly is put on your Mac.", "If your Mac asks a question, click Install or Yes."],
        "app_manual": ["Look for the Visaly window on this computer.", "Next time, open Visaly.app in your Applications folder."],
        "extension_manual": ["Click “Get the folder ready”. Visaly makes a folder in your Downloads. It is named Visaly-extension. You will see “✓ Your folder is ready.”", "If Visaly asks which Chrome profile you use for job sites, pick it.", "Click “Open Manage extensions in my Chrome”.", "Turn ON “Developer mode”. Top right corner.", "Click “Load unpacked”. Top left. A window opens.", "Click Downloads on the left. Pick the folder named Visaly-extension. Click “Select” one time. Can't see it? Press Cmd+Shift+G, then Cmd+V, then Return.", "The Visaly app shows you a code here on this screen. The code is in the box below. Click “Copy the code”. Go to the extension page. Chrome opened it for you. Paste the code in the box there. Click “Check and save code”.", "Click “Allow Visaly on employer sites”. Then click Allow."],
        "trouble": "on my Mac",
    },
    "windows": {
        "computer_name": "Windows computer", "folder": "on your computer",
        "install_permission": "Windows may ask: allow this app to make changes? Click Yes. A blue box may say Windows protected your PC: click More info, then Run anyway, only for Visaly's own installer.",
        "install_manual": ["Wait while Visaly is put on your Windows computer.", "If Windows asks a question, click Yes."],
        "app_manual": ["Look for the Visaly window on this computer.", "Next time, double-click Visaly on your desktop."],
        "extension_manual": ["Click “Get the folder ready”. Visaly makes a folder in your Downloads. It is named Visaly-extension. You will see “✓ Your folder is ready.”", "If Visaly asks which Chrome profile you use for job sites, pick it.", "Click “Open Manage extensions in my Chrome”.", "Turn ON “Developer mode”. Top right corner.", "Click “Load unpacked”. Top left. A window opens.", "Click Downloads on the left. Pick the folder named Visaly-extension. Click “Select Folder” one time. Can't see it? Press Ctrl+V in the bottom box, then Enter.", "The Visaly app shows you a code here on this screen. The code is in the box below. Click “Copy the code”. Go to the extension page. Chrome opened it for you. Paste the code in the box there. Click “Check and save code”.", "Click “Allow Visaly on employer sites”. Then click Allow."],
        "trouble": "on my Windows computer",
    },
}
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
    desktop.replace(tmp, path)
    try: os.chmod(path, 0o600)
    except OSError: pass
    return load_state(root)

def mark(key, root=None, done=True):
    if key not in KEYS: raise ValueError("Unknown setup step.")
    state = load_state(root)["done"]
    if done and key not in state: state.append(key)
    if not done and key in state: state.remove(key)
    return save_state(state, root)

CHROME_PLACES = {
    "mac": ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome")],
    "windows": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"],
    "other": ["/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium"],
}

def chrome_ready(system=None, exists=None):
    """Chrome in the places each computer really puts it (Bit 32: a Mac or
    Windows install is not on PATH, so looking there said 'no Chrome')."""
    system = system or system_name()
    exists = exists or (lambda p: Path(p).is_file())
    places = []
    if system == "windows":
        for base in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"):
            if os.environ.get(base):
                places.append(str(Path(os.environ[base]) / "Google" / "Chrome" / "Application" / "chrome.exe"))
    places += list(CHROME_PLACES.get(system, CHROME_PLACES["other"]))
    return bool(any(exists(p) for p in places)
                or shutil.which("google-chrome") or shutil.which("chrome") or shutil.which("chromium"))

def detected(system=None):
    system = system or system_name()
    return {
        "system": system,
        "python_ready": sys.version_info >= (3, 11),
        "git_ready": bool(shutil.which("git")),
        "chrome_ready": chrome_ready(system),
        "writer_ready": bool(hosts.binary("claude") or hosts.binary("codex")),
        "computer_name": SYSTEM_WORDS.get(system, {}).get("computer_name", platform.system()),
    }

def _for_system(step, system):
    """One step in this computer's own words; same meaning on Mac and Windows."""
    step = dict(step)
    words = SYSTEM_WORDS.get(system)
    if not words:
        return step
    if step["key"] == "install":
        step["permission"] = words["install_permission"]
        step["manual"] = words["install_manual"]
    elif step["key"] == "app":
        step["manual"] = words["app_manual"]
    elif step["key"] == "extension":
        step["manual"] = words["extension_manual"]
    step["system"] = system
    return step

def guide(root=None, facts=None):
    done = load_state(root)["done"]; facts = facts or detected()
    steps=[]
    for i,s in enumerate(STEPS):
        steps.append({**_for_system(s, facts.get("system")), "number": i+1, "done": s["key"] in done,
                      "state": "done" if s["key"] in done else "next" if all(k in done for k in KEYS[:i]) else "later"})
    nxt = next((s for s in steps if not s["done"]), None)
    return {"system": facts.get("system"), "facts": facts, "steps": steps,
            "done_count": len(done), "total": len(STEPS), "ready": nxt is None,
            "next": nxt,
            "headline": "Visaly is ready." if nxt is None else f"Step {nxt['number']} of {len(STEPS)}: {nxt['title']}",
            "help_prompt": (nxt or STEPS[-1])["prompt"],
            "system_words": SYSTEM_WORDS.get(facts.get("system"), {})}

def failure_prompt(step_key, problem="", system=None):
    step = next((s for s in STEPS if s["key"] == step_key), STEPS[0])
    extra = f" The problem shown was: {problem.strip()[:300]}" if problem.strip() else ""
    where = SYSTEM_WORDS.get(system or system_name(), {}).get("trouble", "on my computer")
    return (f"Visaly set-up stopped {where} at: {step['title']}.{extra} "
            "Please read AGENTS.md and docs/SETUP-FOR-AGENTS.md, work out what went wrong, "
            "fix it yourself if you safely can, and continue set-up. Only ask me to click Yes, "
            "sign in, or choose a simple option. Explain in plain words with no technical terms.")
