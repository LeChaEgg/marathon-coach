import sys

if sys.version_info < (3, 11):
    raise SystemExit(f"需要 Python 3.11 或更新版本（当前 {sys.version.split()[0]}）：用到了标准库 tomllib。")

# 输出统一 UTF-8：Windows（cp932/cp936/cp1252 …）在重定向、管道或旧控制台下打印中文/emoji 会 UnicodeEncodeError
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
