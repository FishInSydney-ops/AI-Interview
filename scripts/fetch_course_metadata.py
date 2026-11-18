"""Fetch public Bilibili page counts with bounded requests, no credentials."""

import json
import re
import time
import urllib.request
from datetime import UTC, datetime

from inventory_sources import ROOT, sheets


def main():
    target = ROOT / "docs/imports/course-metadata.json"
    cache = json.loads(target.read_text()) if target.exists() else {}
    rows = next(sheets(ROOT / "文档数据/B站-课程数据文件.xlsx"))[1]
    headers = {v: k for k, v in rows[0].items()}
    identifiers = list(
        dict.fromkeys(
            re.search(r"BV[0-9A-Za-z]+", r[headers["播放链接"]]).group()
            for r in rows[1:]
            if re.search(r"BV[0-9A-Za-z]+", r.get(headers["播放链接"], ""))
        )
    )
    blocked = 0
    for i, bvid in enumerate(identifiers):
        if bvid in cache:
            continue
        url = "https://api.bilibili.com/x/web-interface/view?bvid=" + bvid
        record = {"source_url": url, "checked_at": datetime.now(UTC).isoformat()}
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}),
                timeout=8,
            ) as response:
                data = json.load(response)
            if data.get("code") != 0:
                record.update(error="B站返回码:" + str(data.get("code")))
                blocked = blocked + 1 if data.get("code") in {-412, -352} else 0
            else:
                item = data["data"]
                pages = item.get("pages", [])
                numbers = [p["page"] for p in pages]
                if (
                    not pages
                    or numbers != list(range(1, len(pages) + 1))
                    or item.get("videos") != len(pages)
                ):
                    record["error"] = "分集清单与数量不一致"
                else:
                    record.update(
                        total_episodes=len(pages),
                        title=item["title"],
                        pages=[
                            {"number": p["page"], "title": p["part"]} for p in pages
                        ],
                    )
                blocked = 0
        except Exception as exc:
            record["error"] = type(exc).__name__
            blocked += 1
        cache[bvid] = record
        target.write_text(json.dumps(cache, ensure_ascii=False, indent=2))
        if (i + 1) % 25 == 0:
            print(f"已核查{i + 1}/{len(identifiers)}", flush=True)
        if blocked >= 3:
            print("连续网络/访问限制，停止查询；其余课程待补，不绕过限制。", flush=True)
            break
        time.sleep(0.3)
    print(
        "核验完成:",
        sum("total_episodes" in r for r in cache.values()),
        "条有效元数据",
        flush=True,
    )


if __name__ == "__main__":
    main()
