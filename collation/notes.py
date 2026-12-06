# -*- coding: utf-8 -*-
"""把校勘者的取舍决策渲染为传统体例的校勘记与附录台账。"""
from __future__ import annotations

from typing import Any

from .normalize import norm_char

_CN = "一二三四五六七八九十"


def cn_num(n: int) -> str:
    if n <= 10:
        return _CN[n - 1]
    if n < 20:
        return "十" + (_CN[n - 11] if n > 10 else "")
    if n == 20:
        return "二十"
    if n < 30:
        return "二十" + _CN[n - 21]
    if n < 40:
        return "三十" + (_CN[n - 31] if n > 30 else "")
    return str(n)


def short_name(name: str) -> str:
    """『甲本 · 南宋庆元刻本（底本）』->『甲本』。"""
    for sep in ("·", "•", "・", "（", "(", "【", "—", "-", "　"):
        if sep in name:
            return name.split(sep, 1)[0].strip()
    return name.strip()


def _norm_reading(cjk: dict[str, str], vid: str) -> str:
    return "".join(norm_char(ch) for ch in cjk.get(vid, ""))


def _group_by_reading(vids: list[str], cjk: dict[str, str], base_key: str,
                      base_id: str) -> list[tuple[str, list[str]]]:
    groups: dict[str, list[str]] = {}
    for vid in vids:
        if vid == base_id:
            continue
        k = _norm_reading(cjk, vid)
        groups.setdefault(k, []).append(vid)
    return [(k, vs) for k, vs in groups.items() if k != base_key]


def _site_note(site: dict[str, Any], dec: dict[str, Any],
               vname: dict[str, str], base_id: str) -> str:
    adopt = dec.get("adopt") or base_id
    an = (dec.get("an") or "").strip()
    kind = site["kind"]
    cjk = site["cjk"]
    base_r = cjk.get(base_id, "")
    nm = {vid: short_name(n) for vid, n in vname.items()}
    base_key = _norm_reading(cjk, base_id)
    body = ""

    if kind == "punct":
        # 标点异文：逐本给出原标点
        parts = []
        for vid in vname:
            if vid == base_id:
                continue
            r = site["readings"].get(vid, "")
            br = site["readings"].get(base_id, "")
            if r != br:
                parts.append(f"{nm[vid]}作「{r or '无'}」")
        body = f"句读标点与{nm[base_id]}不同（{('、'.join(parts)) or '各本互异'}），不关字义，姑记于此。"

    elif kind == "transposition":
        swapped = list(site.get("swap_vids", []))
        if not swapped:  # 回退：按反转检测
            swapped = [v for v in vname if v != base_id
                       and len(cjk.get(v, "")) == 2
                       and _norm_reading(cjk, v) == base_key[::-1]]
        if adopt != base_id and adopt in swapped:
            body = (f"「{base_r}」，{nm[adopt]}作「{cjk.get(adopt, '')}」，"
                    f"乃两字倒文，今从{nm[adopt]}。")
        else:
            clauses = []
            seen: dict[str, list[str]] = {}
            for v in swapped:
                seen.setdefault(cjk.get(v, ""), []).append(v)
            for txt, vs in seen.items():
                clauses.append(f"{'、'.join(nm[v] for v in vs)}作「{txt}」")
            body = (f"「{base_r}」，{'；'.join(clauses) or '他本字序互倒'}，"
                    f"乃两字倒文，今从{nm[base_id]}乙正。")

    elif kind == "omission":
        omits = [v for v in site["empty_vids"] if v != base_id]
        if adopt == base_id or adopt not in omits:
            body = f"「{base_r}」，{'、'.join(nm[v] for v in omits)}脱文。"
        else:
            body = f"「{base_r}」，据{nm[adopt]}本删。"

    elif kind == "addition":
        adders = [v for v in vname if v != base_id and cjk.get(v, "")]
        if adopt == base_id:
            groups: dict[str, list[str]] = {}
            for v in adders:
                groups.setdefault(cjk.get(v, ""), []).append(v)
            clauses = [f"{'、'.join(nm[v] for v in vs)}衍「{txt}」"
                       for txt, vs in groups.items()]
            body = "；".join(clauses) + "。"
        else:
            body = f"「{cjk.get(adopt, '')}」，据{nm[adopt]}本补。"

    else:  # variant / mixed
        groups = _group_by_reading(list(vname.keys()), cjk, base_key, base_id)
        if adopt == base_id:
            clauses = [
                f"{'、'.join(nm[v] for v in vs)}作「{cjk[vs[0]]}」"
                for _k, vs in groups
            ]
            body = f"「{base_r}」"
            if clauses:
                body += "，" + "；".join(clauses)
            body += f"，今从{nm[base_id]}。"
        else:
            head = f"{nm[adopt]}作「{cjk.get(adopt, '')}」"
            rest = [
                f"{'、'.join(nm[v] for v in vs)}作「{cjk[vs[0]]}」"
                for _k, vs in groups if adopt not in vs
            ]
            body = f"「{base_r}」，" + "；".join([head] + rest) + f"，今从{nm[adopt]}。"

    if an:
        body += f" 校按：{an}"
    return body


