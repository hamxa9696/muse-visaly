# Notes for the Chrome Web Store reviewer

Visaly form filler is the browser half of Visaly, a local desktop app
(no server). The extension does nothing useful on its own: it pairs
with the app on the same computer (127.0.0.1, port + pairing code
shown by the app) and fills application forms the app prepared.

To test:
1. Install and start the Visaly app on the test computer (it serves
   its portal at http://127.0.0.1:8765).
2. Install this extension; its options page opens.
3. In the app, open set-up → "Add Visaly to Chrome" and copy the
   pairing code; paste it in the extension options and Save.
4. Click "Allow Visaly on employer sites" and Allow (optional grant;
   without it, use the popup's "Fill this tab" per form).
5. Open any sample application form the app prepared; fields fill.
   The extension never presses Submit.

Broad host access is optional-only and user-granted; standing access
is localhost only. No remote code, no telemetry, no data leaves the
computer.
