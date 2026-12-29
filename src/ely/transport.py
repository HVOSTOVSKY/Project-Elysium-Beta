"""Handle redirects for package and asset downloads."""

from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler


class SecureRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https":
            raise ValueError("Only HTTPS redirects are supported")
        return super().redirect_request(req, fp, code, msg, headers, newurl)
