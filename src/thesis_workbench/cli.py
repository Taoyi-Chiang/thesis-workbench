"""Command line: thesis-workbench serve | init | build | status."""
from __future__ import annotations

import argparse
import json
import os
import sys


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="thesis-workbench", description="論文工作台：以 MCP 經營長期寫作專案")
    sub = ap.add_subparsers(dest="cmd")

    s = sub.add_parser("serve", help="啟動 MCP 伺服器（stdio），供 Claude 等 AI 用戶端連線")
    s.add_argument("--project", default=os.environ.get("WORKBENCH_DIR", ""), help="專案資料夾（含 workbench.yaml）")

    i = sub.add_parser("init", help="建立新的寫作專案")
    i.add_argument("path")
    i.add_argument("--title", default="論文工作台")
    i.add_argument("--owner", default="")
    i.add_argument("--start", default="")
    i.add_argument("--end", default="")
    i.add_argument("--sample", action="store_true", help="複製範例專案，而不是建立空專案")

    b = sub.add_parser("build", help="產生離線檢視頁 site/index.html")
    b.add_argument("--project", default=os.environ.get("WORKBENCH_DIR", "."))
    b.add_argument("--output", default="")
    b.add_argument("--no-disk", action="store_true", help="不檢查檔案是否存在（在別台電腦產生檢視頁時用）")

    st = sub.add_parser("status", help="在終端機印出專案總覽")
    st.add_argument("--project", default=os.environ.get("WORKBENCH_DIR", "."))

    a = ap.parse_args(argv)
    if a.cmd not in (None, "serve"):
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8")  # Windows consoles default to a legacy code page
            except (AttributeError, ValueError):
                pass
    if a.cmd in (None, "serve"):
        from . import server
        if a.cmd == "serve" and a.project:
            server._state["root"] = a.project
        server.mcp.run()
        return

    from .store import Store, WorkbenchError, init_project
    try:
        if a.cmd == "init":
            if a.sample:
                import shutil
                from pathlib import Path
                src = Path(__file__).parent / "sample"
                dst = Path(a.path).expanduser().resolve()
                if dst.exists() and any(dst.iterdir()):
                    raise WorkbenchError(f"{dst} 不是空資料夾")
                shutil.copytree(src, dst, dirs_exist_ok=True, ignore=shutil.ignore_patterns("site", "__pycache__"))
                if not (dst / ".gitignore").exists():
                    (dst / ".gitignore").write_text("site/\n*.tmp\n", encoding="utf-8")
                print(f"已建立範例專案：{dst}")
            else:
                root = init_project(a.path, a.title, a.owner, a.start, a.end)
                print(f"已建立專案：{root}")
        elif a.cmd == "build":
            from . import site
            print(site.build(Store(a.project), a.output or None, check_disk=not a.no_disk))
        elif a.cmd == "status":
            from .logic import View
            print(json.dumps(View(Store(a.project)).overview(), ensure_ascii=False, indent=2))
    except WorkbenchError as e:
        print(f"錯誤：{e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
