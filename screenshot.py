"""抓取 SDS7404A H12 当前屏幕并保存为图片文件(默认 PNG)。

用法::

    python screenshot.py 192.168.1.50                          # 当前目录,时间戳命名
    python screenshot.py 192.168.1.50 --out screen.png          # 指定文件名
    python screenshot.py 192.168.1.50 --out ~/captures/         # 目录,自动生成时间戳文件名
    python screenshot.py 192.168.1.50 --out ~/captures/run1.png # 完整路径(自动建目录)
    python screenshot.py 192.168.1.50 --format BMP              # 改成 BMP/JPG/TIFF
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

from sds7404 import SDS7404


DEFAULT_BASENAME = "sds7404_screen"
FORMAT_EXT = {"PNG": ".png", "BMP": ".bmp", "JPG": ".jpg", "JPEG": ".jpg", "TIFF": ".tiff"}


def resolve_output_path(user_path: Path, extension: str) -> Path:
    """把 --out 参数解析成一个具体的、父目录已存在的文件路径。

    规则与 read_multi_channel.py 一致:
      * 已存在的目录,或路径以 ``/`` 结尾,或没有扩展名 → 当作目录,自动生成
        ``sds7404_screen_YYYYMMDD_HHMMSS.<ext>`` 文件名放进去。
      * 否则按完整文件路径处理;若扩展名与目标不符则替换为 ``extension``。
      * 父目录如不存在自动创建。
    """
    path = user_path.expanduser()
    treat_as_dir = (
        (path.exists() and path.is_dir())
        or str(user_path).endswith(("/", "\\"))
        or path.suffix == ""
    )
    if treat_as_dir:
        timestamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = path / f"{DEFAULT_BASENAME}_{timestamp}{extension}"
    elif path.suffix.lower() != extension.lower():
        path = path.with_suffix(extension)

    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("host", help="示波器 IP 地址或主机名")
    parser.add_argument(
        "--out", type=Path, default=Path("."), metavar="PATH",
        help="保存路径,可为文件或目录(目录时按时间戳自动命名,默认当前目录)",
    )
    parser.add_argument(
        "--format", default="PNG", choices=("PNG", "BMP", "JPG", "TIFF"),
        help="图像格式,默认 PNG",
    )
    args = parser.parse_args()

    extension = FORMAT_EXT[args.format]
    out_path = resolve_output_path(args.out, extension)

    with SDS7404(args.host) as scope:
        print(f"已连接: {scope.idn()}")
        print(f"抓取屏幕 ({args.format}) ...")
        image_bytes = scope.screenshot(args.format)

    out_path.write_bytes(image_bytes)
    print(f"已保存 {len(image_bytes):,} 字节 → {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
