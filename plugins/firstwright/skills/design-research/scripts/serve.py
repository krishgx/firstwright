"""Show a design folder in the browser, on this computer only.

  python3 serve.py FOLDER PORT

Python's own `http.server` command lets only 5 requests wait. A page with many pictures asks for more
at once, and some then stay broken. This one lets 128 wait and tells the browser to keep no old copies,
so a changed mockup shows at once. Stop it with Ctrl+C.
"""

import argparse
import functools
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Server(ThreadingHTTPServer):
    request_queue_size = 128


class Files(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *args):
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("port", type=int)
    args = parser.parse_args(argv)
    if not args.folder.is_dir():
        print(f"error: {args.folder} is not a folder", file=sys.stderr)
        return 2
    try:
        server = Server(("127.0.0.1", args.port), functools.partial(Files, directory=str(args.folder)))
    except (OSError, OverflowError) as error:
        print(f"error: port {args.port} cannot be used: {error}", file=sys.stderr)
        return 2
    with server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
