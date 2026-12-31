#!/usr/bin/env python3
"""回帰テスト: 新しいビルドが来たときの取りこぼし・空欄・日付の取り違え (2026-12-31 追加)

実行: python3 tests/test_new_builds.py
依存: python3 標準ライブラリのみ。ネットワークアクセスなし。

背景 (判断ログ D-2026-12-31): 2026-12-10 / 12-20 の自動収集が続けて失敗した。
  a. 既知の列でも表に無い月だと track が null になる (CP3A の 2026-12 配信分)
  b. SCOPE_PREFIXES に無い列を警告なしに捨てる (CP4A = Android 17 QPR2。2026-11 から 7 件)
  c. security_patch を「配信月の Bulletin」で推測し、実物と違う日付を載せる
     (CP3A.261005.002.A2 は 12 月配信だが、OTA の中の日付は 2026-10-05)

固定する契約:
  1. 既知の列の、表に無い後の月 -> monthly
  2. 未知のメインライン列 (xP1A〜xP4A) で既知の Android 版 -> 初月 qpr / 以降 monthly
  3. それ以外の未知の列 (新機種の列・新しい Android 版) -> 黙って捨てず非0終了し、名前を出す
  4. security_patch は OTA 実物の値を最優先
  5. 実物の値が無く、配信月とビルドID の月が違うときは推測せず null
  6. Android 15 以前の行は従来どおり対象外 (3 の停止対象にもしない)
"""
import json
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))
import parse_builds  # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))


BULLETIN = "<table>" + "".join(
    f"<tr><td>{name} {y}</td><td>English</td><td>{name} 6, {y}</td><td>{y}-{m:02d}-05</td></tr>"
    for name, y, m in [("October", 2026, 10), ("December", 2026, 12), ("January", 2027, 1),
                       ("March", 2027, 3), ("April", 2027, 4)]) + "</table>"


def run(rows, ota_patch=None):
    """合成した行を parse_builds.main() に通す。戻り値: (builds dict | None, 終了メッセージ | None)"""
    d = Path(tempfile.mkdtemp(prefix="new-builds-"))
    html = '<h2 id="oriole">"oriole" for Pixel 6</h2><table>' + "".join(
        f"<tr><td>{r}</td></tr>" for r in rows) + "</table>"
    (d / "ota.html").write_text(html, encoding="utf-8")
    (d / "images.html").write_text(html, encoding="utf-8")
    (d / "pixel-bulletin.html").write_text(BULLETIN, encoding="utf-8")
    (d / "ota-patch.json").write_text(json.dumps(ota_patch or {}), encoding="utf-8")
    parse_builds.RAW = d
    parse_builds.OUT = d / "builds.json"
    parse_builds.OTA_PATCH = d / "ota-patch.json"
    try:
        parse_builds.main()
    except SystemExit as e:
        if e.code not in (None, 0):
            return None, str(e.code)
    doc = json.loads((d / "builds.json").read_text(encoding="utf-8"))
    return {b["build_id"]: b for b in doc["builds"]}, None


def field(builds, bid, key):
    return builds[bid][key] if builds and bid in builds else "MISSING"


def main():
    # 1, 4, 5: 既知の列の後の月 / 実物の日付 / 推測の禁止
    rows = ["17.0.0 (CP3A.261005.002.A2, Dec 2026)", "17.0.0 (CP4A.270105.001, Jan 2027)"]
    b, err = run(rows)
    check("既知の列・表に無い月 (CP3A 2026-12) は monthly",
          field(b, "CP3A.261005.002.A2", "track") == "monthly",
          f"{field(b, 'CP3A.261005.002.A2', 'track')} / {err}")
    check("CP4A の後の月 (2027-01) も monthly",
          field(b, "CP4A.270105.001", "track") == "monthly",
          f"{field(b, 'CP4A.270105.001', 'track')} / {err}")
    check("後の月に配られた版は、実物の値が無ければ security_patch=null (推測しない)",
          field(b, "CP3A.261005.002.A2", "security_patch") is None,
          f"{field(b, 'CP3A.261005.002.A2', 'security_patch')}")
    check("同じ月に配られた版は、従来どおり Bulletin の値で補う",
          field(b, "CP4A.270105.001", "security_patch") == "2027-01-05",
          f"{field(b, 'CP4A.270105.001', 'security_patch')}")
    b, err = run(rows, {"CP3A.261005.002.A2": "2026-10-05", "CP4A.270105.001": "2027-01-01"})
    check("OTA 実物の値があれば最優先 (後の月の配信)",
          field(b, "CP3A.261005.002.A2", "security_patch") == "2026-10-05",
          f"{field(b, 'CP3A.261005.002.A2', 'security_patch')}")
    check("OTA 実物の値があれば最優先 (同じ月の配信でも)",
          field(b, "CP4A.270105.001", "security_patch") == "2027-01-01",
          f"{field(b, 'CP4A.270105.001', 'security_patch')}")
    check("Bulletin と違う値のときは Bulletin を出典に載せない",
          parse_builds.URL_BULLETIN not in field(b, "CP3A.261005.002.A2", "sources"))

    # 2: 未知のメインライン列
    b, err = run(["17.0.0 (DP1A.270305.001, Mar 2027)", "17.0.0 (DP1A.270405.001, Apr 2027)"])
    check("未知のメインライン列の初月は qpr", field(b, "DP1A.270305.001", "track") == "qpr",
          f"{field(b, 'DP1A.270305.001', 'track')} / {err}")
    check("未知のメインライン列の 2 か月目は monthly",
          field(b, "DP1A.270405.001", "track") == "monthly",
          f"{field(b, 'DP1A.270405.001', 'track')} / {err}")

    # 3: 判断できない列は止めて知らせる
    b, err = run(["17.0.0 (DD1A.270801.001, Aug 2027)"])
    check("新機種の列 (DD1A) は黙って捨てず、名前を出して止まる",
          b is None and "DD1A.270801.001" in err, str(err))
    b, err = run(["18.0.0 (DP2A.270605.001, Jun 2027)"])
    check("新しい Android 版 (18) は黙って捨てず、名前を出して止まる",
          b is None and "DP2A.270605.001" in err, str(err))

    # 6: 対象外の古い版
    b, err = run(["15.0.0 (AP4A.250105.002, Jan 2025)", "17.0.0 (CP4A.270105.001, Jan 2027)"])
    check("Android 15 以前は対象外のまま (停止もしない)",
          b is not None and "AP4A.250105.002" not in b, str(err))

    n_fail = 0
    for name, ok, detail in results:
        if not ok:
            n_fail += 1
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  -> {detail}" if not ok and detail else ""))
    print(f"---\n{len(results) - n_fail}/{len(results)} passed")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
