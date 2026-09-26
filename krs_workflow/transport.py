from dataclasses import dataclass, field
import requests


@dataclass
class Response:
    status: int | None = None
    body: bytes | None = None
    headers: dict = field(default_factory=dict)
    error: str | None = None


def endpoint(krs, kind, registry):
    if len(krs) != 10 or not krs.isascii() or not krs.isdigit() or int(krs) == 0:
        raise ValueError("INVALID_REQUEST_KRS")
    paths = {"current": "OdpisAktualny", "full": "OdpisPelny"}
    if kind not in paths or registry not in {"P", "S"}: raise ValueError("INVALID_ENDPOINT")
    return f"https://api-krs.ms.gov.pl/api/krs/{paths[kind]}/{krs}?rejestr={registry}&format=json"


class HttpTransport:
    def __init__(self, config):
        self.config = config
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json", "User-Agent": "KRS-workflow/1.1 (private research)"})

    def fetch(self, krs, kind, registry, guard):
        try:
            with self.session.get(endpoint(krs, kind, registry), timeout=(self.config.connect_timeout, self.config.read_timeout),
                                  allow_redirects=False, stream=True) as r:
                body = bytearray()
                for chunk in r.iter_content(65536):
                    guard.check(reserve=len(body) + len(chunk))
                    if len(body) + len(chunk) > self.config.max_response_bytes:
                        return Response(r.status_code, bytes(body), {}, "RESPONSE_TOO_LARGE")
                    body.extend(chunk)
                headers = {k: r.headers[k] for k in ["Retry-After", "Content-Type", "Date"] if k in r.headers}
                return Response(r.status_code, bytes(body), headers)
        except requests.RequestException as e:
            # Exception type is enough for the ordinary log; no arbitrary remote text is executed.
            return Response(error=type(e).__name__)

    def close(self):
        self.session.close()
