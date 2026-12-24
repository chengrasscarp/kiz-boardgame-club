#!/usr/bin/env python3
"""从 BGStatsExport.json 生成 js/data.js，按规则筛选数据。

筛选规则:
  - 线下地点：茨坝405(1)、茨坝104(2)、花园桌游小程序(8)、某人的家(10)、茨坝205(18)
  - 线上(BGA)：BoardGameArena(4)，仅保留含陈勇杰+至少另一研究生的对局，
    非研究生玩家显示为"歪果人"
  - 仅保留带有"研究生"标签 (tagRefId=3) 的玩家
  - 仅保留上述对局中出现的游戏
"""

import csv
import hashlib
import json
import os
import sys
from collections import Counter

# 依赖优先从项目内 _vendor 加载：WorkBuddy 托管的 Python 其 site-packages 会被
# 定期重置（opencc / pypinyin 已多次丢失），_vendor 由
#   pip install --target <repo>/_vendor opencc-python-reimplemented pypinyin
# 生成并随仓库存在，不受环境重置影响。
_VENDOR_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_vendor")
if os.path.isdir(_VENDOR_DIR) and _VENDOR_DIR not in sys.path:
    sys.path.insert(0, _VENDOR_DIR)

from opencc import OpenCC

# 简繁转换（用于游戏名搜索时简繁通用匹配，预计算无需前端依赖）
_CC_S2T = OpenCC('s2t')  # 简 -> 繁
_CC_T2S = OpenCC('t2s')  # 繁 -> 简


def _name_variants(name):
    """返回游戏名的 (简体版, 繁体版)，供搜索时双向匹配。"""
    return _CC_T2S.convert(name), _CC_S2T.convert(name)

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
INPUT_FILE = os.path.join(SCRIPT_DIR, "BGStatsExport.json")
OUTPUT_FILE = os.path.join(SCRIPT_DIR, "js", "data.js")
COLLECTION_CSV = os.path.join(SCRIPT_DIR, "collection.csv")

# 筛选参数
VALID_LOCATION_IDS = {1, 2, 4, 8, 10, 18, 20}  # 405, 104, BoardGameArena, 花园, 某人的家, 205, 昆明的某个角落
BGA_LOCATION_ID = 4                         # BoardGameArena
GRAD_STUDENT_TAG_ID = 3                     # 研究生标签
DEANONYMIZE_IDS = {1, 3, 4, 7, 17, 28, 31, 34}  # 保留真名: 陈勇杰、白如、梁能涛、朱晨阳、何林、王乐桐、郑学睿、单家琪
# 个别玩家在 BGStats 导出中的姓名有误，生成时强制覆盖为正确真名（避免改导出源）
PLAYER_NAME_OVERRIDE = {31: "郑学睿"}
CHEN_PLAYER_ID = 1                          # 陈勇杰

# 允许单人游玩的对局游戏：罪案疑云系列（单人破案），以及陈勇杰常独自游玩的
# 勃根地城堡豪華版(1)、卡斯卡迪亚之旅(23)、骸骨險境: 堅不可摧(28)、末世亲缘：斯旺之书(29)、
# 英雄止步(50)、Gloomhaven: Buttons & Bugs(66)、方舟保护区(67)、骰筑火星(74)、巫师飞塔(75)、
# 时空神探：库斯科1450(124)。这些游戏即便仅 1 名研究生成员（单人局）也保留统计。
SOLO_ALLOWED_GAME_IDS = {6, 16, 18, 19, 1, 23, 28, 29, 50, 66, 67, 74, 75, 124}

# 这些游戏的对局即便只有 1 名研究生成员参与也保留统计
# （单人破案类 罪案疑云系列，以及常由陈勇杰独自或带非成员朋友游玩的
# 欢迎来到月球、大西部开拓者：新西兰开拓史），其余游戏仍要求 ≥2 名研究生。
# 与 SOLO_ALLOWED_GAME_IDS 同源但语义不同：后者仅放宽"单人局过滤"，
# 本集合放宽"研究生人数 ≥2"的要求。
GRAD_EXEMPT_GAME_IDS = SOLO_ALLOWED_GAME_IDS | {
    33,   # 欢迎来到月球
    136,  # 大西部开拓者：新西兰开拓史
}

