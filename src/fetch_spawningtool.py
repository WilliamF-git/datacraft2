"""Télécharge des replays depuis Spawning Tool et les importe en base.

Usage :
    python fetch_spawningtool.py crawl "<URL de la liste filtrée>"
    python fetch_spawningtool.py run [--limit N] [--retry-failed]
    python fetch_spawningtool.py status
"""
import argparse
import os
import re
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import requests
from sqlalchemy import create_engine, text

import ingest

BASE = "https://lotv.spawningtool.com"
SOURCE = "spawningtool"
REPLAY_DIR = Path("/app/replays/spawningtool")
DELAY = 1.5                       # secondes entre deux requêtes
DELETE_AFTER_IMPORT = False       # laisser False (voir explications)
HEADERS = {"User-Agent": "sc2-clemito-project (contact: william.friedrich01@gmail.com)"}   # mets ton e-mail

ID_RE = re.compile(r"/(\d+)/download/")
PAGES_RE = re.compile(r"Page\s+\d+\s+of\s+(\d+)")

session = requests.Session()
session.headers.update(HEADERS)
engine = create_engine(os.environ["DATABASE_URL"])


def get(url):
    last = None
    for attempt in range(4):
        try:
            r = session.get(url, timeout=60)
            if r.status_code == 429 or r.status_code >= 500:
                last = f"HTTP {r.status_code}"
                time.sleep(10 * (attempt + 1))
                continue
            r.raise_for_status()
            return r
        except requests.RequestException as ex:
            last = str(ex)
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"échec réseau : {last}")


def with_page(url, page):
    u = urlparse(url)
    q = dict(parse_qsl(u.query))
    q["p"] = str(page)
    return urlunparse(u._replace(query=urlencode(q)))


def crawl(listing_url):
    """Parcourt la liste filtrée et remplit replay_queue."""
    html = get(with_page(listing_url, 1)).text
    m = PAGES_RE.search(html)
    total = int(m.group(1)) if m else 1
    if not m:
        print("Nombre de pages introuvable : seule la page 1 sera lue")
    print(f"{total} page(s) à parcourir")

    added = 0
    for page in range(1, total + 1):
        if page > 1:
            time.sleep(DELAY)
            html = get(with_page(listing_url, page)).text
        ids = list(dict.fromkeys(ID_RE.findall(html)))
        if not ids:
            print(f"page {page} : aucun replay trouvé, arrêt")
            break
        with engine.begin() as conn:
            for sid in ids:
                res = conn.execute(text(
                    "INSERT INTO replay_queue (source, source_id) VALUES (:s, :i) "
                    "ON CONFLICT DO NOTHING"), {"s": SOURCE, "i": sid})
                added += res.rowcount
        print(f"page {page}/{total} : {len(ids)} replays, {added} nouveaux au total")
    status()


def download(sid):
    path = REPLAY_DIR / f"{sid}.SC2Replay"
    if path.exists():
        return path
    r = get(f"{BASE}/{sid}/download/")
    if r.content[:3] != b"MPQ":
        raise RuntimeError("le fichier reçu n'est pas un replay (connexion requise ?)")
    tmp = path.with_suffix(".part")
    tmp.write_bytes(r.content)
    tmp.rename(path)
    time.sleep(DELAY)
    return path


def set_status(sid, st, game_id=None, error=None):
    with engine.begin() as conn:
        conn.execute(text(
            "UPDATE replay_queue SET status=:st, game_id=:g, error=:e, updated_at=now() "
            "WHERE source=:s AND source_id=:i"),
            {"st": st, "g": game_id, "e": error, "s": SOURCE, "i": sid})


def run(limit=None, retry_failed=False):
    REPLAY_DIR.mkdir(parents=True, exist_ok=True)
    statuses = ["pending", "failed"] if retry_failed else ["pending"]
    with engine.connect() as conn:
        ids = [r[0] for r in conn.execute(text(
            "SELECT source_id FROM replay_queue "
            "WHERE source=:s AND status = ANY(:st) ORDER BY source_id::int DESC"),
            {"s": SOURCE, "st": statuses})]
    if limit:
        ids = ids[:limit]

    for n, sid in enumerate(ids, 1):
        print(f"[{n}/{len(ids)}] replay {sid}")
        try:
            path = download(sid)
            game_id = ingest.ingest_replay(engine, path)
            with engine.begin() as conn:
                conn.execute(text(
                    "UPDATE games SET source=:s, source_id=:i "
                    "WHERE id=:g AND source_id IS NULL"),
                    {"s": SOURCE, "i": sid, "g": game_id})
            set_status(sid, "done", game_id=game_id)
            if DELETE_AFTER_IMPORT:
                path.unlink(missing_ok=True)
        except KeyboardInterrupt:
            print("Interrompu : la file reprendra où elle s'est arrêtée")
            break
        except Exception as ex:
            print(f"  ÉCHEC : {type(ex).__name__}: {ex}")
            set_status(sid, "failed", error=f"{type(ex).__name__}: {ex}"[:500])
    status()


def status():
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT status, count(*) FROM replay_queue WHERE source=:s GROUP BY status"),
            {"s": SOURCE}).fetchall()
    print("File d'attente :", {st: n for st, n in rows} or "vide")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("crawl"); c.add_argument("url")
    r = sub.add_parser("run"); r.add_argument("--limit", type=int); r.add_argument("--retry-failed", action="store_true")
    sub.add_parser("status")
    a = ap.parse_args()
    if a.cmd == "crawl":
        crawl(a.url)
    elif a.cmd == "run":
        run(a.limit, a.retry_failed)
    else:
        status()
