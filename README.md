# EVIE - hands-free desktop assistant

## How to run
    pip install -r requirements.txt
    python -m evie                  # first launch opens the setup wizard, then voice mode
    python -m evie --setup          # re-run the wizard any time
    python -m evie --text           # type commands (no mic) - good for testing
    python -m evie --gestures       # gesture engine only - good for tuning
    python -m evie --gestures volume

Config lives in `~/.evie/config.json`. API keys are NOT in it - they go in the OS keychain
(or a GEMINI_API_KEY / OPENAI_API_KEY / ANTHROPIC_API_KEY environment variable).

## The status orb thing
A small always-on-top circle (drag it anywhere; it remembers where).
- grey, calm ........ standby: waiting for your wake phrase
- blue, pulsing ..... listening: it moves with your real voice level
- purple, spinning .. thinking (shows what it heard)
- green, rippling ... speaking
- amber, spinning ... starting up (camera / microphone)
The line under it shows gesture status ("Starting camera..." -> "Mouse control"), and a chime plays when
the camera is ready. Click the orb to wake EVIE without saying anything. Right-click for Wake / Quit.
Turn it off with "show_overlay": false.

## Voice commands
open <anything> - play <song> - search for <x> - what time is it
  "open" tries: your own shortcuts -> a web address you say ("openai dot com") -> installed apps
  (desktop and Store apps, fuzzy matched: "vs code", "calculator") -> well-known websites
  -> a web search. It never dead-ends.
pause / play / resume / next / previous / skip / mute / louder / quieter  (media keys, any player)
enable mouse - enable volume - stop gestures
standby (sleep) - goodbye (quit)      Anything else goes to the AI.
EVIE stays awake until you say standby, or after `session_timeout` (120 s) of silence.

## Gestures (mouse mode)
1 finger move - 2 click - 3 scroll up - 4 (thumb tucked) scroll down
open palm + swipe: switch browser tab
thumbs-up (hold ~0.3 s): next window - pinky: previous window (like holding Alt and tapping Tab)
Volume mode: pinch thumb and index.
Stop: press q in the preview, say "stop gestures", or push the real mouse into the TOP-LEFT screen corner.

Mouse doesn't reach an edge? In config, gestures -> margin_top / margin_bottom / margin_x, or edge_overshoot.
Multi-monitor: "screen_mode": "all". Window switching too twitchy? Raise gestures -> switch_confirm_frames.

## AI notes
- No model name is hard-coded: EVIE reads the provider's live model list, picks the newest fast model, and
  if a model is ever retired it switches to a working one automatically (and remembers it).
- Busy/overloaded errors (503/429) are retried automatically.
- The AI is told exactly what EVIE can and can't do, so it won't pretend to see your calendar or send mail.

## Tests
    python -m unittest discover -s tests
