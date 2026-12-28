import sys


OWN = (".lmm", ".lmv", ".lmmash", ".lmmshaders", ".lmmanalysis")          # (filetypes.EXTS)


def main():
    """No arguments, one of the app's own files (.lmm, .lmv, ...), or --gui opens the app; anything else is the command line."""
    argv = sys.argv
    if len(argv) > 1 and argv[1] == "--stems-worker":       # the packaged app splitting stems for itself
        from . import stems_worker
        if len(argv) > 2 and argv[2] == "deep":              # ... or analysing them with All-In-One
            sys.exit(stems_worker.deep_main(argv[2:]))
        sys.exit(stems_worker.main(argv[1:]))
    if len(argv) == 4 and argv[1] == "--finish-update":      # a new version putting itself in place of the old one
        from . import finish_update
        sys.exit(finish_update.main(argv[2:]))
    if len(argv) == 2 and argv[1] in ("--register-files", "--unregister-files"):       # the Windows installer / uninstaller
        from . import filetypes
        filetypes.register(force=True) if argv[1] == "--register-files" else filetypes.forget()
        sys.exit()
    if len(argv) == 1 or argv[1].lower().endswith(OWN) or argv[1] == "--gui":
        from .gui import main as gui_main

        sys.exit(gui_main([argv[0]] + argv[2:] if len(argv) > 1 and argv[1] == "--gui" else argv))
    from .cli import main as cli_main

    cli_main()


if __name__ == "__main__":
    main()
