"""Reggeli témaradar.

1. A hirekx archívumából (utolsó 2 nap) témákat képez és forrásszám szerint rangsorol.
2. A channels.txt csatornáin megkeresi a kiugró friss videókat (nézettség / csatornaátlag).
3. Ha van ANTHROPIC_API_KEY, Claude műsor-briefet ír belőlük, különben sima listát küld.
4. Telegramra küldi, és elmenti a reports/<dátum>.json-ba.

Csak standard library, nincs requirements.txt.
"""
import json
import os
import statistics
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Budapest")
HIREKX_ARCHIVE = os.environ.get("HIREKX_ARCHIVE", "hirekx/archive")
DAYS_BACK = 2
RECENT_HOURS = 48
CLAUDE_MODEL = "claude-sonnet-5-5"


def http_json(url, data=None, headers=None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.load(r)


# ---------- hirekx témák ----------

def load_news(today):
    by_group = {}
    for d in range(DAYS_BACK):
        path = f"{HIREKX_ARCHIVE}/{today - timedelta(days=d)}.json"
        if not os.path.exists(path):
            print(f"⚠️ nincs archívum: {path}")
            continue
        with open(path, encoding="utf-8") as f:
            for it in json.load(f):
                old = by_group.get(it["group_id"])
                if not old or (it.get("sources_count") or 0) > (old.get("sources_count") or 0):
                    by_group[it["group_id"]] = it
    return list(by_group.values())


def merge_topics(items):
    """A hirekx történeteket csoportosít; azokat vonjuk egy témába, amelyeknek ≥2 közös címkéjük van."""
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    shared = Counter()
    by_tag = {}
    for i, it in enumerate(items):
        for t in set(it.get("tags") or []):
            for j in by_tag.get(t, []):
                shared[(j, i)] += 1
            by_tag.setdefault(t, []).append(i)
    for (a, b), n in shared.items():
        if n >= 2:
            parent[find(a)] = find(b)

    groups = {}
    for i, it in enumerate(items):
        groups.setdefault(find(i), []).append(it)

    topics = []
    for members in groups.values():
        members.sort(key=lambda x: -(x.get("sources_count") or 0))
        topics.append({
            "title": members[0].get("title_hu", ""),
            "sources": sum(m.get("sources_count") or 0 for m in members),
            "stories": [m.get("title_hu", "") for m in members[:4]],
            "tags": [t for t, _ in Counter(t for m in members for t in m.get("tags") or []).most_common(6)],
            "category": members[0].get("category", ""),
        })
    topics.sort(key=lambda t: -t["sources"])
    return topics


# ---------- YouTube ----------

def yt(path, **params):
    params["key"] = os.environ["YOUTUBE_API_KEY"]
    return http_json(f"https://www.googleapis.com/youtube/v3/{path}?{urllib.parse.urlencode(params)}")


def read_channels(path="channels.txt"):
    with open(path, encoding="utf-8") as f:
        return [line.split("#")[0].strip() for line in f if line.split("#")[0].strip()]


def channel_videos(ref):
    """~3 kvóta-egység csatornánként (a napi keret 10 000)."""
    ch = yt("channels", part="snippet,contentDetails", **({"id": ref} if ref.startswith("UC") else {"forHandle": ref})).get("items")
    if not ch:
        return None, []
    uploads = ch[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ids = [i["contentDetails"]["videoId"] for i in yt("playlistItems", part="contentDetails", playlistId=uploads, maxResults=30).get("items", [])]
    if not ids:
        return ch[0]["snippet"]["title"], []
    return ch[0]["snippet"]["title"], yt("videos", part="snippet,statistics", id=",".join(ids)).get("items", [])


def outliers(channel, videos, now):
    """Friss (48 órán belüli) videók szorzója = nézettség / a csatorna régebbi videóinak mediánja.
    shortcut: a Shorts és a hosszú videók közös mediánba kerülnek, és a nagyon friss videó még alulbecsült; ha zavar, külön kell kezelni."""
    recent, baseline = [], []
    for v in videos:
        published = datetime.fromisoformat(v["snippet"]["publishedAt"].replace("Z", "+00:00"))
        views = int(v.get("statistics", {}).get("viewCount", 0))
        (recent if now - published < timedelta(hours=RECENT_HOURS) else baseline).append((v, views))
    if len(baseline) < 5:
        return []
    median = statistics.median(views for _, views in baseline) or 1
    return [{
        "channel": channel,
        "title": v["snippet"]["title"],
        "views": views,
        "ratio": round(views / median, 1),
        "url": f"https://youtu.be/{v['id']}",
    } for v, views in recent]


def collect_videos(now):
    if not os.environ.get("YOUTUBE_API_KEY"):
        return [], ["nincs YOUTUBE_API_KEY, a YouTube-rész kimaradt"]
    found, problems = [], []
    for ref in read_channels():
        try:
            name, vids = channel_videos(ref)
        except Exception as e:  # egy rossz csatorna ne állítsa le a riportot
            problems.append(f"{ref}: hiba ({e})")
            continue
        if name is None:
            problems.append(f"{ref}: nem található, javítsd a channels.txt-ben")
            continue
        found += outliers(name, vids, now)
    found.sort(key=lambda v: -v["ratio"])
    return found, problems


# ---------- riport ----------

def plain_report(topics, videos):
    lines = ["📰 TOP TÉMÁK (hirekx, utolsó 2 nap)"]
    lines += [f"{i}. {t['title']} – {t['sources']} forrás" for i, t in enumerate(topics[:10], 1)]
    if videos:
        lines += ["", "🎙 KIUGRÓ VIDEÓK (×csatornaátlag)"]
        lines += [f"{v['ratio']}× {v['channel']}: {v['title']} ({v['views']:,} néző) {v['url']}" for v in videos[:10]]
    return "\n".join(lines)


def claude_brief(topics, videos):
    data = json.dumps({"hirtemak": topics[:20], "videok": videos[:20]}, ensure_ascii=False)
    prompt = f"""Egy magyar reggeli közéleti műsor szerkesztőjének írsz briefet.
Adatok (JSON): "hirtemak" = az elmúlt 2 nap hírtémái, "sources" = hány hírforrás írt róluk;
"videok" = friss YouTube/podcast videók, "ratio" = hányszor több nézést kaptak, mint a csatornájuk szokásos videói.

Válaszd ki a műsorhoz az 5 legerősebb témát. Ahol egy hírtéma és egy videó ugyanarról szól, kösd össze őket.
Témánként: cím; 2-3 mondat arról, mi történt; miért pörög (csak a megadott számokra hivatkozz, semmit ne találj ki);
egy javasolt szög vagy kérdés a műsorhoz; a kapcsolódó videó linkje, ha van.
A végén "Kiugró videók": a 3 legnagyobb szorzójú videó, soronként egy.
Sima szöveg, Markdown nélkül (Telegramra megy), emojis témaszámozással.

{data}"""
    r = http_json(
        "https://api.anthropic.com/v1/messages",
        {"model": CLAUDE_MODEL, "max_tokens": 2500, "messages": [{"role": "user", "content": prompt}]},
        {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
    )
    return r["content"][0]["text"]


def send_telegram(text):
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat):
        print("ℹ️ nincs Telegram beállítva, csak kiírom:\n" + text)
        return
    for i in range(0, len(text), 4000):  # Telegram üzenetlimit: 4096 karakter
        http_json(f"https://api.telegram.org/bot{token}/sendMessage",
                  {"chat_id": chat, "text": text[i:i + 4000], "disable_web_page_preview": True})


def main():
    now = datetime.now(timezone.utc)
    today = now.astimezone(TZ).date()
    topics = merge_topics(load_news(today))
    videos, problems = collect_videos(now)

    text = None
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            text = claude_brief(topics, videos)
        except Exception as e:  # ha a Claude-hívás elszáll, a sima lista akkor is kimegy
            problems.append(f"Claude-összefoglaló hiba: {e}")
    text = f"☀️ Témaradar – {today}\n\n" + (text or plain_report(topics, videos))
    if problems:
        text += "\n\n⚠️ " + "\n⚠️ ".join(problems)

    send_telegram(text)
    os.makedirs("reports", exist_ok=True)
    with open(f"reports/{today}.json", "w", encoding="utf-8") as f:
        json.dump({"topics": topics[:30], "videos": videos[:30], "problems": problems, "message": text}, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