# 本地游戏封面覆盖：游戏名 -> 站点内相对路径。
LOCAL_GAME_IMAGES = {
    "三国杀：欢乐斗地主": "img/三国杀欢乐斗地主.jpg",
    "宝可梦：谁是火箭队？": "img/宝可梦：谁是火箭队？.jpg",
}


def load_data():
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def load_bgg_collection():
    """从 BGG 导出的 collection.csv 加载游戏详细信息。
    返回 dict: bgg_id (str) -> info dict
    """
    if not os.path.exists(COLLECTION_CSV):
        print("未找到 collection.csv，跳过 BGG 详细信息")
        return {}

    bgg_info = {}
    with open(COLLECTION_CSV, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            oid = row.get("objectid", "")
            if not oid:
                continue

            def safe_int(v, default=0):
                try:
                    return int(v) if v else default
                except Exception:
                    return default

            def safe_float(v, default=0):
                try:
                    return float(v) if v else default
                except Exception:
                    return default

            bgg_info[oid] = {
                "bggRank": safe_int(row.get("rank"), None) or None,
                "bggRating": safe_float(row.get("average"), 0),
                "complexity": round(safe_float(row.get("avgweight"), 0), 1),
                "yearPublished": safe_int(row.get("yearpublished"), 0),
                "bestPlayers": row.get("bggbestplayers", ""),
                "publishers": (row.get("version_publishers") or "").strip(),
                "originalName": (row.get("originalname") or "").strip(),
            }

    print(f"加载 BGG 收藏: {len(bgg_info)} 款游戏")
    return bgg_info


def filter_players(raw_players):
    """筛选带有'研究生'标签的玩家。"""
    players = []
    player_ids = set()

    for p in raw_players:
        tag_ids = {t["tagRefId"] for t in p.get("tags", [])}
        if GRAD_STUDENT_TAG_ID in tag_ids:
            avatar_color = None
            bga_username = ""
            try:
                meta = json.loads(p.get("metaData", "{}"))
                bga_username = (meta.get("bgaUsername") or "").strip()
                if p["id"] == 1:
                    avatar = meta.get("playerAvatar")
                    if avatar and avatar.get("color"):
                        h, s, b = avatar["color"]
                        avatar_color = f"hsl({int(h*360)},{int(s*100)}%,{int(b*80)}%)"
            except (json.JSONDecodeError, KeyError, ValueError):
                pass

            # 未从 BGA 拿到配色时，按 id+name 生成稳定的确定性配色，
            # 保证成员墙/领奖台每位成员都拥有彩色首字母头像
            if not avatar_color:
                digest = hashlib.md5(f"{p['id']}-{p['name']}".encode("utf-8")).hexdigest()
                hue = int(digest[:6], 16) % 360
                avatar_color = f"hsl({hue},48%,72%)"

            players.append({
                "id": p["id"],
                "name": p["name"],
                "avatarColor": avatar_color,
                "bgaUsername": bga_username,
            })
            player_ids.add(p["id"])

    return players, player_ids


def anonymize_players(players):
    """按真实姓名拼音顺序排序后分配匿名代号。白名单玩家保留真名。"""
    from pypinyin import lazy_pinyin
    sorted_players = sorted(players, key=lambda x: lazy_pinyin(x["name"]))

    counter = 1
    id_to_alias = {}
    for player in sorted_players:
        if player["id"] in DEANONYMIZE_IDS:
            continue
        id_to_alias[player["id"]] = f"桌友{counter:02d}"
        counter += 1

    for player in players:
        if player["id"] not in DEANONYMIZE_IDS:
            player["name"] = id_to_alias[player["id"]]
        elif player["id"] in PLAYER_NAME_OVERRIDE:
            player["name"] = PLAYER_NAME_OVERRIDE[player["id"]]

    return id_to_alias


def filter_plays(raw_plays, player_ids):
    """筛选有效地点 + 研究生参与的对局。

    线下地点：普通筛选，默认仅保留至少2名研究生的对局；
    GRAD_EXEMPT_GAME_IDS 中的游戏（罪案疑云系列、欢迎来到月球）仅 1 名研究生也保留。
    BGA 线上(id=4)：特殊处理——
      - 先检查筛选条件，通过后才创建歪果人
      - 必须包含陈勇杰(id=1) + 至少另1名研究生
      - 非研究生玩家替换为伪玩家"歪果人"
      - 标记 source='bga'
    返回: (plays, pseudo_players)
    """
    plays = []
    pseudo_players = []
    pseudo_next = [1]

    def get_pseudo_id():
        n = pseudo_next[0]
        pseudo_next[0] += 1
        pid = -n
        pseudo_players.append({"id": pid, "name": "歪果人", "bgaUsername": ""})
        return pid

    for p in raw_plays:
        lid = p.get("locationRefId")
        if lid not in VALID_LOCATION_IDS:
            continue

        is_bga = (lid == BGA_LOCATION_ID)

        # 第一步：统计已知研究生成员，判断是否通过筛选
        known_member_ids = set()
        for ps in p.get("playerScores", []):
            pid = ps.get("playerRefId")
            if pid in player_ids:
                known_member_ids.add(pid)

        if is_bga:
            if CHEN_PLAYER_ID not in known_member_ids:
                continue
            if len(known_member_ids) < 2:
                continue
        else:
            # 线下对局：地点需在白名单；默认要求 ≥2 名研究生成员，
            # 但 GRAD_EXEMPT_GAME_IDS 中的游戏（罪案疑云系列、欢迎来到月球）
            # 仅 1 名研究生参与也保留（单人破案 / 陈勇杰独自或带朋友游玩）
            min_grad = 1 if p.get("gameRefId") in GRAD_EXEMPT_GAME_IDS else 2
            if len(known_member_ids) < min_grad:
                continue

        # 第二步：通过筛选，构建 playerScores
        player_scores = []
        for ps in p.get("playerScores", []):
            pid = ps.get("playerRefId")
            if is_bga and pid not in player_ids:
                # BGA 对局中非研究生玩家 → 歪果人
                pseudo_pid = get_pseudo_id()
                player_scores.append({
                    "playerRefId": pseudo_pid,
                    "score": ps.get("score", ""),
                    "winner": ps.get("winner", False),
                    "rank": ps.get("rank", 0),
                })
            else:
                # 线下对局保留所有玩家，BGA 对局保留研究生玩家
                player_scores.append({
                    "playerRefId": pid,
                    "score": ps.get("score", ""),
                    "winner": ps.get("winner", False),
                    "rank": ps.get("rank", 0),
                })

        # 单人局过滤
        if len(player_scores) < 2 and p.get("gameRefId") not in SOLO_ALLOWED_GAME_IDS:
            continue

        play = {
            "uuid": p["uuid"],
            "gameRefId": p["gameRefId"],
            "locationRefId": lid,
            "playDateYmd": p["playDateYmd"],
            "playDate": p["playDate"],
            "durationMin": p.get("durationMin", 0),
            "board": p.get("board"),
            "comments": p.get("comments", ""),
            "playerScores": player_scores,
            "expansionPlays": [
                {"bggId": ep.get("bggId", 0), "gameRefId": ep.get("gameRefId")}
                for ep in (p.get("expansionPlays") or [])
            ],
        }
        if is_bga:
            play["source"] = "bga"

        plays.append(play)

    if pseudo_players:
        print(f"  BGA 伪玩家: {len(pseudo_players)} 个歪果人")

    return plays, pseudo_players


import re


def _copy_image(c):
    """返回副本的有效 BGG CDN 图片 URL（排除 previewthumb 预览图），否则空串。"""
    t = c.get("urlThumb", "") or c.get("urlImage", "")
    if not t or "cf.geekdo-images.com" not in t:
        return ""
    if "previewthumb" in t:
        return ""
    return t


def pick_primary_copy(copies):
    """挑选一款游戏的"主要拥有副本"。"""
    owned = [c for c in copies if c.get("statusOwned") == 1]
    pool = owned if owned else copies
    for c in pool:
        if _copy_image(c):
            return c
    return pool[0] if pool else None


def version_label(version_name, version_languages):
    """把 versionName + VersionLanguages 规范化成中文版本徽章文案。"""
    vn = version_name or ""
    langs = [x.strip() for x in (version_languages or "").split(",") if x.strip()]
    has_ch = ("Chinese" in langs) or ("Chinese" in vn)
    has_en = ("English" in langs) or ("English" in vn)
    if "Simplified" in vn or "Simplied" in vn:
        return "简体中文版"
    if "Traditional" in vn:
        return "繁体中文版"
    if has_ch and has_en and len(langs) == 2:
        return "中英双语版"
    if has_ch and len(langs) > 1:
        return "多语言版(含中文)"
    if has_ch:
        return "中文版"
    if has_en and not has_ch:
        return "英文版"
    if langs:
        return "多语言版"
    return ""


def _owned_version_fields(copies):
    """返回 (ownedThumb, ownedVersionLabel)。"""
    primary = pick_primary_copy(copies)
    if not primary:
        return "", ""
    owned_thumb = _copy_image(primary)
    vl = ""
    m = re.search(r'"VersionLanguages":"([^"]*)"', primary.get("metaData", ""))
    if m:
        vl = m.group(1)
    return owned_thumb, version_label(primary.get("versionName", ""), vl)


def filter_games(raw_games, play_counts, bgg_collection, base_play_counts):
    """保留所有拥有（含曾拥有已出售）的游戏，附带游玩次数和 BGG 详细信息。

    纳入口径：
      - 现拥有（statusOwned==1）→ 正常计入；
      - 曾拥有但已出售（statusPrevOwned==1 且 statusOwned!=1）→ 计入历史对局统计，
        并打「已出」标记，但不进入「近期上新」。
    """
    games = []
    for g in raw_games:
        owned = any(c.get("statusOwned") == 1 for c in g.get("copies", []))
        prev_owned = any(c.get("statusPrevOwned") == 1 for c in g.get("copies", []))
        if not owned and not prev_owned:
            continue
        sold = bool(prev_owned and not owned)  # 曾拥有、现已不在手
        # 曾拥有已出售的游戏：仅当其确有对局记录（"曾拥有且玩过"）才纳入统计
        if sold and play_counts.get(g["id"], 0) == 0:
            continue

        bgg_id = str(g.get("bggId", 0))
        bgg = bgg_collection.get(bgg_id, {})

        owned_thumb, owned_version_label = _owned_version_fields(g.get("copies", []))

        local_img = LOCAL_GAME_IMAGES.get(g["name"], "")
        thumb_url = local_img or g.get("urlThumb", "")
        # 本地镜像封面优先：tools/mirror_covers.py 会下载到 img/covers/<id>.<ext>，
        # 这样访问者网络打不开 cf.geekdo-images.com 时封面也能从本站同源加载。
        mirror_thumb = ""
        for _ext in (".jpg", ".png", ".webp"):
            _cand = f"img/covers/{g['id']}{_ext}"
            if os.path.isfile(os.path.join(SCRIPT_DIR, _cand)):
                mirror_thumb = _cand
                break
        if mirror_thumb:
            thumb_url = mirror_thumb
            if owned_thumb:
                owned_thumb = mirror_thumb

        games.append({
            "id": g["id"],
            "name": g["name"],
            "nameSim": _name_variants(g["name"])[0],
            "nameTrad": _name_variants(g["name"])[1],
            "bggId": g.get("bggId", 0),
            "minPlayers": g.get("minPlayerCount", 1),
            "maxPlayers": g.get("maxPlayerCount", 99),
            "urlThumb": thumb_url,
            "isExpansion": g.get("isExpansion", 0),
            "playCount": play_counts.get(g["id"], 0),
            "bggRank": bgg.get("bggRank"),
            "bggRating": bgg.get("bggRating", 0),
            "complexity": bgg.get("complexity", 0),
            "yearPublished": bgg.get("yearPublished", 0),
            "bestPlayers": bgg.get("bestPlayers", ""),
            "publishers": bgg.get("publishers", ""),
            "originalName": bgg.get("originalName", ""),
            "copies": [{
                "gameName": c.get("gameName", g["name"]),
                "urlThumb": c.get("urlThumb", ""),
            } for c in g.get("copies", [])[:1]],
            "ownedThumb": owned_thumb,
            "ownedVersionLabel": owned_version_label,
            "playedStandalone": base_play_counts.get(g["id"], 0) > 0,
            "sold": sold,
        })
    return games


def filter_locations(raw_locations):
    """只保留筛选后的地点。"""
    return [{
        "id": l["id"],
        "name": l["name"],
    } for l in raw_locations if l["id"] in VALID_LOCATION_IDS]


def compute_play_counts(plays):
    """计算每款游戏的总游玩次数，含扩展游玩。"""
    counts = Counter()
    for p in plays:
        counts[p["gameRefId"]] += 1
        for ep in p.get("expansionPlays", []):
            counts[ep["gameRefId"]] += 1
    return counts


def compute_stats(plays, players, games, play_counts):
    """计算常用统计数据。"""
    owned_ids = {g["id"] for g in games}
    base_counts = Counter(p["gameRefId"] for p in plays)
    pure_expansion_ids = {
        g["id"] for g in games
        if g.get("isExpansion") and base_counts.get(g["id"], 0) == 0
    }
    owned_play_counts = Counter({
        gid: c for gid, c in play_counts.items()
        if gid in owned_ids and gid not in pure_expansion_ids
    })
    top_games = [
        {"gameRefId": gid, "count": count}
        for gid, count in owned_play_counts.most_common(10)
    ]

    player_play_count = Counter()
    for p in plays:
        if p["gameRefId"] not in owned_ids:
            continue
        for ps in p["playerScores"]:
            player_play_count[ps["playerRefId"]] += 1

    top_players = [
        {"playerRefId": pid, "count": count}
        for pid, count in player_play_count.most_common(10)
    ]

    return {
        "totalPlays": len(plays),
        "totalPlayers": len(players),
        "totalGames": len(games),
        "avgPlaysPerGame": round(len(plays) / len(games), 1) if games else 0,
        "avgPlaysPerPlayer": round(len(plays) / len(players), 1) if players else 0,
        "topGames": top_games,
        "topPlayers": top_players,
    }


def compute_record_holders(plays, games, player_id_to_name, no_points_map):
    """为每款"需要记分"的游戏计算最佳单局分数保持者，回填 recordHolder。"""
    by_game = {}
    for p in plays:
        gid = p["gameRefId"]
        board = p.get("board") or ""
        # 排除双人版图、3v3 等非标准模式的记分（如沙丘 3v3 团队模式得分不可与标准局比较）
        if "双人版图" in board or "3v3" in board:
            continue
        lower_better = (p.get("scoringSetting") == 2)
        for ps in p.get("playerScores", []):
            raw = ps.get("score")
            if raw in (None, ""):
                continue
            try:
                val = float(raw)
            except (TypeError, ValueError):
                continue
            if val == 0 and not lower_better:
                continue
            by_game.setdefault(gid, []).append(
                (val, ps.get("playerRefId"), p.get("playDateYmd", ""), lower_better)
            )

    for g in games:
        gid = g["id"]
        if no_points_map.get(gid, False):
            g["recordHolder"] = None
            continue
        recs = by_game.get(gid)
        if not recs:
            g["recordHolder"] = None
            continue
        lower_better = recs[0][3]
        if lower_better:
            best_val = min(r[0] for r in recs)
        else:
            best_val = max(r[0] for r in recs)
        holders = [r for r in recs if r[0] == best_val]
        holders.sort(key=lambda r: -int(r[2]) if str(r[2]).isdigit() else 0)
        seen = set()
        deduped = []
        for r in holders:
            if r[1] in seen:
                continue
            seen.add(r[1])
            deduped.append(r)
        holders = deduped
        # 跳过歪果人等伪玩家
        holders = [r for r in holders if r[1] in player_id_to_name]
        if not holders:
            g["recordHolder"] = None
            continue
        names = [player_id_to_name.get(r[1], "未知玩家") for r in holders]
        dates = [str(r[2]) for r in holders]
        score_disp = str(int(best_val)) if best_val == int(best_val) else str(best_val)
        g["recordHolder"] = {
            "names": names,
            "score": score_disp,
            "dates": dates,
            "lowerBetter": lower_better,
        }


def sanity_report(data, players, player_ids, plays, pseudo_players, removed_by_game):
    """数据自检报告：列出被静默丢弃或未解析的数据，防止漏数。

    覆盖：
    1. 地点未收录（VALID_LOCATION_IDS 之外）被跳过的对局
    2. 有效地点但无研究生参与的线下对局 / 不满足规则的 BGA 对局 / 被过滤的单人局
    3. 游戏未入库导致被移除的对局
    4. 对局中出现但未解析的玩家（页面显示为「玩家」）
    5. 零对局的研究生成员
    """
    raw_plays = data.get("plays", [])
    raw_locations = {l["id"]: l["name"] for l in data.get("locations", [])}
    raw_games = {g["id"]: g["name"] for g in data.get("games", [])}
    raw_players = {p["id"]: p["name"] for p in data.get("players", [])}

    warnings = []

    # 1+2. 逐场分类原始对局的丢弃原因
    skipped_loc = Counter()
    no_grad = 0
    bga_rejected = 0
    solo_dropped = 0
    for p in raw_plays:
        lid = p.get("locationRefId")
        if lid not in VALID_LOCATION_IDS:
            skipped_loc[lid] += 1
            continue
        pss = p.get("playerScores", [])
        member_cnt = sum(1 for ps in pss if ps.get("playerRefId") in player_ids)
        if lid == BGA_LOCATION_ID:
            has_chen = any(ps.get("playerRefId") == CHEN_PLAYER_ID for ps in pss)
            if not has_chen or member_cnt < 2:
                bga_rejected += 1
                continue
        elif member_cnt < 2:
            # 豁免游戏（罪案疑云系列、欢迎来到月球）仅 1 名研究生也保留，不计入被跳过
            if member_cnt == 1 and p.get("gameRefId") in GRAD_EXEMPT_GAME_IDS:
                pass
            else:
                no_grad += 1
                continue
        if len(pss) < 2 and p.get("gameRefId") not in SOLO_ALLOWED_GAME_IDS:
            solo_dropped += 1

    for lid, cnt in sorted(skipped_loc.items(), key=lambda x: -x[1]):
        warnings.append(
            f"地点未收录：「{raw_locations.get(lid, '?')}」(id={lid}) 的 {cnt} 场对局被跳过，"
            f"如需收录请将其加入 VALID_LOCATION_IDS"
        )
    if no_grad:
        warnings.append(f"{no_grad} 场线下对局因研究生成员不足 2 人参与被跳过")
    if bga_rejected:
        warnings.append(f"{bga_rejected} 场 BGA 对局因不满足规则（需陈勇杰+另1名成员）被跳过")
    if solo_dropped:
        warnings.append(f"{solo_dropped} 场单人局被跳过（罪案疑云等白名单除外）")

    # 3. 库外游戏对局被移除
    if removed_by_game:
        cnt_by_game = Counter(p["gameRefId"] for p in removed_by_game)
        for gid, cnt in sorted(cnt_by_game.items(), key=lambda x: -x[1]):
            warnings.append(
                f"游戏未入库：「{raw_games.get(gid, '?')}」(id={gid}) 的 {cnt} 场对局被移除"
            )

    # 4. 对局中未解析的玩家（前端显示为「玩家」）
    known_ids = player_ids | {pp["id"] for pp in pseudo_players}
    unknown = Counter()
    for p in plays:
        for ps in p["playerScores"]:
            pid = ps["playerRefId"]
            if pid not in known_ids:
                unknown[pid] += 1
    for pid, cnt in sorted(unknown.items(), key=lambda x: -x[1]):
        warnings.append(
            f"玩家未解析：「{raw_players.get(pid, '?')}」(id={pid}) 出现在 {cnt} 场对局中，"
            f"页面显示为「玩家」；如需显示真名，请在 BGStats 中为其添加研究生标签"
        )

    # 5. 零对局的研究生成员（用源数据真名展示，便于核对）
    played = set()
    for p in plays:
        for ps in p["playerScores"]:
            played.add(ps["playerRefId"])
    idle = [raw_players.get(pl["id"], pl["name"]) for pl in players if pl["id"] not in played]
    if idle:
        warnings.append(f"{len(idle)} 名研究生成员没有任何对局：{'、'.join(idle)}")

    print("\n=== 数据自检 ===")
    if not warnings:
        print("  ✓ 未发现问题")
    else:
        for w in warnings:
            print(f"  ⚠ {w}")


def main():
    print(f"读取 {INPUT_FILE} ...")
    data = load_data()

    print("筛选玩家（研究生）...")
    players, player_ids = filter_players(data.get("players", []))

    print("筛选对局（含线上 BGA 按规则过滤）...")
    plays, pseudo_players = filter_plays(data.get("plays", []), player_ids)

    print("计算游玩次数（含扩展）...")
    play_counts = compute_play_counts(plays)
    print("计算本体游玩次数...")
    base_play_counts = Counter(p["gameRefId"] for p in plays)

    print("加载 BGG 收藏信息...")
    bgg_collection = load_bgg_collection()

    print("筛选游戏...")
    games = filter_games(data.get("games", []), play_counts, bgg_collection, base_play_counts)

    # 仅保留游戏库内的对局，使全站总对局数与成员墙/个人主页/排行榜口径完全一致
    owned_ids = {g["id"] for g in games}
    before_count = len(plays)
    removed_by_game = [p for p in plays if p["gameRefId"] not in owned_ids]
    plays = [p for p in plays if p["gameRefId"] in owned_ids]
    play_counts = compute_play_counts(plays)
    print(f"  过滤库外游戏对局: {before_count} -> {len(plays)} 场")

    print("筛选地点...")
    locations = filter_locations(data.get("locations", []))

    print("匿名化玩家名称...")
    id_to_alias = anonymize_players(players)

    # 头像存在性检测：文件名与最终显示名一致（匿名化后的「桌友NN」自然无照片），
    # 前端据此决定是否输出 <img>，避免为无照片成员发起必然 404 的请求。
    print("检测成员头像...")
    for p in players:
        p["hasAvatar"] = os.path.isfile(
            os.path.join(SCRIPT_DIR, "img", p["name"] + ".jpg")
        )

    print("计算统计数据...")
    stats = compute_stats(plays, players, games, play_counts)

    print("计算各游戏的记分记录保持者...")
    player_id_to_name = {p["id"]: p["name"] for p in players}
    no_points_map = {g["id"]: bool(g.get("noPoints")) for g in data.get("games", [])}
    compute_record_holders(plays, games, player_id_to_name, no_points_map)

    print(f"\n=== 筛选结果 ===")
    print(f"  玩家: {len(players)} 人")
    bga_count = sum(1 for p in plays if p.get("source") == "bga")
    print(f"  对局: {len(plays)} 场（其中 BGA 线上 {bga_count} 场）")
    print(f"  游戏: {len(games)} 款")
    print(f"  地点: {len(locations)} 个")

    sanity_report(data, players, player_ids, plays, pseudo_players, removed_by_game)

    output = {
        "players": players,
        "plays": plays,
        "games": games,
        "locations": locations,
        "stats": stats,
        "pseudoPlayers": pseudo_players,
    }

    # 紧凑输出：data.js 为机器生成、不参与人工评审，压缩空白可显著降低加载体积
    json_str = json.dumps(output, ensure_ascii=False, separators=(",", ":"))
    js_content = f"// Auto-generated by generate_data.py. DO NOT EDIT.\nwindow.KIZ_DATA = {json_str};\n"

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write(js_content)

    print(f"\n已生成 {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
