"""诊断 read_channels 是否真的"同帧"读取多通道。

针对用户报告:示波器屏幕上 C2 与 C4 同相,但保存出来的波形差约 20°。

本脚本完成以下检查:
  1. STOP 状态是否在整个读取过程中持续(轮询 :TRIGger:STATus?)
  2. 连续读两轮 C2+C4,字节级比对 —— 一致则证明采集真的冻结
  3. 列出每通道完整 preamble 关键字段,看是否有 interval / delay 差异
  4. 读取每通道 :CHANnel<n>:SKEW? 设置
  5. 用互相关测两通道实际样本偏移,换算成时间和相位
"""

from __future__ import annotations

import argparse
import sys
import time

import numpy as np

from sds7404 import (
    DEFAULT_CHUNK_POINTS,
    SDS7404,
    _codes_to_volts,
    _parse_preamble,
    _strip_block_header,
)


def read_one_channel_raw(scope, channel: str) -> tuple[object, np.ndarray]:
    """读单通道,返回 (preamble, ADC 码数组)。绕过 read_channels 自己掌控时序。"""
    s = scope._scope  # noqa: SLF001
    s.write(f":WAVeform:SOURce {channel}")
    s.write(":WAVeform:STARt 0")
    s.write(":WAVeform:PREamble?")
    pre = _parse_preamble(s.read_raw())

    s.write(f":WAVeform:MAXPoint {DEFAULT_CHUNK_POINTS}")
    chunks: list[np.ndarray] = []
    start = 0
    while start < pre.total_points:
        s.write(f":WAVeform:STARt {start}")
        s.write(":WAVeform:DATA?")
        payload = _strip_block_header(s.read_raw())
        chunk = np.frombuffer(payload, dtype="<i2")
        if chunk.size == 0:
            raise RuntimeError(f"{channel} start={start} 返回 0 点")
        chunks.append(chunk)
        start += chunk.size
    return pre, np.concatenate(chunks)[: pre.total_points]


def trig_status(scope) -> str:
    return scope._scope.query(":TRIGger:STATus?").strip()  # noqa: SLF001


def fmt_preamble(pre) -> str:
    return (
        f"  total_points = {pre.total_points:,}\n"
        f"  interval     = {pre.interval:.6e} s   (= {1 / pre.interval / 1e9:.4f} GSa/s)\n"
        f"  delay        = {pre.delay:.6e} s\n"
        f"  vdiv         = {pre.vdiv:.6e} V\n"
        f"  voffset      = {pre.voffset:.6e} V\n"
        f"  code_per_div = {pre.code_per_div:.4f}\n"
        f"  probe        = {pre.probe}"
    )


