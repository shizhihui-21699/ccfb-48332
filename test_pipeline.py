#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对勘引擎自检：用虚构样例验证归并、脱衍、倒文、错简与校勘记生成。

运行：python3 test_pipeline.py
"""
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from collation import engine, notes, sample


def main() -> int:
    versions = sample.SAMPLE_VERSIONS
    ctx = engine.run_collation(versions, sample.SAMPLE_BASE_ID)
    stats = ctx["stats"]

    print("=== 统计 ===")
    print(json.dumps(stats, ensure_ascii=False, indent=2))

    print("\n=== 校点（按底本次序）===")
    for s in ctx["sites"]:
        readings = " | ".join(
            f"{v['label']}={s['cjk'].get(v['id'], '') or '∅'}"
            for v in ctx["versions"]
        )
        tag = f"[{s['id']} {s['kind']}]" + (f" 第{s['no']}处" if s["no"] else " 标点(不出校)")
        if s["dislocation"]:
            tag += f" <{s['dislocation']}错简段内>"
        print(f"{tag}  span={s['base_span']!r}")
        print(f"    {readings}")

    print("\n=== 错简 ===")
    for d in ctx["dislocations"]:
        print(d["id"], d["vid"], "moved para", d["moved_base_para"],
              "snippet:", d["moved_snippet"], "len:", d["moved_len"])
        for m in d["members"]:
            print("   base#", m["base_para"], "-> v#", m["v_para"], m["snippet"])

    print("\n=== 归并台账 ===")
    for g in ctx["merge_groups"]:
        print(f"[{g['cat_label']}] 键={g['canon']} 列数={g['columns']} "
              f"缺笔列={g['missing_columns']}  pairs={g['pairs'][:8]}")

    # ---- 断言 ----
    errors = []

    def check(cond, msg):
        print(("PASS " if cond else "FAIL ") + msg)
        if not cond:
            errors.append(msg)

    check(stats["version_count"] == 5, "五个版本")
    check(stats["base_chars"] >= 900, f"底本正文约千字（实际 {stats['base_chars']} 字）")
    check(stats["column_count"] > 1000, f"对齐列数 {stats['column_count']}")
    check(stats["dislocation_count"] == 1, "检出 1 段错简（丁本）")
    d = ctx["dislocations"][0]
    check(d["vid"] == "v4" and d["moved_base_para"] == 6,
          "错简定位为丁本第五正文段（P5 移至篇末）")

    kinds = {}
    for s in ctx["sites"]:
        kinds[s["kind"]] = kinds.get(s["kind"], 0) + 1
    print("kind counts:", kinds)
    check(kinds.get("transposition", 0) == 3, f"3 处倒文（实际 {kinds.get('transposition')}）")
    check(kinds.get("omission", 0) >= 1, "至少 1 处脱文")
    check(kinds.get("addition", 0) >= 2, "至少 2 处衍文（短语+单字）")
    check(kinds.get("variant", 0) >= 6, f"至少 6 处真异文（实际 {kinds.get('variant')}）")
    check(kinds.get("punct", 0) >= 1, "至少 1 处标点差异")

    # 关键站点内容核验
    def site_by_base_span(span):
        return next((s for s in ctx["sites"] if s["base_span"].replace("，", "").replace("。", "").startswith(span) or span in s["base_span"]), None)

    s_song = next((s for s in ctx["sites"]
                   if s["cjk"].get("v2") == "涛" and s["cjk"].get("v1") == "声"), None)
    check(s_song is not None and s_song["kind"] == "variant", "松声/松涛 真异文成点")

    s_swap1 = next((s for s in ctx["sites"] if s["cjk"].get("v2") == "夕朝"), None)
    check(s_swap1 is not None and s_swap1["kind"] == "transposition", "乙本 朝夕→夕朝 识别为一处倒文")

    s_omit = next((s for s in ctx["sites"] if "滃然满谷" in s["base_span"]), None)
    check(s_omit is not None and s_omit["kind"] == "omission" and s_omit["cjk"].get("v4") == "",
          "丁本脱『滃然满谷』归为一处脱文")

    s_add1 = next((s for s in ctx["sites"] if s["cjk"].get("v4") == "观者皆叹息"), None)
    check(s_add1 is not None and s_add1["kind"] == "addition", "丁本衍『观者皆叹息』归为一处衍文")

    s_add2 = next((s for s in ctx["sites"] if s["cjk"].get("v4") == "矣" and s["kind"] == "addition"), None)
    check(s_add2 is not None, "丁本衍『矣』成点")

    s_swap2 = next((s for s in ctx["sites"] if s["cjk"].get("v4") == "书琴"), None)
    check(s_swap2 is not None and s_swap2["kind"] == "transposition", "丁本 琴书→书琴 倒文")

    s_swap3 = next((s for s in ctx["sites"] if s["cjk"].get("v3") == "石木"), None)
    check(s_swap3 is not None and s_swap3["kind"] == "transposition", "丙本 木石→石木 倒文（在错简段内）")
    check(s_swap3["dislocation"] == d["id"], "错简段内校点打上错简标记")

    s_er = next((s for s in ctx["sites"] if s["cjk"].get("v5") == "爾" and s["cjk"].get("v1") == "汝"), None)
    check(s_er is not None, "戊本 汝→爾 真异文")

    # 归并核验：玄/元 同列且标避讳；峯/峰、羣/群、雲/云 等
    def column_with_chars(target):
        for c in ctx["columns"]:
            chs = {cell["ch"] for cell in c["cells"].values() if cell}
            if target <= chs:
                return c
        return None

    c_xuan = column_with_chars({"玄", "元"})
    check(c_xuan is not None and c_xuan["status"] == "merged", "玄/元 避讳改字归并为同列")
    check("避讳" in (c_xuan.get("mr") or []), f"玄列归并缘由含避讳（{c_xuan.get('mr')}）")
    c_zhen = column_with_chars({"祯", "真"})
    check(c_zhen is not None and c_zhen["status"] == "merged", "祯/真 避讳归并")
    c_heng = column_with_chars({"恒", "常"})
    check(c_heng is not None and c_heng["status"] == "merged", "恒/常 避讳归并")
    c_hong = column_with_chars({"弘", "宏"})
    check(c_hong is not None and c_hong["status"] == "merged", "弘/宏 清讳归并")
    c_qun = column_with_chars({"群", "羣"})
    check(c_qun is not None and c_qun["status"] == "merged", "群/羣 异体归并")
    c_yun = column_with_chars({"云", "雲"})
    check(c_yun is not None and c_yun["status"] == "merged", "云/雲 繁简归并")
    # 缺笔标记
    missing_cells = [cell for c in ctx["columns"] for cell in c["cells"].values() if cell and cell.get("missing")]
    check(len(missing_cells) >= 2, f"缺笔标记保留（{len(missing_cells)} 个缺笔字）")

    # 归并列不得成为校点
    merged_only_sites = [s for s in ctx["sites"]
                         if all(ctx["columns"][ci]["status"] == "merged" for ci in s["cols"])]
    check(not merged_only_sites, "纯归并差异不产生校点")

    # ---- 生成校勘记（默认决策：从底本、默认出校）----
    pctx = engine.prepare_context(versions, sample.SAMPLE_BASE_ID)
    decisions = {s["id"]: {"adopt": sample.SAMPLE_BASE_ID, "note": s["note_default"], "an": ""}
                 for s in ctx["sites"]}
    for dlt in ctx["dislocations"]:
        decisions[dlt["id"]] = {"adopt": sample.SAMPLE_BASE_ID, "note": True, "an": ""}
    gen = notes.generate_record(pctx, decisions, {"title": sample.SAMPLE_TITLE,
                                                    "appendix": True, "normalize_output": True})
    print("\n=== 校勘记（默认取舍）===")
    print(gen["record"][:2200])
    check("校勘记" in gen["record"] and "一、" in gen["record"], "校勘记成文并编号")
    check("错简" in gen["record"], "校勘记含错简条")
    check("滃然满谷" in gen["record"], "校勘记含脱文条")
    check("观者皆叹息" in gen["record"], "校勘记含衍文条")
    check("归并台账" in gen["record"], "校勘记附归并台账")
    check("松涛" not in gen["critical_text"], "默认从底本：正文作松声（无松涛）")
    check("观者皆叹息" not in gen["critical_text"], "默认从底本：正文不含丁本衍句")
    check("滃然满谷" in gen["critical_text"], "默认从底本：正文保留脱文所脱之句")
    check("雲壑" not in gen["critical_text"] and "云壑" in gen["critical_text"],
          "统一通行字：戊本繁体归并后正文作云壑")

    # ---- 改取舍：松声改从乙本作松涛；脱文处从丁本删 ----
    dec2 = json.loads(json.dumps(decisions))
    dec2[s_song["id"]]["adopt"] = "v2"
    dec2[s_omit["id"]]["adopt"] = "v4"
    gen2 = notes.generate_record(pctx, dec2, {"title": sample.SAMPLE_TITLE,
                                                "appendix": False, "normalize_output": False})
    check("松涛" in gen2["critical_text"] and "松声泠然" not in gen2["critical_text"],
          "改从乙本后校定正文用『松涛』")
    check("滃然满谷" not in gen2["critical_text"], "从丁本删后正文无『滃然满谷』")
    check("今从乙本" in gen2["record"], "校勘记出现『今从乙本』")

    print("\n=== 校定正文（改取舍后，前 400 字）===")
    print(gen2["critical_text"][:400])

    print("\n" + ("全部通过 ✅" if not errors else f"{len(errors)} 项失败 ❌"))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
