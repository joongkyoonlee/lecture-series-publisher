"""Temporary tool: download ep09-ep14 from a GitHub release asset, upload to Zernio media, and
create scheduled YouTube posts at 08:00 KST on consecutive days (via Zernio API v1)."""
import json
import os
import sys
import urllib.error
import urllib.request

API = "https://zernio.com/api/v1"
KEY = (os.environ.get("ZERNIO_API_KEY") or "").strip()
INPUT = (os.environ.get("EPISODES") or "").strip()
REPO = os.environ.get("GITHUB_REPOSITORY") or "joongkyoonlee/lecture-series-publisher"
TAG = os.environ.get("RELEASE_TAG") or "ppt-series-tmp-upload"
DRY = os.environ.get("DRY_RUN", "0") == "1"

SCHED = {
    "ep09": "2026-12-30T08:00:00+09:00",
    "ep10": "2026-12-31T08:00:00+09:00",
    "ep11": "2027-01-01T08:00:00+09:00",
    "ep12": "2027-01-02T08:00:00+09:00",
    "ep13": "2027-01-03T08:00:00+09:00",
    "ep14": "2027-01-04T08:00:00+09:00",
}
SIZES = {
    "ep09": 18501917,
    "ep10": 32051541,
    "ep11": 41348071,
    "ep12": 50143187,
    "ep13": 27874393,
    "ep14": 26942858,
}
DRIVE = {
    "ep09": "1D0WM-i0n_gZqpEUj7CwoQXhimkhIwubv",
    "ep10": "1tJ3_YAmV3cX80aP-OqFhLKg6150Rc00k",
    "ep11": "1q4VyI_XO3B3dHcyvxUaTQ9n2P4O9f0Pe",
    "ep12": "1660GkFwUc6AFBP8PdMDByGTq5usjcYF2",
    "ep13": "1UF6tcXq-SH_EGVlxNLshsWyHzQzgiGLh",
    "ep14": "1CngKbK4LpAIqSntlYj2FleoPPlnJ1_aR",
}


