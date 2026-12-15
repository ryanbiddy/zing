"""Request tracking for private desktop players without optional rendering imports."""

from http.server import ThreadingHTTPServer as _ThreadingHTTPServer
import socketserver
import threading
import time


class ThreadingHTTPServer(_ThreadingHTTPServer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._guard = threading.Lock()
        self.active = 0
        self.last_request = time.monotonic()

    def server_bind(self):
        # HTTPServer.server_bind calls socket.getfqdn(), a reverse lookup that can
        # stall for 30 s or more on macOS. A loopback-only server has no use for it.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def process_request(self, request, client_address):
        with self._guard:
            self.active += 1
            self.last_request = time.monotonic()
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._finished()
            raise

    def idle_remaining(self, seconds):
        """Keep the request and expiry clocks together, including during active saves."""
        with self._guard:
            if self.active:
                return .5
            return seconds - (time.monotonic() - self.last_request)

    def _finished(self):
        with self._guard:
            self.active -= 1
            self.last_request = time.monotonic()

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._finished()
