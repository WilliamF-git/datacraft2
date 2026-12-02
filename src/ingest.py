import hashlib
from pathlib import Path

import sc2reader
from sc2reader.events.game import CommandEvent, SelectionEvent, ControlGroupEvent, CameraEvent
from sc2reader.events.tracker import (
    UnitBornEvent, UnitInitEvent, UnitDoneEvent, UnitDiedEvent,
    UnitTypeChangeEvent, PlayerStatsEvent, UpgradeCompleteEvent,
)
from sqlalchemy import text


def num(v, cast=float):
    try:
        return cast(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def get_mmr(p):
    r = (getattr(p, "init_data", None) or {}).get("scaled_rating")
    return r if r and r > 0 else None


def find_player_id(conn, toon_handle, name):
    """Rattache une participation à un joueur suivi : compte exact d'abord, pseudo ensuite."""
    if toon_handle:
        row = conn.execute(
            text("SELECT player_id FROM player_accounts WHERE toon_handle = :t"),
            {"t": toon_handle},
        ).fetchone()
        if row:
            return row[0], "compte"
    row = conn.execute(
        text("SELECT player_id FROM player_aliases WHERE lower(alias) = lower(:n)"),
        {"n": name},
    ).fetchone()
    return (row[0], "pseudo") if row else (None, None)


def ingest_replay(engine, path):
    path = Path(path)
    h = file_hash(path)

    with engine.connect() as conn:
        existing = conn.execute(text("SELECT id FROM games WHERE replay_hash = :h"), {"h": h}).scalar()
    if existing:
        print(f"{path.name} : déjà importé (game {existing})")
        return existing

    replay = sc2reader.load_replay(str(path), load_level=4)

    with engine.begin() as conn:
        played_at = replay.date.replace(tzinfo=None) if replay.date else None
        game_id = conn.execute(text("""
            INSERT INTO games (replay_hash, map_name, played_at, duration_s, game_version, region)
            VALUES (:h, :map, :date, :dur, :ver, :region) RETURNING id
        """), {
            "h": h, "map": replay.map_name, "date": played_at,
            "dur": num(getattr(replay.game_length, "seconds", None), int),
            "ver": replay.release_string, "region": replay.region,
        }).scalar_one()

        # --- joueurs de la partie ---
        gp_by_pid = {}
        for p in replay.players:
            toon = getattr(p, "toon_handle", None)
            player_id, how = find_player_id(conn, toon, p.name)
            gp_id = conn.execute(text("""
                INSERT INTO game_players (game_id, player_id, pid, name, toon_handle, race, result, mmr)
                VALUES (:g, :pl, :pid, :name, :toon, :race, :res, :mmr) RETURNING id
            """), {
                "g": game_id, "pl": player_id, "pid": p.pid, "name": p.name, "toon": toon,
                "race": p.play_race, "res": p.result, "mmr": get_mmr(p),
            }).scalar_one()
            gp_by_pid[p.pid] = gp_id
            print(f"  joueur {p.pid} : {p.name} ({p.play_race}, {p.result})",
                  f"-> rattaché via {how}" if how else "")

        def gp_of(participant):
            pid = getattr(participant, "pid", None)
            return gp_by_pid.get(pid)

        # --- parcours des événements ---
        commands, selections, camera, unit_events, stats, upgrades = [], [], [], [], [], []

        for e in replay.events:
            name = type(e).__name__

            if isinstance(e, CameraEvent):
                gp = gp_of(getattr(e, "player", None))
                if gp:
                    camera.append(dict(g=game_id, gp=gp, f=e.frame, x=num(e.x), y=num(e.y)))

            elif isinstance(e, CommandEvent):
                gp = gp_of(getattr(e, "player", None))
                if gp:
                    target = getattr(e, "target", None)
                    commands.append(dict(
                        g=game_id, gp=gp, f=e.frame, s=e.second, t=name,
                        upd=name.startswith("Update"),
                        ab=getattr(e, "ability_name", None),
                        x=num(getattr(e, "x", None)), y=num(getattr(e, "y", None)),
                        tut=getattr(target, "name", None),
                        tuid=num(getattr(e, "target_unit_id", None), int),
                    ))

            elif isinstance(e, SelectionEvent):
                gp = gp_of(getattr(e, "player", None))
                if gp:
                    objs = [o for o in (getattr(e, "objects", None) or []) if o is not None]
                    selections.append(dict(
                        g=game_id, gp=gp, f=e.frame, s=e.second, t=name,
                        cg=num(getattr(e, "control_group", None), int),
                        ut=[o.name for o in objs] or None, n=len(objs),
                    ))

            elif isinstance(e, ControlGroupEvent):
                gp = gp_of(getattr(e, "player", None))
                if gp:
                    selections.append(dict(
                        g=game_id, gp=gp, f=e.frame, s=e.second, t=name,
                        cg=num(getattr(e, "control_group", None), int), ut=None, n=None,
                    ))

            elif isinstance(e, PlayerStatsEvent):
                gp = gp_of(getattr(e, "player", None))
                if gp:
                    stats.append(dict(
                        g=game_id, gp=gp, f=e.frame, s=e.second,
                        mc=e.minerals_current, vc=e.vespene_current,
                        mr=e.minerals_collection_rate, vr=e.vespene_collection_rate,
                        w=e.workers_active_count, fu=num(e.food_used), fm=num(e.food_made),
                        am=e.minerals_used_current_army, av=e.vespene_used_current_army,
                        ml=e.minerals_lost, mk=e.minerals_killed,
                    ))

            elif isinstance(e, UpgradeCompleteEvent):
                gp = gp_of(getattr(e, "player", None))
                if gp:
                    upgrades.append(dict(g=game_id, gp=gp, f=e.frame, s=e.second, u=e.upgrade_type_name))

            elif isinstance(e, (UnitBornEvent, UnitInitEvent, UnitDoneEvent,
                                UnitDiedEvent, UnitTypeChangeEvent)):
                unit = getattr(e, "unit", None)
                owner = getattr(e, "unit_controller", None) or getattr(unit, "owner", None)
                killer = getattr(e, "killing_player", None) or getattr(e, "killer", None)
                unit_events.append(dict(
                    g=game_id, f=e.frame, s=e.second, t=name.replace("Event", ""),
                    uid=num(getattr(e, "unit_id", None), int),
                    ut=getattr(e, "unit_type_name", None) or getattr(unit, "name", None),
                    own=gp_of(owner), kil=gp_of(killer) if isinstance(e, UnitDiedEvent) else None,
                    x=num(getattr(e, "x", None)), y=num(getattr(e, "y", None)),
                ))

        # --- insertions groupées ---
        def bulk(sql, rows):
            if rows:
                conn.execute(text(sql), rows)

        bulk("""INSERT INTO commands (game_id, game_player_id, frame, second, event_type, is_update,
                    ability_name, x, y, target_unit_type, target_unit_id)
                VALUES (:g, :gp, :f, :s, :t, :upd, :ab, :x, :y, :tut, :tuid)""", commands)
        bulk("""INSERT INTO selections (game_id, game_player_id, frame, second, event_type,
                    control_group, unit_types, unit_count)
                VALUES (:g, :gp, :f, :s, :t, :cg, :ut, :n)""", selections)
        bulk("""INSERT INTO camera (game_id, game_player_id, frame, x, y)
                VALUES (:g, :gp, :f, :x, :y)""", camera)
        bulk("""INSERT INTO unit_events (game_id, frame, second, event_type, unit_id, unit_type,
                    owner_game_player_id, killer_game_player_id, x, y)
                VALUES (:g, :f, :s, :t, :uid, :ut, :own, :kil, :x, :y)""", unit_events)
        bulk("""INSERT INTO player_stats (game_id, game_player_id, frame, second, minerals_current,
                    vespene_current, minerals_rate, vespene_rate, workers, food_used, food_made,
                    army_minerals, army_vespene, minerals_lost, minerals_killed)
                VALUES (:g, :gp, :f, :s, :mc, :vc, :mr, :vr, :w, :fu, :fm, :am, :av, :ml, :mk)""", stats)
        bulk("""INSERT INTO upgrades (game_id, game_player_id, frame, second, upgrade_name)
                VALUES (:g, :gp, :f, :s, :u)""", upgrades)

        print(f"{path.name} : game {game_id} importée -",
              f"{len(commands)} commandes, {len(selections)} sélections, {len(camera)} caméra,",
              f"{len(unit_events)} unit_events, {len(stats)} stats, {len(upgrades)} upgrades")
    return game_id


def ingest_folder(engine, folder):
    failed = []
    for p in sorted(Path(folder).glob("*.SC2Replay")):
        try:
            ingest_replay(engine, p)
        except Exception as ex:
            print(f"ÉCHEC {p.name} : {type(ex).__name__}: {ex}")
            failed.append(p.name)
    return failed