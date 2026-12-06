# -*- coding: utf-8 -*-
"""对勘引擎。

流水线：
  1. 录文解析：标记〔缺笔〕→ token 上的 missing；逐字切分为 字/标点 token。
  2. 段落级锚点匹配：以规范化后的整段签名做相似度 + 贪心一一配对。
     —— 某本整段错简时，错段仍能按内容锚到底本对应段落，不会因顺序颠倒而
        把全文对齐搅乱；配对结果再做逆序检测，产出“错简”记录。
  3. 段内逐字全局对齐（Needleman-Wunsch 风格 DP）：
     对齐键经 normalize 归并（异体/避讳/繁简同键）；DP 内置 2×2 交叉
     “倒文”操作，使两字倒文在对齐中保持为一个交换单元。
  4. 把各本 pairwise 对齐投影到底本坐标，合成一张统一列表；
     连续的差异/脱衍列归并为一个“校点（site）”，倒文单列一类。
  5. 汇总归并台账、统计；generate_record() 依据校勘者取舍生成校勘记与校定正文。
"""
from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any

from .normalize import (
    MISSING_MARKERS,
    char_info,
    is_punct_char,
    merge_reason_for_chars,
    norm_char,
    token_key,
)

# 段落匹配阈值（规范化后已消去异体/避讳/繁简差异，真实异文只占很少字）
PARA_MATCH_THRESHOLD = 0.55


# ---------------------------------------------------------------------------
# 1. 录文解析
# ---------------------------------------------------------------------------
def parse_paragraph(line: str) -> list[dict[str, Any]]:
    """把一行（一段）录文切成 token 列表。

    token: {'ch': 原字, 'type': 'c'|'p', 'missing': bool}
    「字〔缺笔〕」中的标记被消费，仅给前一个字打 missing。
    """
    toks: list[dict[str, Any]] = []
    i = 0
    n = len(line)
    while i < n:
        marker_hit = None
        for m in MISSING_MARKERS:
            if line.startswith(m, i):
                marker_hit = m
                break
        if marker_hit is not None:
            if toks:
                toks[-1]["missing"] = True
            i += len(marker_hit)
            continue
        ch = line[i]
        if ch in " \t　":
            i += 1
            continue
        toks.append({
            "ch": ch,
            "type": "p" if is_punct_char(ch) else "c",
            "missing": False,
        })
        i += 1
    return toks


