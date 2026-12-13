import os
import re
import time
import requests
from flask import Flask, request, jsonify, Response, redirect

app = Flask(__name__)

# Öz ümumi M3U linkinizi bura yazın (və ya Vercel-də M3U_URL əlavə edin)
DEFAULT_M3U_URL = "https://example.com/playlist.m3u"
CACHE_TTL = 600

_cache = {"ts": 0.0, "channels": [], "categories": []}


def get_m3u_url() -> str:
    return (os.getenv("M3U_URL") or DEFAULT_M3U_URL).strip()


def parse_m3u(text: str):
    channels = []
    categories = {}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    info = None
    sid = 1

    for ln in lines:
        if ln.startswith("#EXTINF:"):
            m_name = re.search(r",\s*(.+)$", ln)
            name = m_name.group(1).strip() if m_name else f"Kanal {sid}"

            m_grp = re.search(r'group-title="([^"]*)"', ln)
            cat = (
                m_grp.group(1).strip()
                if m_grp and m_grp.group(1).strip()
                else "Kanallar"
            )

            m_logo = re.search(r'tvg-logo="([^"]*)"', ln)
            logo = m_logo.group(1).strip() if m_logo else ""

            if cat not in categories:
                categories[cat] = str(len(categories) + 1)

            info = {
                "name": name,
                "category_name": cat,
                "category_id": categories[cat],
                "stream_icon": logo,
            }
        elif not ln.startswith("#") and info is not None:
            channels.append({
                "num": sid,
                "name": info["name"],
                "stream_type": "live",
                "stream_id": sid,
                "stream_icon": info["stream_icon"],
                "epg_channel_id": None,
                "added": "1700000000",
                "category_id": info["category_id"],
                "category_name": info["category_name"],
                "tv_archive": 0,
                "direct_source": ln,
                "tv_archive_duration": 0,
                "url": ln,
            })
            sid += 1
            info = None

    cat_list = [
        {"category_id": cid, "category_name": cname, "parent_id": 0}
        for cname, cid in categories.items()
    ]
    return channels, cat_list


def load_data():
    now = time.time()
    if _cache["channels"] and (now - _cache["ts"]) < CACHE_TTL:
        return _cache["channels"], _cache["categories"]

    url = get_m3u_url()
    if not url or url == "https://example.com/playlist.m3u":
        return _cache["channels"], _cache["categories"]

    try:
        r = requests.get(url, timeout=12, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        ch, cat = parse_m3u(r.text)
        if ch:
            _cache["channels"] = ch
            _cache["categories"] = cat
            _cache["ts"] = now
    except Exception:
        pass

    return _cache["channels"], _cache["categories"]


def base_url() -> str:
    proto = request.headers.get("X-Forwarded-Proto", "https")
    host = request.headers.get("X-Forwarded-Host", request.host)
    return f"{proto}://{host}"


@app.route("/")
def home():
    ch, cat = load_data()
    return jsonify({
        "status": "ok",
        "channels_count": len(ch),
        "categories_count": len(cat),
    })


@app.route("/player_api.php", methods=["GET", "POST"])
def player_api():
    u = request.values.get("username") or "user"
    p = request.values.get("password") or "pass"
    action = request.values.get("action", "")
    cat_id = request.values.get("category_id", "")

    channels, categories = load_data()
    burl = base_url()

    if not action:
        return jsonify({
            "user_info": {
                "username": u,
                "password": p,
                "auth": 1,
                "status": "Active",
                "exp_date": "1893456000",
                "is_trial": "0",
                "active_cons": "0",
                "created_at": "1700000000",
                "max_connections": "10",
                "allowed_output_formats": ["m3u8", "ts"],
            },
            "server_info": {
                "url": request.host.split(":")[0],
                "port": "443",
                "https_port": "443",
                "server_protocol": "https",
                "rtmp_port": "1935",
                "timezone": "Asia/Baku",
                "timestamp_now": int(time.time()),
                "time_now": "2026-12-14 00:00:00",
            },
        })

    if action == "get_live_categories":
        return jsonify(categories)

    if action == "get_live_streams":
        out = []
        for ch in channels:
            if cat_id and str(ch["category_id"]) != str(cat_id):
                continue
            item = dict(ch)
            item["direct_source"] = f"{burl}/live/{u}/{p}/{ch['stream_id']}.ts"
            out.append({
                "num": item["num"],
                "name": item["name"],
                "stream_type": item["stream_type"],
                "stream_id": item["stream_id"],
                "stream_icon": item["stream_icon"],
                "epg_channel_id": item["epg_channel_id"],
                "added": item["added"],
                "category_id": item["category_id"],
                "tv_archive": item["tv_archive"],
                "direct_source": item["direct_source"],
                "tv_archive_duration": item["tv_archive_duration"],
            })
        return jsonify(out)

    return jsonify([])


@app.route("/get.php", methods=["GET", "POST"])
def get_php():
    u = request.values.get("username") or "user"
    p = request.values.get("password") or "pass"
    channels, _ = load_data()
    burl = base_url()

    lines = ["#EXTM3U"]
    for ch in channels:
        logo = f' tvg-logo="{ch["stream_icon"]}"' if ch["stream_icon"] else ""
        lines.append(f'#EXTINF:-1{logo} group-title="{ch["category_name"]}",{ch["name"]}')
        lines.append(f"{burl}/live/{u}/{p}/{ch['stream_id']}.ts")

    return Response("\n".join(lines) + "\n", mimetype="audio/x-mpegurl")


@app.route("/live/<u>/<p>/<stream_file>")
def live_stream(u, p, stream_file):
    sid = stream_file.split(".")[0]
    channels, _ = load_data()
    for ch in channels:
        if str(ch["stream_id"]) == sid:
            return redirect(ch["url"], code=302)
    return Response("Not found", status=404)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)))
