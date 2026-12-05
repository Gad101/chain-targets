"""One pass: checks targets via the Torn API at 50 calls/minute and writes
site/index.html + site/status.json. The API key comes from the TORN_API_KEY
environment variable (a GitHub secret) and is never written into the site.

Targets known to be in hospital or jail with more than 60 s left are not
re-checked until their timer is nearly up, so a pass only spends calls on
targets whose status can actually change."""
import json, os, time, urllib.error, urllib.request

opener = urllib.request.build_opener(); opener.addheaders = [("User-Agent", "Mozilla/5.0 (chain-targets status page)")]; urllib.request.install_opener(opener)

KEY = os.environ["TORN_API_KEY"]
IDS = [l.strip() for l in open("targets.txt") if l.strip()]
DELAY = 1.2  # 60 / 1.2 = 50 calls per minute

# Previous pass's results, read from the live site (empty on the first run).
prev = {}
owner, _, repo = os.environ.get("GITHUB_REPOSITORY", "/").partition("/")
if owner and repo:
    try:
        url = f"https://{owner.lower()}.github.io/{repo}/status.json?t={int(time.time())}"
        with urllib.request.urlopen(url, timeout=15) as r:
            prev = {row["id"]: row for row in json.load(r)["rows"]}
    except Exception:
        prev = {}


def get(uid):
    url = f"https://api.torn.com/user/{uid}?selections=basic&key={KEY}&comment=chainstatus"
    d = {}
    for _ in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as r:
                d = json.load(r)
        except urllib.error.HTTPError as e:
            # Torn reports its own errors as JSON with HTTP 200, so an HTTP error
            # status comes from the firewall in front of the API. Show what it
            # said in the log and stop, so the live page keeps its last good data.
            body = e.read()[:500].decode("utf-8", "replace")
            raise SystemExit(f"HTTP {e.code} from api.torn.com: {body}")
        except Exception as e:
            d = {"error": {"code": -1, "error": str(e)}}
        if d.get("error", {}).get("code") == 5:  # rate limited: wait and retry
            time.sleep(60)
            continue
        return d
    return d


rows, calls = [], 0
for i, uid in enumerate(IDS, 1):
    old = prev.get(uid)
    now = int(time.time())
    if old and old["state"] in ("Hospital", "Jail") and old.get("until", 0) > now + 60:
        rows.append({**old, "n": i})  # still locked up: reuse, no API call
        continue
    d = get(uid)
    calls += 1
    if "error" in d:
        if d["error"].get("code") in (2, 8, 9, 10, 13, 18):  # key, IP-block or API-wide