def _dislocation_note(d: dict[str, Any], dec: dict[str, Any],
                      vname: dict[str, str]) -> str:
    vid = d["vid"]
    name = short_name(vname.get(vid, vid))
    moved = next(m for m in d["members"] if m["base_para"] == d["moved_base_para"])
    others = [m for m in d["members"] if m["base_para"] != d["moved_base_para"]]
    s = (f"{name}整段错简：「{moved['snippet']}……」（约{moved['len']}字）"
         f"在该本中移置")
    if others:
        o = others[0]
        s += f"于「{o['snippet']}……」一段之后"
        if len(others) > 1:
            s += "（并涉相邻段次序）"
    s += "，段落次第与底本相反。已按内容锚点对应归位对齐，校定正文仍依底本次第。"
    an = (dec.get("an") or "").strip()
    if an:
        s += f" 校按：{an}"
    return s


def _appendix(ctx: dict[str, Any]) -> str:
    groups = ctx.get("merge_groups", [])
    total = ctx["stats"]["merge_columns"]
    lines = [
        "",
        "附：异体字、避讳改字与繁简归并台账",
        "（以上差异先经归并，不视为真异文，不入正条校记；缺笔以录文标记核识。）",
        "",
    ]
    order = ["避讳", "异体字", "繁简/字形", "字形", "标点"]
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for g in groups:
        by_cat.setdefault(g["cat_label"], []).append(g)
    for label in order:
        gs = by_cat.get(label)
        if not gs:
            continue
        cols = sum(g["columns"] for g in gs)
        examples: list[str] = []
        for g in gs:
            for p in g["pairs"]:
                if p not in examples:
                    examples.append(p)
            if g["missing_columns"] and f"「{g['canon']}」缺笔" not in examples:
                examples.append(f"「{g['canon']}」避讳缺笔")
        shown = "、".join(examples[:20])
        if len(examples) > 20:
            shown += " 等"
        lines.append(f"· {label}：涉 {cols} 个对齐列；例：{shown or '—'}。")
    lines.append(f"合计归并异写字列 {total} 处。标点全半角、引号类等价已在对齐中自动通同。")
    return "\n".join(lines)


def generate_record(ctx: dict[str, Any], decisions: dict[str, Any],
                    options: dict[str, Any] | None = None) -> dict[str, Any]:
    """生成校勘记全文、条目结构化列表与校定正文。"""
    from .engine import build_critical_text  # 局部导入避免循环

    options = options or {}
    vname = {v["id"]: v["name"] for v in ctx["versions"]}
    base_id = ctx["base_id"]

    items: list[tuple[int, str, dict[str, Any], dict[str, Any]]] = []
    for s in ctx["sites"]:
        dec = decisions.get(s["id"]) or {}
        note = dec.get("note", s["note_default"])
        if note:
            items.append((s["col_start"], "site", s, dec))
    for d in ctx["dislocations"]:
        dec = decisions.get(d["id"]) or {}
        note = dec.get("note", True)
        if note:
            items.append((d.get("anchor_ci") or 0, "disl", d, dec))
    items.sort(key=lambda x: x[0])

    title = (options.get("title") or "文集").strip() or "文集"
    lines = [f"《{title}》校勘记", ""]
    entries: list[dict[str, Any]] = []
    for idx, (_order, kind, obj, dec) in enumerate(items, 1):
        if kind == "site":
            text = _site_note(obj, dec, vname, base_id)
        else:
            text = _dislocation_note(obj, dec, vname)
        cn = cn_num(idx)
        entries.append({"no": idx, "cn": cn, "id": obj["id"],
                        "kind": kind, "text": text})
        lines.append(f"{cn}、{text}")

    if options.get("appendix", True):
        lines.append(_appendix(ctx))

    lines.append("")
    lines.append("（本记由对勘工作台逐字比对辅助生成，取舍与按语已经校勘者核定。）")
    record = "\n".join(lines)

    critical = build_critical_text(
        ctx, decisions, bool(options.get("normalize_output", True))
    )
    return {"record": record, "critical_text": critical, "entries": entries}
