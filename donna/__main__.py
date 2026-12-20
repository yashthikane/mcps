"""Start Donna: `python -m donna` → http://127.0.0.1:8765 (opens the browser)."""
import argparse
import os
import threading
import webbrowser

import uvicorn

from . import ROOT


def main() -> None:
    parser = argparse.ArgumentParser(prog="donna", description="Run the Donna web app locally.")
    parser.add_argument("command", nargs="?", default="serve",
                        choices=["serve", "migrate", "openwa-setup", "openwa-start", "login-reset", "login-off"],
                        help="serve (default); migrate: apply PostgreSQL migrations; openwa-setup / openwa-start: "
                             "install or start the WhatsApp gateway (the Connect button in Donna does both); "
                             "login-reset: a one-time link to choose a new super admin password; "
                             "login-off: remove the web sign-in and every account")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="don't open the browser")
    parser.add_argument("--reload", action="store_true", help="auto-reload on code changes (development)")
    args = parser.parse_args()

    if args.command == "migrate":
        raise SystemExit(migrate())
    if args.command.startswith("login-"):
        raise SystemExit(login(args.command))
    if args.command.startswith("openwa-"):
        from . import openwa
        raise SystemExit(openwa.main(["start"] if args.command == "openwa-start" else []))

    url = f"http://127.0.0.1:{args.port}"
    os.environ["DONNA_URL"] = url  # where local services (OpenWA's webhook) reach Donna
    if not (ROOT / "web" / "dist" / "index.html").exists():
        print("The web UI isn't built yet. Run:  cd web; npm install; npm run build   (or scripts\\start.ps1)")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"Donna is running at {url}  (Ctrl+C to stop)")
    uvicorn.run("donna.app:app", host="127.0.0.1", port=args.port, reload=args.reload,
                reload_dirs=[str(ROOT / "donna"), str(ROOT / "tools")] if args.reload else None, log_level="warning")


def login(command: str) -> int:
    """For whoever runs the server, when the super admin can't sign in: a new password link, or no sign-in at all."""
    from . import auth, vault
    from .store import Store

    store = Store()
    if command == "login-off":
        for a in store.rows("SELECT id FROM accounts WHERE is_owner=0"):
            auth.remove(store, a["id"])
        store.execute("DELETE FROM accounts")
        vault.delete(auth.MARK)
        print("The web sign-in is off and every account is removed. Anyone who can open Donna's address can use her again:\n"
              "keep her private, or create your sign-in again in Team (The web app).")
        return 0
    owner = auth.owner(store)
    if not owner:
        print("There is no super admin account in this database." + (
            " Sign-in was set up here before, so nobody can get in: run `python -m donna login-off`, then create it again in the app."
            if vault.get(auth.MARK) else " Create it in the app: Team (The web app)."))
        return 1
    link = auth.new_link(store, owner["id"], days=1 / 24)
    print(f"Open Donna's address with this at the end, within an hour, and choose a new password ({owner['email']}):\n\n"
          f"  /?invite={link['code']}\n")
    return 0


def migrate() -> int:
    import asyncio

    from . import pg

    async def run() -> int:
        db = pg.from_vault()
        if not await db.open():
            print(db.error)
            return 1
        try:
            applied = await db.migrate()
        finally:
            await db.close()
        print(f"Applied: {', '.join(applied)}" if applied else "PostgreSQL is up to date.")
        return 0

    return asyncio.run(run())


if __name__ == "__main__":
    main()