def estimate_sample_lag(v_ref: np.ndarray, v_other: np.ndarray, max_lag: int) -> int:
    """互相关估计 v_other 相对 v_ref 的样本偏移(正:v_other 滞后)。

    为了控制开销,只在中段取 65 536 点做相关。
    """
    n = min(v_ref.size, v_other.size)
    seg = 1 << 16
    if n < seg:
        seg = n
    mid = n // 2
    a = v_ref[mid - seg // 2 : mid + seg // 2].astype(np.float64)
    b = v_other[mid - seg // 2 : mid + seg // 2].astype(np.float64)
    a -= a.mean()
    b -= b.mean()

    lags = np.arange(-max_lag, max_lag + 1)
    corr = np.empty(lags.size, dtype=np.float64)
    for i, lag in enumerate(lags):
        if lag >= 0:
            corr[i] = np.dot(a[: seg - lag], b[lag:seg])
        else:
            corr[i] = np.dot(a[-lag:seg], b[: seg + lag])
    return int(lags[int(np.argmax(corr))])


def estimate_dominant_freq(v: np.ndarray, sample_rate: float) -> float:
    """FFT 估主频(Hz)。"""
    seg = 1 << 16
    if v.size < seg:
        seg = 1 << int(np.floor(np.log2(v.size)))
    mid = v.size // 2
    x = v[mid - seg // 2 : mid + seg // 2].astype(np.float64)
    x -= x.mean()
    spec = np.abs(np.fft.rfft(x))
    spec[0] = 0  # 去 DC
    k = int(np.argmax(spec))
    return k * sample_rate / seg


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("--channels", nargs=2, default=["C2", "C4"], metavar=("CH_A", "CH_B"))
    args = parser.parse_args()
    ch_a, ch_b = args.channels

    with SDS7404(args.host) as scope:
        print(f"已连接: {scope.idn()}\n")

        print(f"[1] 读取前 TRIG:STAT = {trig_status(scope)}")
        scope.stop()
        time.sleep(0.05)
        print(f"[2] STOP 后    TRIG:STAT = {trig_status(scope)}")

        # 每通道 skew
        for ch in (ch_a, ch_b):
            idx = ch[-1]
            try:
                skew = scope._scope.query(f":CHANnel{idx}:SKEW?").strip()  # noqa: SLF001
            except Exception as e:
                skew = f"<查询失败: {e}>"
            print(f"    :CHANnel{idx}:SKEW? = {skew}")

        print("\n=== 第 1 轮读取 ===")
        pre_a1, codes_a1 = read_one_channel_raw(scope, ch_a)
        print(f"[3] 读完 {ch_a} 后 TRIG:STAT = {trig_status(scope)}")
        pre_b1, codes_b1 = read_one_channel_raw(scope, ch_b)
        print(f"[4] 读完 {ch_b} 后 TRIG:STAT = {trig_status(scope)}")

        print("\n=== 第 2 轮读取(STOP 状态应仍冻结) ===")
        pre_a2, codes_a2 = read_one_channel_raw(scope, ch_a)
        pre_b2, codes_b2 = read_one_channel_raw(scope, ch_b)
        print(f"[5] 第二轮后    TRIG:STAT = {trig_status(scope)}")

    # --- 字节级一致性 ----------------------------------------------------
    print("\n=== 一致性检查(两轮读取应字节相同,证明采集真冻结) ===")
    same_a = np.array_equal(codes_a1, codes_a2)
    same_b = np.array_equal(codes_b1, codes_b2)
    diff_a = int(np.sum(codes_a1 != codes_a2))
    diff_b = int(np.sum(codes_b1 != codes_b2))
    print(f"  {ch_a}: 两轮相同 = {same_a}    不同样本数 = {diff_a:,}")
    print(f"  {ch_b}: 两轮相同 = {same_b}    不同样本数 = {diff_b:,}")

    # --- preamble 字段比对 -----------------------------------------------
    print(f"\n=== preamble({ch_a}) ===")
    print(fmt_preamble(pre_a1))
    print(f"\n=== preamble({ch_b}) ===")
    print(fmt_preamble(pre_b1))

    print("\n=== 差异 ===")
    di = pre_a1.interval - pre_b1.interval
    dd = pre_a1.delay - pre_b1.delay
    print(f"  Δinterval = {di:+.3e} s")
    print(f"  Δdelay    = {dd:+.3e} s")
    print(f"  Δpoints   = {pre_a1.total_points - pre_b1.total_points}")

    # --- 相位/样本错位测量 ----------------------------------------------
    v_a = _codes_to_volts(codes_a1, pre_a1)
    v_b = _codes_to_volts(codes_b1, pre_b1)
    fs = 1.0 / pre_a1.interval
    f0 = estimate_dominant_freq(v_a, fs)
    if f0 > 0:
        period_samples = fs / f0
        max_lag = int(min(period_samples, 10_000))
        lag = estimate_sample_lag(v_a, v_b, max_lag)
        dt_lag = lag * pre_a1.interval
        phase_deg = 360.0 * f0 * dt_lag
        print("\n=== 互相关错位测量 ===")
        print(f"  主频 ≈ {f0:.4f} Hz  (一周期 ≈ {period_samples:.1f} 样本)")
        print(f"  {ch_b} 相对 {ch_a} 偏移: {lag:+d} 样本 = {dt_lag * 1e9:+.3f} ns = {phase_deg:+.3f}°")
    else:
        print("\n(主频估计失败,跳过相位测量)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