def req(method, url, body=None, headers=None, timeout=900):
    h = dict(headers or {})
    data = None
    if body is not None:
        if isinstance(body, (dict, list)):
            data = json.dumps(body).encode()
            h.setdefault("Content-Type", "application/json")
        else:
            data = body
    r = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def jcall(method, path, body=None, headers=None, timeout=600):
    h = {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"}
    h.update(headers or {})
    st, raw = req(method, API + path, body, h, timeout)
    try:
        return st, json.loads(raw or b"{}")
    except Exception:
        return st, {"raw": raw[:2000].decode("utf-8", "replace")}


def download(url, dest):
    r = urllib.request.Request(url, headers={"User-Agent": "curl/8"})
    with urllib.request.urlopen(r, timeout=1800) as resp, open(dest, "wb") as f:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    return os.path.getsize(dest)


if not KEY:
    sys.exit("ZERNIO_API_KEY is not set")

eps = [x.strip() for x in INPUT.split(",") if x.strip()]
db = json.load(open("episodes.json", encoding="utf-8"))
playlist = db.get("playlist_id") or "PLfvfRjza5HL0"

st, acc_res = jcall("GET", "/accounts")
accounts = acc_res.get("accounts") if isinstance(acc_res, dict) else None
print("accounts status:", st, flush=True)
if not accounts:
    print(json.dumps(acc_res, ensure_ascii=False)[:1000])
    sys.exit("cannot list zernio accounts")
yt = [a for a in accounts if a.get("platform") == "youtube"]
print("youtube accounts:", [(a.get("_id"), a.get("username") or a.get("displayName"), a.get("isActive"), a.get("needsReconnection")) for a in yt], flush=True)
pick = [a for a in yt if a.get("isActive") and not a.get("needsReconnection")] or yt
if not pick:
    sys.exit("no youtube account")
ACC = os.environ.get("ZERNIO_YOUTUBE_ACCOUNT_ID") or pick[0]["_id"]
print("using account:", ACC, flush=True)

results = []
for ep in eps:
    try:
        e = next(x for x in db["episodes"] if x["id"] == ep)
        url = f"https://drive.usercontent.google.com/download?id={DRIVE[ep]}&export=download&confirm=t"
        local = f"/tmp/{ep}.mp4"
        print(f"== {ep}: downloading {url}", flush=True)
        size = download(url, local)
        expect = SIZES.get(ep)
        print(f"{ep}: downloaded {size} bytes (expect {expect})", flush=True)
        if expect and size != expect:
            raise RuntimeError(f"size mismatch {size} != {expect}")

        st, pre = jcall("POST", "/media/presign", {"filename": f"{ep}.mp4", "contentType": "video/mp4", "size": size})
        print(f"{ep}: presign {st} {json.dumps(pre, ensure_ascii=False)[:400]}", flush=True)
        upload_url = pre.get("uploadUrl")
        public_url = pre.get("publicUrl")
        if not upload_url or not public_url:
            raise RuntimeError(f"presign failed: {st}")

        with open(local, "rb") as f:
            blob = f.read()
        st2, raw2 = req("PUT", upload_url, blob, {"Content-Type": "video/mp4", "Content-Length": str(size)}, timeout=1800)
        print(f"{ep}: PUT media {st2} ({len(raw2)} bytes body)", flush=True)
        if st2 not in (200, 201, 204):
            raise RuntimeError(f"media PUT failed: {st2} {raw2[:300]!r}")
        os.remove(local)

        if DRY:
            results.append({"ep": ep, "public_url": public_url, "status": "dry"})
            continue

        payload = {
            "content": e["description"],
            "tags": e.get("tags", []),
            "mediaItems": [{"type": "video", "url": public_url}],
            "platforms": [{
                "platform": "youtube",
                "accountId": ACC,
                "platformSpecificData": {
                    "title": e["title"],
                    "visibility": "public",
                    "madeForKids": False,
                    "categoryId": "27",
                    "playlistId": playlist,
                },
            }],
            "scheduledFor": SCHED[ep],
            "timezone": "Asia/Seoul",
        }
        key = f"{REPO}-{ep}-sched-20261229"
        st3, post = jcall("POST", "/posts", payload, {"Idempotency-Key": key})
        pobj = post.get("post") if isinstance(post, dict) and isinstance(post.get("post"), dict) else post
        pid = pobj.get("_id") or pobj.get("id") if isinstance(pobj, dict) else None
        print(f"{ep}: POST /posts {st3} id={pid} status={pobj.get('status') if isinstance(pobj, dict) else None}", flush=True)
        print(json.dumps(post, ensure_ascii=False)[:1500], flush=True)

        got = None
        if pid:
            st4, got = jcall("GET", f"/posts/{pid}")
            g = got.get("post", got) if isinstance(got, dict) else got
            print(f"{ep}: GET /posts/{pid} {st4} -> {json.dumps(g, ensure_ascii=False)[:800]}", flush=True)
        results.append({"ep": ep, "post_id": pid, "post_status": pobj.get("status") if isinstance(pobj, dict) else None, "http": st3, "scheduledFor": SCHED[ep], "public_url": public_url})
    except Exception as ex:
        print(f"{ep}: FAILED: {ex}", flush=True)
        results.append({"ep": ep, "error": str(ex)})

print("RESULTS " + json.dumps(results, ensure_ascii=False), flush=True)
out = os.environ.get("GITHUB_STEP_SUMMARY")
if out:
    with open(out, "a", encoding="utf-8") as f:
        f.write("\n## upload-scheduled results\n\n```json\n" + json.dumps(results, ensure_ascii=False, indent=2) + "\n```\n")
failed = [r for r in results if r.get("error")]
if failed:
    sys.exit(1)
