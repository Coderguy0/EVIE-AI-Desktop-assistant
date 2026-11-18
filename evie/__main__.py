import argparse

from .assistant import Assistant
from .config import Config


def main() -> None:
    parser = argparse.ArgumentParser(prog="evie", description="EVIE desktop assistant")
    parser.add_argument("--setup", action="store_true", help="open the setup wizard (also runs on first launch)")
    parser.add_argument("--text", action="store_true",
                        help="type commands instead of speaking (no mic needed)")
    parser.add_argument("--gestures", nargs="?", const="mouse", choices=["mouse", "volume"],
                        help="run ONLY the gesture engine (handy for tuning)")
    args = parser.parse_args()

    cfg = Config.load()

    if args.setup or (not cfg.setup_complete and not args.text and not args.gestures):
        try:
            from .setup.wizard import run_wizard
        except ImportError as e:
            print(f"The setup window needs Tkinter (it ships with the python.org installer): {e}")
            return
        cfg = run_wizard(cfg)
        if cfg is None:
            print("Setup cancelled. Run `python -m evie --setup` whenever you're ready.")
            return

    assistant = Assistant(cfg, voice=not args.text)
    assistant.boot(ui=not args.text)

    if args.gestures:
        assistant.gestures.start(args.gestures)
        assistant.gestures.wait()
        assistant.ui.stop()
    elif args.text:
        assistant.run_text()
    else:
        assistant.run()


if __name__ == "__main__":
    main()
