import os
import re
import time
import requests
from flask import Flask, request, jsonify, Response, redirect

app = Flask(__name__)

# Giriş məlumatları
XTREAM_USER = os.getenv("XTREAM_USER", "istifadeci")
XTREAM_PASS = os.getenv("XTREAM_PASS", "sifre123")

# Ümumi M3U pleylist linki (öz linkinizi yazın və ya env dəyişəninə verin)
M3U_URL = os.getenv("M3U_URL", "https://example.com/playlist.m3u")

# Linki neçə saniyədən bir yeniləsin (məsələn, 600 san = 10 dəqiqə)
CACHE_TTL = int(os.getenv("CACHE_TTL", "600"))

# True: /live/... linki vasitəsilə 302 yönləndirmə; False: birbaşa orijinal link
PROXY_REDIRECT = True

_cache = {
    "updated_at": 0.0,
    "channels": [],
    "categories": [],
}


def parse_m3u_text(content: str):
    channels = []
    categories = {}
    lines = [line.strip() for line in content.splitlines() if line.strip()]

    current_info = None
    stream_id = 1

    for line in lines:
        if line.startswith("#EXTINF:"):
            name_match = re.search(r",\s*(.+)$", line)
            name = name_match.group(1).strip() if name_match else f"Kanal {stream_id}"

            group_match = re.search(r'group-title="([^"]*)"', line)
            category_name = (
                group_match.group(1).strip()
                if group_match and group_match.group(1).strip()
                else "Ümumi"
            )

            logo_match = re.search(r'tvg-logo="([^"]*)"', line)
            logo = logo_match.group(1).strip() if logo_match else ""

            if category_name not in categories:
                categories[category_name] = str(len(categories) + 1)

            current_info = {
                "name": name,
                "category_name": category_name,
                "category_id": categories[category_name],
                "stream_icon": logo,
            }

        elif not line.startswith("#") and current_info is not None:
            channels.append({
                "num": stream_id,
                "name": current_info["name"],
                "stream_type": "live",
                "stream_id": stream_id,
                "stream_icon": current_info["stream_icon"],
                "epg_channel_id": None,
                "added": "1700000000",
                "category_id": current_info["category_id"],
                "category_name": current_info["category_name"],
                "tv_archive": 0,
                "direct_source": line,
                "tv_archive_duration": 0,
                "url": line,
            })
            stream_id += 1
            current_info = None

    category_list = [
        {"category_id": cid, "category_name": cname, "parent_id": 0}
        for cname, cid in categories.items()
    ]
    return channels, category_list


def get_playlist_data(force_refresh: bool = False):
    now = time.time()
    if (
        not force_refresh
        and _cache["channels"]
        and (now - _cache["updated_at"]) < CACHE_TTL
    ):
        return _cache["channels"], _cache["categories"]

    try:
        resp = requests.get(M3U_URL, timeout=15)
        resp.raise_for_status()
        channels, categories = parse_m3u_text(resp.text)
        if channels:
            _cache["channels"] = channels
            _cache["categories"] = categories
            _cache["updated_at"] = now
        return _cache["channels"], _cache["categories"]
    except Exception:
        # Link müvəqqəti cavab verməsə, köhnə cache varsa onu qaytarır
        return _cache["channels"], _cache["categories"]


def is_authorized(username: str, password: str) -> bool:
    return username == XTREAM_USER and password == XTREAM_PASS


def get_base_url() -> str:
    proto = request.headers.get("X-Forwarded-Proto", request.scheme)
    host = request.headers.get("X-Forwarded-Host", request.host)
    return f"{proto}://{host}"


@app.route("/")
def index():
    return jsonify({
        "status": "ok",
        "source": "general_m3u_url",
        "endpoints": ["/player_api.php", "/get.php", "/live/<user>/<pass>/<stream_id>.ts"],
    })


@app.route("/player_api.php", methods=["GET", "POST"])
def player_api():
    username = request.values.get("username", "")
    password = request.values.get("password", "")
    action = request.values.get("action", "")
    category_id = request.values.get("category_id", "")

    if not is_authorized(username, password):
        return jsonify({"user_info": {"auth": 0, "status": "Invalid"}}), 401

    channels, categories = get_playlist_data()
    base_url = get_base_url()

    user_info = {
        "username": username,
        "password": password,
        "auth": 1,
        "status": "Active",
        "exp_date": "1893456000",
        "is_trial": "0",
        "active_cons": "0",
        "created_at": "1700000000",
        "max_connections": "5",
        "allowed_output_formats": ["m3u8", "ts"],
    }

    server_info = {
        "url": request.host.split(":")[0],
        "port": request.host.split(":")[1] if ":" in request.host else ("443" if request.headers.get("X-Forwarded-Proto") == "https" else "80"),
        "https_port": "443",
        "server_protocol": request.headers.get("X-Forwarded-Proto", request.scheme),
        "rtmp_port": "1935",
        "timezone": "Asia/Baku",
        "timestamp_now": int(time.time()),
        "time_now": "2026-12-13 00:00:00",
    }

    if not action:
        return jsonify({"user_info": user_info, "server_info": server_info})

    if action == "get_live_categories":
        return jsonify(categories)

    if action == "get_live_streams":
        filtered = []
        for ch in channels:
            if category_id and str(ch["category_id"]) != str(category_id):
                continue
            item = dict(ch)
            if PROXY_REDIRECT:
                item["direct_source"] = f"{base_url}/live/{username}/{password}/{ch['stream_id']}.ts"
            filtered.append({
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
        return jsonify(filtered)

    return jsonify([])


@app.route("/get.php", methods=["GET", "POST"])
def get_m3u():
    username = request.values.get("username", "")
    password = request.values.get("password", "")
    output_type = request.values.get("type", "m3u_plus")

    if not is_authorized(username, password):
        return Response("Unauthorized", status=401)

    channels, _ = get_playlist_data()
    base_url = get_base_url()

    lines = ["#EXTM3U"]
    for ch in channels:
        logo_attr = f' tvg-logo="{ch["stream_icon"]}"' if ch["stream_icon"] else ""
        group_attr = f' group-title="{ch["category_name"]}"'
        lines.append(f'#EXTINF:-1{logo_attr}{group_attr},{ch["name"]}')
        if PROXY_REDIRECT:
            ext = "m3u8" if output_type == "m3u8" else "ts"
            lines.append(f"{base_url}/live/{username}/{password}/{ch['stream_id']}.{ext}")
        else:
            lines.append(ch["url"])

    return Response("\n".join(lines) + "\n", mimetype="audio/x-mpegurl")


@app.route("/live/<username>/<password>/<stream_file>")
def play_stream(username, password, stream_file):
    if not is_authorized(username, password):
        return Response("Unauthorized", status=401)

    stream_id_str = stream_file.split(".")[0]
    channels, _ = get_playlist_data()

    for ch in channels:
        if str(ch["stream_id"]) == stream_id_str:
            return redirect(ch["url"], code=302)

    return Response("Stream not found", status=404)


if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
  
