#!/usr/bin/env python3
"""read_ota_patch.py — OTA の実物から security patch level を読む (2026-12-31 追加)

実行: python3 scripts/read_ota_patch.py YYYY-MM-DD   (data/raw/YYYY-MM-DD/ota.html を使う)
出力: data/ota-security-patch.json  {"<build_id>": "YYYY-MM-DD", ...}

以前は「配信月の Pixel Bulletin」の日付を当てはめていたが、機種の発売時の版や
後の月に配られた版では実物と違った (判断ログ D-2026-12-31。87 件中 10 件)。
OTA zip の中の META-INF/com/android/metadata には post-security-patch-level が
書いてある。zip 全体 (約 2GB) は落とさず、HTTP Range で目次とこの 1 ファイルだけを読む。

- 一度読んだビルドは読み直さない (月 2 回の収集で読むのは新しいビルドだけ)。
- 全機種の zip を読み、値がそろったときだけ記録する。
- 読めなかったビルドは記録せず WARN を出す。収集は止めず、次回また試す
  (parse_builds.py 側は、後の月の配信なら null、同じ月の配信なら Bulletin で補う)。
依存: python3 標準ライブラリのみ。
"""
import io
import json
import re
import sys
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import parse_builds

CACHE = parse_builds.OTA_PATCH
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) taka-pixel-reference-collector/1.0"


class RangeFile(io.RawIOBase):
    """HTTP Range で必要な所だけ読む、読み取り専用のファイルもどき。"""

    def __init__(self, url):
        self.url, self.pos = url, 0
        with self._open(method="HEAD") as r:
            self.size = int(r.headers["Content-Length"])

    def _open(self, method="GET", **headers):
        req = urllib.request.Request(self.url, method=method, headers={"User-Agent": UA, **headers})
        return urllib.request.urlopen(req, timeout=60)

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off + (0, self.pos, self.size)[whence]
        return self.pos

    def read(self, n=-1):
        n = self.size - self.pos if n is None or n < 0 else min(n, self.size - self.pos)
        if n <= 0:
            return b""
        with self._open(Range=f"bytes={self.pos}-{self.pos + n - 1}") as r:
            if r.status != 206:  # Range が無視されたら約 2GB を読むことになるので止める
                raise OSError(f"Range not honored (HTTP {r.status})")
            data = r.read()
        self.pos += len(data)
        return data


def patch_level(meta, bid):
    """metadata の本文から値を取る。別のビルドの zip だったら例外。"""
    kv = dict(line.split("=", 1) for line in meta.splitlines() if "=" in line)
    if f"/{bid}/" not in kv.get("post-build", ""):
        raise ValueError(f"post-build mismatch: {kv.get('post-build')}")
    val = kv.get("post-security-patch-level", "")
    if not re.fullmatch(r"20\d\d-\d\d-\d\d", val):
        raise ValueError(f"bad patch level: {val!r}")
    return val


def read_one(job):
    bid, url = job
    for attempt in range(3):
        try:
            with zipfile.ZipFile(RangeFile(url)) as z:
                return bid, patch_level(z.read("META-INF/com/android/metadata").decode(), bid), None
        except Exception as e:  # noqa: BLE001 — 1 件読めなくても収集は続ける
            err = f"{url.rsplit('/', 1)[-1]}: {e!r}"
            time.sleep(3 * attempt)
    return bid, None, err


def main():
    html = (parse_builds.RAW / "ota.html").read_text(encoding="utf-8", errors="replace")
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.is_file() else {}
    wanted = {bid for _, ver, bid, _, _ in parse_builds.parse_device_tables(html)
              if parse_builds.major_of(ver) >= parse_builds.MIN_MAJOR} - set(cache)
    jobs = []
    for bid in sorted(wanted):
        pat = r'https://dl\.google\.com/dl/android/aosp/[a-z]+-ota-' + re.escape(bid.lower()) + r'-[0-9a-f]+\.zip'
        jobs += [(bid, u) for u in sorted(set(re.findall(pat, html)))]

    values, errors = {}, {}
    with ThreadPoolExecutor(4) as ex:
        for bid, val, err in ex.map(read_one, jobs):
            if err:
                errors[bid] = err
            else:
                values.setdefault(bid, set()).add(val)
    added = 0
    for bid in sorted(wanted):
        vals = values.get(bid, set())
        if bid in errors or len(vals) != 1:
            print(f"WARN: {bid} の security patch を記録しない ({errors.get(bid) or f'値={sorted(vals)}'})")
            continue
        cache[bid] = vals.pop()
        added += 1
    CACHE.write_text(json.dumps(cache, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"ota patch level: new={added} skipped={len(wanted) - added} total={len(cache)} zips_read={len(jobs)}")


if __name__ == "__main__":
    main()
