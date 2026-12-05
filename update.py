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
        if d["error"].get("code") in (2, 8, 9, 10, 13, 18):  # key, IP-block or API-wide problems: stop
            raise SystemExit(f"Torn API error {d['error'].get('code')}: {d['error'].get('error', '')}")
        rows.append(old and old["state"] != "Error" and {**old, "n": i} or
                    {"n": i, "id": uid, "name": "?", "state": "Error", "desc": d["error"].get("error", ""), "until": 0})
    else:
        s = d.get("status", {})
        rows.append({"n": i, "id": uid, "name": d.get("name", "?"), "state": s.get("state", "?"),
                     "desc": s.get("description", ""), "until": s.get("until", 0) or 0,
                     "checked": int(time.time())})
    time.sleep(DELAY)

os.makedirs("site", exist_ok=True)
with open("site/status.json", "w") as fh:
    json.dump({"updated": int(time.time()), "rows": rows}, fh)

page = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Chain targets status</title>
<style>
body{margin:0;background:#191919;color:#ddd;font:15px/1.5 Arial,sans-serif}
main{max-width:760px;margin:0 auto;padding:20px 14px}
h1{font-size:22px;margin:0 0 4px}.meta{color:#999;font-size:13px;margin-bottom:12px}
.f{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}
.f button{background:#2a2a2a;color:#ddd;border:1px solid #444;border-radius:5px;padding:8px 12px;cursor:pointer;font-size:14px}
.f button.on{background:#444;color:#fff}
table{width:100%;border-collapse:collapse}td,th{padding:7px 8px;border-bottom:1px solid #2c2c2c;text-align:left}
th{color:#999;font-weight:normal;font-size:13px}a{color:#8cc4ff;text-decoration:none}
.b{display:inline-block;padding:2px 8px;border-radius:4px;font-weight:bold;font-size:12px;color:#fff;white-space:nowrap}
.Okay{background:#2e7d32}.Hospital{background:#c62828}.Jail,.Federal{background:#6a1b9a}
.Traveling,.Abroad{background:#1565c0}.other{background:#555}
.n{color:#777;width:32px}
</style></head><body><main>
<h1>Chain targets</h1>
<div class="meta">Last update <span id="ago">loading…</span>. Refreshes on its own; hospital and jail timers count down live. <span id="count"></span></div>
<div class="f"><button data-f="all" class="on">All</button><button data-f="Okay">Okay only</button><button data-f="Hospital">In hospital</button></div>
<table><thead><tr><th>#</th><th>Player</th><th>Status</th><th></th></tr></thead><tbody id="t"></tbody></table>
</main><script>
{let R=[],U=0,f="all";
const esc=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt=s=>{const h=Math.floor(s/3600),m=Math.floor(s%3600/60),x=s%60;return h?h+"h "+m+"m":m?m+"m "+x+"s":x+"s"};
function st(r,now){if((r.state=="Hospital"||r.state=="Jail"||r.state=="Federal")&&r.until&&r.until<=now)return{s:"Okay",t:"Okay (out)"};
 if(r.state=="Hospital"||r.state=="Jail")return{s:r.state,t:r.state+" – "+fmt(r.until-now)};
 if(r.state=="Traveling"||r.state=="Abroad")return{s:r.state,t:r.desc||r.state};
 return{s:r.state,t:r.state}}
function draw(){if(!U)return;const now=Math.floor(Date.now()/1000);let ok=0,hosp=0;
 document.getElementById("t").innerHTML=R.map(r=>{const x=st(r,now);if(x.s=="Okay")ok++;if(x.s=="Hospital")hosp++;
  if(f!="all"&&x.s!=f)return"";const c=["Okay","Hospital","Jail","Federal","Traveling","Abroad"].includes(x.s)?x.s:"other";
  return`<tr><td class="n">${esc(r.n)}</td><td><a href="https://www.torn.com/profiles.php?XID=${esc(r.id)}" target="_blank" rel="noopener">${esc(r.name)} [${esc(r.id)}]</a></td><td><span class="b ${c}">${esc(x.t)}</span></td><td><a href="https://www.torn.com/loader.php?sid=attack&user2ID=${esc(r.id)}" target="_blank" rel="noopener">Attack</a></td></tr>`}).join("");
 document.getElementById("count").textContent=ok+" okay, "+hosp+" in hospital.";
 const a=now-U;document.getElementById("ago").textContent=a<60?"just now":fmt(a)+" ago"}
async function load(){try{const r=await fetch("status.json?t="+Date.now(),{cache:"no-store"});const d=await r.json();R=d.rows;U=d.updated;draw()}catch(e){}}
document.querySelectorAll(".f button").forEach(b=>b.addEventListener("click",()=>{f=b.dataset.f;document.querySelectorAll(".f button").forEach(x=>x.classList.toggle("on",x==b));draw()}));
load();setInterval(load,30000);setInterval(draw,1000)}
</script></body></html>
"""
with open("site/index.html", "w") as fh:
    fh.write(page)
print(f"Wrote {len(rows)} targets using {calls} API calls")
