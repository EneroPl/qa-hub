"""Generate only the public redirect. No user data or reports belong on Pages."""
from ipaddress import IPv4Address
from pathlib import Path
import sys


def render(host):
    ip = IPv4Address(host)
    if not ip.is_global or ip.is_multicast:
        raise ValueError('A public IPv4 address is required')
    return r"""<!doctype html>
<html lang="ru">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta name="robots" content="noindex,nofollow">
<title>Yourgood QA</title>
<style>body{margin:15vh auto;padding:1rem;max-width:36rem;font:16px/1.6 system-ui;color:#172234}a{color:#2557e7}</style>
<h1>Yourgood QA</h1>
<a id="go" href="https://QA_HOST/">Открыть сервис</a>
<script>
const target=document.getElementById("go");
const path=location.hash.slice(1);
if(/^\/reports\/[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,63}(?:\/v\d+(?:\/r\d+)?)?$/.test(path)){
  target.pathname=path;
} else if(/^(?:settings|taskbook|(?:quality|changes)\/[1-9]\d{0,9}|inbox(?:\/[1-9]\d{0,15})?|regression|reports|checks(?:\/(?:all|[1-9]\d{0,9})(?:\/[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,63})?)?|(?:releases|bugs|pfbugs)(?:\/[1-9]\d{0,9}){0,2})$/.test(path)){
  target.hash=path;
}
location.replace(target.href);
</script>
</html>""".replace('QA_HOST', str(ip))


if __name__=='__main__':
    output=Path(sys.argv[2])
    output.mkdir(exist_ok=False)
    (output/'index.html').write_text(render(sys.argv[1]),encoding='utf-8')
