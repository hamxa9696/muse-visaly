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
        "plain": "This lets Visaly fill forms in your own Chrome, where you are already signed in. Chrome opens only when you click the one button that says so, in the profile you already use, and Visaly shows every click on one screen, with still pictures that never change by themselves.",
        "who": "you", "permission": "Chrome asks for a few clicks only you can make, one at a time below. The last one is Allow on employer sites; you can turn that off any time.",
        "visual": ["🧩  Visaly in your Chrome", "      ↓  one screen, pictures never swap", "📝  Forms fill as they open"],
        "manual": ["Get the Visaly folder ready: click “Get the folder ready” in Visaly. Visaly makes a folder on your computer. Nothing downloads. Nothing uploads. It then shows “✓ Folder ready: Visaly-extension” and copies the path — you paste it later. “Show me the folder” opens it in your file window if you want to see it.", "If Visaly asks which Chrome profile you use for job sites, pick it once — nothing opens before you choose.", "Click “Open Manage extensions in my Chrome” in Visaly — that one button opens Chrome in your chosen profile; nothing else opens it. (Or in Chrome: ⋮ menu top right → Extensions → Manage extensions.) On the Manage extensions page, turn ON “Developer mode” in the top right corner — just a switch Chrome asks for until Visaly is in the Chrome Web Store; you can turn it off again after.", "Click “Load unpacked” at the top left. The folder window is not an upload and there is no file to pick: choose the folder named Visaly-extension (its path is already copied), click Select ONCE, do not double-click it or look inside it.", "Paste the pairing code Visaly shows you and click Save. Then click “Allow Visaly on employer sites”, and Allow when Chrome asks. That is all."],
        "prompt": "Set up the Visaly Chrome extension for me from the extension folder in this project. Open my own Chrome profile (ask me once which one I use for job sites if there are several; never open a test browser or Chrome's profile picker), pair it with Visaly on this computer yourself, and show me each click only I can make — get the Visaly folder ready first (Visaly makes it on the computer; nothing downloads, nothing uploads; show the Folder ready proof), open Manage extensions (⋮ menu → Extensions → Manage extensions), Developer mode in the top right corner, Load unpacked, choose the folder named Visaly-extension (not an upload; Select once, never double-click), Allow — one at a time in plain words, with where it is on screen. Chrome must open only from the one explicit button, never by itself. Do not ask me for technical details.",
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

# Bit 32: same steps, each computer's own words, pop-ups and places.
SYSTEM_WORDS = {
    "mac": {
        "computer_name": "Mac", "folder": "your home folder",
        "install_permission": "Your Mac may offer to add its helper tools, or ask: allow this? Click Install or Yes.",
        "install_manual": ["Wait while Visaly is put on your Mac.", "If your Mac asks a question, click Install or Yes."],
        "app_manual": ["Look for the Visaly page in your browser.", "Next time, open Visaly from your home folder."],
        "extension_manual": ["Get the Visaly folder ready: click “Get the folder ready” in Visaly. Visaly makes a folder on your computer. Nothing downloads. Nothing uploads. It then shows “✓ Folder ready: Visaly-extension” and copies the path — you paste it later. “Show me the folder” opens it in your file window if you want to see it.", "If Visaly asks which Chrome profile you use for job sites, pick it once — nothing opens before you choose.", "Click “Open Manage extensions in my Chrome” in Visaly — that one button opens Chrome on your Mac in your chosen profile; nothing else opens it. (Or in Chrome: ⋮ menu top right → Extensions → Manage extensions.) On the Manage extensions page, turn ON “Developer mode” in the top right corner — just a switch Chrome asks for until Visaly is in the Chrome Web Store.", "Click “Load unpacked” at the top left. The folder window is not an upload and there is no file to pick: press Cmd+Shift+G, paste the copied path, press Return so the Visaly-extension folder is highlighted, then click Select ONCE. Do not double-click it or look inside it.", "Paste the pairing code Visaly shows you and click Save. Then click “Allow Visaly on employer sites”, and Allow when Chrome asks. That is all."],
        "trouble": "on my Mac",
    },
    "windows": {
        "computer_name": "Windows computer", "folder": "your user folder",
        "install_permission": "Windows may ask: allow this app to make changes? Click Yes. A blue box may say Windows protected your PC: click More info, then Run anyway, only for Visaly's own installer.",
        "install_manual": ["Wait while Visaly is put on your Windows computer.", "If Windows asks a question, click Yes."],
        "app_manual": ["Look for the Visaly page in your browser.", "Next time, double-click Visaly on your desktop."],
        "extension_manual": ["Get the Visaly folder ready: click “Get the folder ready” in Visaly. Visaly makes a folder on your computer. Nothing downloads. Nothing uploads. It then shows “✓ Folder ready: Visaly-extension” and copies the path — you paste it later. “Show me the folder” opens it in your file window if you want to see it.", "If Visaly asks which Chrome profile you use for job sites, pick it once — nothing opens before you choose.", "Click “Open Manage extensions in my Chrome” in Visaly — that one button opens Chrome on your Windows computer in your chosen profile; nothing else opens it. (Or in Chrome: ⋮ menu top right → Extensions → Manage extensions.) On the Manage extensions page, turn ON “Developer mode” in the top right corner — just a switch Chrome asks for until Visaly is in the Chrome Web Store.", "Click “Load unpacked” at the top left. The folder window is not an upload and there is no file to pick: paste the copied path into the folder box at the bottom, then click Select Folder ONCE. Do not double-click the folder or look inside it.", "Paste the pairing code Visaly shows you and click Save. Then click “Allow Visaly on employer sites”, and Allow when Chrome asks. That is all."],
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
    places = list(CHROME_PLACES.get(system, CHROME_PLACES["other"]))
    if system == "windows":
        for base in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            if os.environ.get(base):
                places.append(str(Path(os.environ[base]) / "Google" / "Chrome" / "Application" / "chrome.exe"))
    return bool(any(exists(p) for p in places)
                or shutil.which("google-chrome") or shutil.which("chrome") or shutil.which("chromium"))

def detected(system=None):
    system = system or system_name()
    return {
        "system": system,
        "python_ready": sys.version_info >= (3, 11),
        "git_ready": bool(shutil.which("git")),
        "chrome_ready": chrome_ready(system),
        "writer_ready": bool(shutil.which("claude") or shutil.which("codex")),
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
