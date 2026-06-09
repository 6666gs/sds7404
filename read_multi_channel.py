"""读取 SDS7404A H12 四个通道同一帧波形并保存为 CSV / NPZ。

用法::

    python read_multi_channel.py 192.168.1.50                       # 默认四通道,不保存
    python read_multi_channel.py 192.168.1.50 --channels C1 C3
    python read_multi_channel.py 192.168.1.50 --single              # 先单次触发再读

    # --csv / --out 的路径既可以是文件名也可以是目录:
    python read_multi_channel.py 192.168.1.50 --csv wave.csv        # 当前目录,指定文件名
    python read_multi_channel.py 192.168.1.50 --csv ~/data/wave.csv # 完整路径(自动建目录)
    python read_multi_channel.py 192.168.1.50 --csv ~/data/         # 目录,自动生成时间戳文件名
    python read_multi_channel.py 192.168.1.50 --csv ~/data --out ~/data  # 同时存两种格式
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

import numpy as np

from sds7404 import CHANNELS, SDS7404, MultiChannelFrame


DEFAULT_BASENAME = "sds7404"


def resolve_output_path(user_path: Path, extension: str) -> Path:
    """把用户给的 --csv / --out 参数解析成一个具体的、父目录已存在的文件路径。

    规则:
      * 已存在的目录,或路径以 ``/`` 结尾,或没有扩展名 → 当作目录,自动生成
        ``sds7404_YYYYMMDD_HHMMSS.<ext>`` 文件名放进去。
      * 否则按完整文件路径处理;若扩展名缺失则补上 ``extension``。
      * 父目录如不存在自动创建。
    """
    path = user_path.expanduser()

    treat_as_dir = (
        path.exists() and path.is_dir()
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


def save_csv(frame: MultiChannelFrame, path: Path) -> None:
    cols = [frame.time_axis, *frame.voltages.values()]
    header = ",".join(["t_s", *frame.voltages.keys()])
    np.savetxt(path, np.column_stack(cols), delimiter=",", header=header, comments="")


def save_npz(frame: MultiChannelFrame, path: Path) -> None:
    np.savez_compressed(path, t=frame.time_axis, **frame.voltages)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("host", help="示波器 IP 地址或主机名")
    parser.add_argument(
        "--channels", nargs="+", default=list(CHANNELS), choices=CHANNELS,
        help="要读取的通道,默认 C1 C2 C3 C4",
    )
    parser.add_argument(
        "--single", action="store_true",
        help="读取前先发一次 SINGle 触发并等到 Stop",
    )
    parser.add_argument(
        "--csv", type=Path, default=None, metavar="PATH",
        help="保存为 .csv;PATH 可以是文件或目录(目录时按时间戳自动命名)",
    )
    parser.add_argument(
        "--out", type=Path, default=None, metavar="PATH",
        help="保存为 .npz;PATH 可以是文件或目录(目录时按时间戳自动命名)",
    )
    args = parser.parse_args()

    with SDS7404(args.host) as scope:
        print(f"已连接:{scope.idn()}")

        if args.single:
            print("发送 SINGle 触发,等待 Stop ...")
            scope.single()

        print(f"读取通道 {args.channels} ...")
        frame = scope.read_channels(args.channels)

    print(f"采样率: {frame.sample_rate / 1e9:.3f} GSa/s")
    print(f"每通道点数: {frame.num_points:,}")
    for ch, v in frame.voltages.items():
        print(f"  {ch}: Vpp={np.ptp(v):.4f} V, Vmean={v.mean():.4f} V")

    if args.csv is not None:
        path = resolve_output_path(args.csv, ".csv")
        save_csv(frame, path)
        print(f"已写入 {path}")

    if args.out is not None:
        path = resolve_output_path(args.out, ".npz")
        save_npz(frame, path)
        print(f"已写入 {path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