def parse_text(text: str) -> list[list[dict[str, Any]]]:
    """按换行分段落；空行忽略。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    paras: list[list[dict[str, Any]]] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        paras.append(parse_paragraph(line))
    return paras


def char_signature(tokens: list[dict[str, Any]]) -> str:
    """规范化后的纯字签名（忽略标点），用于段落相似度。"""
    return "".join(norm_char(t["ch"]) for t in tokens if t["type"] == "c")


def similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


# ---------------------------------------------------------------------------
# 2. 段落锚点匹配 + 错简检测
# ---------------------------------------------------------------------------
def match_paragraphs(base_paras: list[list[dict]],
                    other_paras: list[list[dict]]) -> tuple[list[tuple[int, int, float]], list[int], list[int]]:
    """贪心最大权重一一配对。返回 (pairs[(base_pi, v_pi, sim)], base未配, v未配)。"""
    sb = [char_signature(p) for p in base_paras]
    sv = [char_signature(p) for p in other_paras]
    cand: list[tuple[float, int, int]] = []
    for bi, a in enumerate(sb):
        for vi, b in enumerate(sv):
            r = similarity(a, b)
            if r >= PARA_MATCH_THRESHOLD:
                cand.append((r, bi, vi))
    cand.sort(key=lambda x: (-x[0], x[1], x[2]))
    used_b: set[int] = set()
    used_v: set[int] = set()
    pairs: list[tuple[int, int, float]] = []
    for r, bi, vi in cand:
        if bi in used_b or vi in used_v:
            continue
        used_b.add(bi)
        used_v.add(vi)
        pairs.append((bi, vi, r))
    pairs.sort(key=lambda x: x[0])
    base_unmatched = [i for i in range(len(base_paras)) if i not in used_b]
    v_unmatched = [i for i in range(len(other_paras)) if i not in used_v]
    return pairs, base_unmatched, v_unmatched


def _snippet(tokens: list[dict], length: int = 14) -> str:
    out = "".join(t["ch"] for t in tokens if t["type"] == "c")
    return out[:length]


def detect_dislocations(vid: str,
                        pairs: list[tuple[int, int, float]],
                        base_paras: list[list[dict]],
                        v_paras: list[list[dict]]) -> list[dict[str, Any]]:
    """通过配对段落的次序逆序检测整段错简，并用并查集聚成错简簇。"""
    parent: dict[int, int] = {}

    def find(x: int) -> int:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for b1, v1, _ in pairs:
        find(b1)
    for i, (b1, v1, _) in enumerate(pairs):
        for b2, v2, _ in pairs[i + 1:]:
            if (b1 - b2) * (v1 - v2) < 0:  # 次序交叉 => 错简
                union(b1, b2)

    clusters: dict[int, set[int]] = {}
    for b, _v, _r in pairs:
        if b in parent:
            clusters.setdefault(find(b), set()).add(b)
    # 只保留确实含逆序边的簇：簇内任意两点间存在交叉（并查集只在交叉时连边）
    dislos: list[dict[str, Any]] = []
    for comp in clusters.values():
        bps = sorted(comp)
        # 验证簇内确有逆序
        pv = {b: v for b, v, _ in pairs}
        inverted = any((b1 - b2) * (pv[b1] - pv[b2]) < 0
                       for i, b1 in enumerate(bps) for b2 in bps[i + 1:])
        if not inverted or len(bps) < 2:
            continue
        members = []
        for b in bps:
            vpi = pv[b]
            members.append({
                "base_para": b,
                "v_para": vpi,
                "snippet": _snippet(base_paras[b]),
                "len": sum(1 for t in base_paras[b] if t["type"] == "c"),
                "v_snippet": _snippet(v_paras[vpi]),
            })
        # 被移动的段：在该本中相对底本次序位移最大（v_pos - base_para 最大）者
        moved = max(members, key=lambda m: m["v_para"] - m["base_para"])
        did = f"D{len(dislos) + 1}"
        dislos.append({
            "id": did,
            "vid": vid,
            "base_paras": bps,
            "members": members,
            "moved_base_para": moved["base_para"],
            "moved_snippet": moved["snippet"],
            "moved_len": moved["len"],
            "anchor_ci": None,
        })
    return dislos


# ---------------------------------------------------------------------------
# 3. 段内逐字对齐（含倒文交换操作）
# ---------------------------------------------------------------------------
def align_tokens(b_tokens: list[dict], v_tokens: list[dict]) -> list[dict[str, Any]]:
    """返回正向操作序列。

    操作：match / mismatch（对角）、del（底本有、该本无 = 脱）、
    ins（该本有、底本无 = 衍）、swap（两字交叉等价的倒文，一次消费 2+2）。
    匹配键已经过异体/避讳/繁简归并。
    """
    n, m = len(b_tokens), len(v_tokens)
    bk = [token_key(t["ch"], t["type"] == "p") for t in b_tokens]
    vk = [token_key(t["ch"], t["type"] == "p") for t in v_tokens]

    dp = [[0] * (m + 1) for _ in range(n + 1)]
    choice: list[list[str | None]] = [[None] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        dp[i][0] = -i
        choice[i][0] = "del"
    for j in range(1, m + 1):
        dp[0][j] = -j
        choice[0][j] = "ins"

    for i in range(1, n + 1):
        for j in range(1, m + 1):
            eq = bk[i - 1] == vk[j - 1]
            best = dp[i - 1][j - 1] + (2 if eq else -1)
            ch = "match" if eq else "mismatch"
            d_del = dp[i - 1][j] - 1
            if d_del > best:
                best, ch = d_del, "del"
            d_ins = dp[i][j - 1] - 1
            if d_ins > best:
                best, ch = d_ins, "ins"
            if i >= 2 and j >= 2:
                cross = bk[i - 2] == vk[j - 1] and bk[i - 1] == vk[j - 2]
                if cross:
                    d_swap = dp[i - 2][j - 2] + 2
                    if d_swap > best:
                        best, ch = d_swap, "swap"
            dp[i][j] = best
            choice[i][j] = ch

    ops: list[dict[str, Any]] = []
    i, j = n, m
    while i > 0 or j > 0:
        c = choice[i][j]
        if c in ("match", "mismatch"):
            ops.append({"op": c, "b": i - 1, "v": j - 1})
            i -= 1
            j -= 1
        elif c == "del":
            ops.append({"op": "del", "b": i - 1})
            i -= 1
        elif c == "ins":
            ops.append({"op": "ins", "v": j - 1})
            j -= 1
        elif c == "swap":
            ops.append({"op": "swap", "b": i - 2, "v": j - 2})
            i -= 2
            j -= 2
        else:  # 理论不可达
            break
    ops.reverse()
    return ops


def _cell(tok: dict[str, Any]) -> dict[str, Any]:
    return {"ch": tok["ch"], "type": tok["type"], "missing": bool(tok.get("missing"))}


# ---------------------------------------------------------------------------
# 4. 统一列表 + 校点提取
# ---------------------------------------------------------------------------
KIND_LABEL = {
    "variant": "异文",
    "omission": "脱文",
    "addition": "衍文",
    "transposition": "倒文",
    "punct": "标点",
    "mixed": "差异",
}


def run_collation(versions: list[dict[str, Any]], base_id: str | None = None) -> dict[str, Any]:
    """执行完整对勘，返回 JSON 安全的结果对象（含列、校点、错简、台账、统计）。"""
    if len(versions) < 2:
        raise ValueError("至少需要两个版本的录文")
    vlist = [dict(v) for v in versions]
    ids = [v["id"] for v in vlist]
    if not ids:
        raise ValueError("没有版本")
    if base_id not in ids:
        base_id = ids[0]
    base = next(v for v in vlist if v["id"] == base_id)
    others = [v for v in vlist if v["id"] != base_id]
    all_ids = ids

    parsed = {v["id"]: parse_text(v["text"]) for v in vlist}
    base_paras = parsed[base_id]

    # 底本扁平 token 与段落区间（全局 ti）
    base_flat: list[dict[str, Any]] = []
    para_spans: list[tuple[int, int]] = []
    for p in base_paras:
        st = len(base_flat)
        base_flat.extend(p)
        para_spans.append((st, len(base_flat)))

    columns: list[dict[str, Any]] = []
    dislocations: list[dict[str, Any]] = []

    for bpi, bpara in enumerate(base_paras):
        b_ti0, _b_ti1 = para_spans[bpi]
        B = bpara
        nB = len(B)

        anchor_cols: list[dict[str, Any]] = []
        for k, tok in enumerate(B):
            anchor_cols.append({
                "kind": tok["type"],
                "para": bpi,
                "bt": b_ti0 + k,
                "gpos": None,
                "cells": {base_id: _cell(tok)},
                "swap": [],
                "status": None,
                "site_id": None,
                "ci": None,
            })
        insert_slots: dict[int, list[dict[str, Any]]] = {k: [] for k in range(nB + 1)}

        # 该底本段与各本段落的配对（错简时配对到物理位置不同的段）
        para_pairs: dict[str, tuple[int, float]] = {}
        unmatched_v_paras: dict[str, list[int]] = {}
        for ov in others:
            vid = ov["id"]
            vpairs, _bu, vu = match_paragraphs(base_paras, parsed[vid])
            for bi, vpi, r in vpairs:
                if bi == bpi:
                    para_pairs[vid] = (vpi, r)
            unmatched_v_paras[vid] = vu

        for ov in others:
            vid = ov["id"]
            if vid not in para_pairs:
                continue  # 该本无对应段：此段各列该本皆空，自然归为脱文
            vpi, _r = para_pairs[vid]
            V = parsed[vid][vpi]
            ops = align_tokens(B, V)
            bi = 0
            for op in ops:
                c = op["op"]
                if c in ("match", "mismatch"):
                    bk, vj = op["b"], op["v"]
                    anchor_cols[bk]["cells"][vid] = _cell(V[vj])
                    bi = bk + 1
                elif c == "del":
                    bi = op["b"] + 1
                elif c == "ins":
                    vj = op["v"]
                    insert_slots[bi].append({
                        "kind": V[vj]["type"],
                        "para": bpi,
                        "bt": None,
                        "gpos": b_ti0 + bi,
                        "cells": {vid: _cell(V[vj])},
                        "swap": [],
                        "status": None,
                        "site_id": None,
                        "ci": None,
                    })
                elif c == "swap":
                    b0, v0 = op["b"], op["v"]
                    anchor_cols[b0]["cells"][vid] = _cell(V[v0])
                    anchor_cols[b0 + 1]["cells"][vid] = _cell(V[v0 + 1])
                    anchor_cols[b0]["swap"].append(vid)
                    anchor_cols[b0 + 1]["swap"].append(vid)
                    bi = b0 + 2

        # 按槽位组装本段列序
        for k in range(nB + 1):
            columns.extend(insert_slots[k])
            if k < nB:
                columns.append(anchor_cols[k])

        # 该本独有段落（理论上样例没有；作为段末衍文块挂接）
        for ov in others:
            vid = ov["id"]
            for vpi in unmatched_v_paras.get(vid, []):
                V = parsed[vid][vpi]
                for tok in V:
                    columns.append({
                        "kind": tok["type"],
                        "para": bpi,
                        "bt": None,
                        "gpos": para_spans[bpi][1],
                        "cells": {vid: _cell(tok)},
                        "swap": [],
                        "status": None,
                        "site_id": None,
                        "ci": None,
                    })

        # 段落分隔列
        if bpi < len(base_paras) - 1:
            columns.append({
                "kind": "break",
                "para": bpi,
                "bt": None,
                "gpos": None,
                "cells": {},
                "swap": [],
                "status": "break",
                "site_id": None,
                "ci": None,
            })

    # 错简检测（每个非底本一次）
    for ov in others:
        vid = ov["id"]
        pairs, _bu, _vu = match_paragraphs(base_paras, parsed[vid])
        dislocations.extend(detect_dislocations(vid, pairs, base_paras, parsed[vid]))

    # 列编号 + 状态分类
    for ci, col in enumerate(columns):
        col["ci"] = ci
        if col["kind"] == "break":
            col["status"] = "break"
            continue
        present = [c for c in col["cells"].values() if c]
        keys = {token_key(c["ch"], c["type"] == "p") for c in present}
        raw_chars = [c["ch"] for c in present]
        any_missing = any(c.get("missing") for c in present)
        has_gap = len(present) < len(all_ids)
        if len(keys) == 1 and not has_gap:
            if len(set(raw_chars)) > 1 or any_missing:
                col["status"] = "merged"
                col["mr"] = merge_reason_for_chars(raw_chars, any_missing)
            else:
                col["status"] = "equal"
        elif len(keys) == 1 and has_gap:
            col["status"] = "gap"
        else:
            col["status"] = "diff"

    # 校点归组：从 diff/gap 起，连续的 diff/gap/merged 列归为一处；
    # 遇到完全相同的 equal 列或段分隔即断开。
    sites: list[dict[str, Any]] = []
    ncol = len(columns)
    i = 0
    while i < ncol:
        if columns[i]["status"] in ("diff", "gap"):
            start = i
            j = i
            while j + 1 < ncol and columns[j + 1]["status"] in ("diff", "gap", "merged"):
                j += 1
            run = columns[start:j + 1]
            sites.append(_make_site(run, start, j, columns, all_ids, base_id, base_flat, dislocations))
            i = j + 1
        else:
            i += 1

    # 统一分配校点 ID（按底本次序）
    for idx, s in enumerate(sites, 1):
        s["id"] = f"S{idx:03d}"

    # 回填列的 site_id 与错简 anchor_ci
    for s in sites:
        for ci in s["cols"]:
            columns[ci]["site_id"] = s["id"]
    for d in dislocations:
        related = [c["ci"] for c in columns
                   if c.get("para") in d["base_paras"] and c["kind"] != "break"]
        d["anchor_ci"] = min(related) if related else 0

    # 真实校点编号（标点类不占号）
    real_no = 0
    for s in sites:
        if s["note_default"]:
            real_no += 1
            s["no"] = real_no
        else:
            s["no"] = None

    merge_groups = _aggregate_merges(columns)
    counts = {"variant": 0, "omission": 0, "addition": 0,
              "transposition": 0, "punct": 0, "mixed": 0}
    for s in sites:
        counts[s["kind"]] = counts.get(s["kind"], 0) + 1
    merge_cols = sum(1 for c in columns if c["status"] == "merged")

    payload = {
        "versions": [{"id": v["id"], "label": v.get("label", ""), "name": v["name"]} for v in vlist],
        "base_id": base_id,
        "columns": columns,
        "sites": sites,
        "dislocations": dislocations,
        "merge_groups": merge_groups,
        "stats": {
            "version_count": len(vlist),
            "base_chars": sum(1 for t in base_flat if t["type"] == "c"),
            "column_count": len(columns),
            "site_count": len(sites),
            "real_site_count": real_no,
            "merge_columns": merge_cols,
            "dislocation_count": len(dislocations),
            **counts,
        },
        "policy": {
            "auto_merge": "异体字、避讳改字与缺笔、繁简字形先归并，不算真异文，不出校；",
            "note_default": "真异文、脱文、衍文、两字倒文、整段错简默认出校；标点句读差异默认不出校，可在右栏逐处改判。",
        },
    }
    return payload


def _make_site(run: list[dict], start: int, end: int, columns: list[dict],
               all_ids: list[str], base_id: str, base_flat: list[dict],
               dislos: list[dict]) -> dict[str, Any]:
    readings: dict[str, str] = {}
    cjk: dict[str, str] = {}
    for vid in all_ids:
        full, chars = [], []
        for col in run:
            cell = col["cells"].get(vid)
            if cell:
                full.append(cell["ch"])
                if cell["type"] == "c":
                    chars.append(cell["ch"])
        readings[vid] = "".join(full)
        cjk[vid] = "".join(chars)

    swap_vids = sorted({vid for col in run for vid in col.get("swap", [])})
    all_punct = all(
        all(cell is None or cell["type"] == "p" for cell in col["cells"].values())
        for col in run
    )

    base_cjk = cjk.get(base_id, "")
    reversed_swap = False
    for vid in all_ids:
        if vid == base_id:
            continue
        rv, bv = cjk.get(vid, ""), base_cjk
        if len(rv) == 2 and len(bv) == 2:
            if "".join(norm_char(x) for x in rv) == "".join(norm_char(x) for x in bv[::-1]):
                reversed_swap = True

    empty_vids = [vid for vid in all_ids if cjk.get(vid, "") == ""]

    if all_punct:
        kind = "punct"
    elif swap_vids or reversed_swap:
        kind = "transposition"
    elif base_cjk == "":
        kind = "addition"
    elif any(v != base_id and cjk.get(v, "") == "" for v in all_ids):
        kind = "omission"
    else:
        kind = "variant"

    paras = sorted({col["para"] for col in run if col.get("para") is not None})
    did = None
    for d in dislos:
        if set(paras) & set(d["base_paras"]):
            did = d["id"]
            break

    bts = [col["bt"] for col in run if col.get("bt") is not None]
    before = after = base_span = ""
    if bts:
        a, b = min(bts), max(bts)
        base_span = "".join(base_flat[t]["ch"] for t in range(a, b + 1))
        before = "".join(base_flat[t]["ch"] for t in range(max(0, a - 10), a))
        after = "".join(base_flat[t]["ch"] for t in range(b + 1, min(len(base_flat), b + 11)))

    return {
        "id": None,
        "kind": kind,
        "no": None,
        "col_start": start,
        "col_end": end,
        "cols": [col["ci"] for col in run],
        "readings": readings,
        "cjk": cjk,
        "swap_vids": swap_vids,
        "empty_vids": empty_vids,
        "note_default": kind != "punct",
        "dislocation": did,
        "paras": paras,
        "base_span": base_span,
        "before": before,
        "after": after,
    }


def _aggregate_merges(columns: list[dict]) -> list[dict[str, Any]]:
    """把 merged 列按规范字聚成台账组。"""
    groups: dict[str, dict[str, Any]] = {}
    cat_label = {"taboo": "避讳", "variant": "异体字", "script": "繁简/字形", "punct": "标点"}
    cat_rank = {"taboo": 0, "variant": 1, "script": 2, "punct": 3}
    for col in columns:
        if col["status"] != "merged":
            continue
        chars = [c["ch"] for c in col["cells"].values() if c]
        missing = any(c.get("missing") for c in col["cells"].values() if c)
        for ch in set(chars):
            canon = norm_char(ch)
            info = char_info(ch)
            cat = info[0] if info else "script" if ch != canon else "same"
            key = canon
            g = groups.setdefault(key, {
                "canon": canon, "cat": cat, "cat_label": cat_label.get(cat, "字形"),
                "pairs": set(), "columns": 0, "missing_columns": 0,
                "_cats": set(),
            })
            g["_cats"].add(cat)
            if ch != canon:
                g["pairs"].add(f"{ch}→{canon}")
        # 列计数挂到该列主要规范键上（取第一个非自身映射）
        canon_keys = {norm_char(ch) for ch in chars}
        for ck in canon_keys:
            g = groups.get(ck)
            if g is not None:
                g["columns"] += 1
                if missing:
                    g["missing_columns"] += 1
    out = []
    for g in groups.values():
        cats = [c for c in g["_cats"] if c in cat_rank]
        cat = sorted(cats, key=lambda c: cat_rank[c])[0] if cats else "same"
        pairs = sorted(g["pairs"])
        out.append({
            "canon": g["canon"],
            "cat": cat,
            "cat_label": cat_label.get(cat, "字形"),
            "pairs": pairs,
            "columns": g["columns"],
            "missing_columns": g["missing_columns"],
        })
    out.sort(key=lambda g: (cat_rank.get(g["cat"], 9), g["canon"]))
    return out


# ---------------------------------------------------------------------------
# 5. 校勘记生成 + 校定正文重建
# ---------------------------------------------------------------------------
def build_critical_text(ctx: dict[str, Any], decisions: dict[str, Any],
                        normalize_output: bool) -> str:
    """按取舍把校点应用到底本 token 流，重建校定正文（保留段落换行）。"""
    columns = ctx["columns"]
    base_id = ctx["base_id"]

    # 底本 token 与段落边界由 prepare_context 注入（run_collation 的公开结果不含原文）
    base_flat = ctx["_base_flat"]
    para_end = set(ctx["_para_end"])
    total = len(base_flat)

    replace_edits: dict[int, tuple[int, str]] = {}
    insert_edits: dict[int, list[str]] = {}
    for site in ctx["sites"]:
        dec = decisions.get(site["id"], {}) or {}
        adopt = dec.get("adopt") or base_id
        repl = site["readings"].get(adopt, "")
        if normalize_output:
            repl = "".join(norm_char(ch) for ch in repl)
        run = columns[site["col_start"]:site["col_end"] + 1]
        bts = [c["bt"] for c in run if c.get("bt") is not None]
        if bts:
            a, b = min(bts), max(bts)
            replace_edits[a] = (b, repl)
        else:
            gpos = next((c["gpos"] for c in run if c.get("gpos") is not None), total)
            insert_edits.setdefault(gpos, []).append(repl)

    out: list[str] = []
    for txt in insert_edits.get(0, []):
        out.append(txt)
    i = 0
    while i < total:
        if i in replace_edits:
            end, txt = replace_edits[i]
            out.append(txt)
            i = end + 1
            continue
        tok = base_flat[i]
        out.append(norm_char(tok["ch"]) if normalize_output else tok["ch"])
        if i in para_end:
            out.append("\n")
        i += 1
    for txt in insert_edits.get(total, []):
        out.append(txt)
    return "".join(out).strip("\n")


def prepare_context(versions: list[dict[str, Any]], base_id: str | None) -> dict[str, Any]:
    """run_collation 并注入正文重建所需的底本 token/段落边界（不进 JSON）。"""
    ctx = run_collation(versions, base_id)
    base_id = ctx["base_id"]
    base_text = next(v["text"] for v in versions if v["id"] == base_id)
    paras = parse_text(base_text)
    flat: list[dict] = []
    para_end: set[int] = set()
    for p in paras:
        flat.extend(p)
        para_end.add(len(flat) - 1)
    ctx["_base_flat"] = flat
    ctx["_para_end"] = para_end
    return ctx
