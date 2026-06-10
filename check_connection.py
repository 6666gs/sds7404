"""全面检查 SDS7404A H12 远控连接与驱动功能。

分层逐项验证并计时:
  1. 网络层      —— ICMP ping、VXI-11 portmapper(111)、VNC(5900)、HTTP(80)
  2. VISA/SCPI  —— pyvisa 后端、open_resource、*IDN?
  3. 示波器状态  —— 触发状态、采样率、存储深度、时基、通道开关 / vdiv
  4. 驱动功能   —— stop / preamble / 单通道读 / 多通道读 / 截图

用法::

    python check_connection.py 192.168.100.202
    python check_connection.py 192.168.100.202 --vnc-port 5900
    python check_connection.py 192.168.100.202 --no-waveform     # 跳过最耗时的全帧拉取
    python check_connection.py 192.168.100.202 --no-screenshot
"""

from __future__ import annotations

import argparse
import socket
import subprocess
import sys
import time
from typing import Callable

import pyvisa

from sds7404 import CHANNELS, SDS7404


PASS = "[PASS]"
FAIL = "[FAIL]"
WARN = "[WARN]"
INFO = "[ ·· ]"


class Report:
    def __init__(self) -> None:
        self.passed = 0
        self.failed = 0
        self.warned = 0

    def _line(self, mark: str, label: str, detail: str = "", elapsed_ms: float | None = None) -> None:
        tail = f"  ({elapsed_ms:.0f} ms)" if elapsed_ms is not None else ""
        detail = f"  {detail}" if detail else ""
        print(f"  {mark}  {label}{detail}{tail}")

    def pass_(self, label: str, detail: str = "", elapsed_ms: float | None = None) -> None:
        self.passed += 1
        self._line(PASS, label, detail, elapsed_ms)

    def fail(self, label: str, detail: str = "", elapsed_ms: float | None = None) -> None:
        self.failed += 1
        self._line(FAIL, label, detail, elapsed_ms)

    def warn(self, label: str, detail: str = "", elapsed_ms: float | None = None) -> None:
        self.warned += 1
        self._line(WARN, label, detail, elapsed_ms)

    def info(self, label: str, detail: str = "") -> None:
        self._line(INFO, label, detail)


def timed(fn: Callable, *args, **kwargs):
    t0 = time.perf_counter()
    result = fn(*args, **kwargs)
    return result, (time.perf_counter() - t0) * 1000.0


def ping_once(host: str, timeout_s: float = 2.0) -> tuple[bool, str]:
    if sys.platform == "darwin" or sys.platform.startswith("linux"):
        cmd = ["ping", "-c", "1", "-W", str(int(timeout_s * 1000)), host]
    else:
        cmd = ["ping", "-n", "1", "-w", str(int(timeout_s * 1000)), host]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s + 1)
    except subprocess.TimeoutExpired:
        return False, "超时"
    if out.returncode != 0:
        return False, f"rc={out.returncode}"
    for line in out.stdout.splitlines():
        if "time=" in line:
            for part in line.split():
                if part.startswith("time="):
                    return True, part.split("=", 1)[1]
    return True, "OK"


def tcp_probe(host: str, port: int, timeout_s: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True
    except (socket.timeout, OSError):
        return False


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def check_network(host: str, vnc_port: int, r: Report) -> None:
    section("网络层")
    ok, msg = ping_once(host)
    if ok:
        r.pass_("ICMP ping", msg)
    else:
        r.warn("ICMP ping", f"{msg}  (某些网络/防火墙屏蔽 ICMP,可忽略)")

    ports = [
        ("VXI-11 portmapper", 111, "critical"),
        ("VNC", vnc_port, "info"),
        ("HTTP / Web UI", 80, "info"),
    ]
    for label, port, level in ports:
        if tcp_probe(host, port):
            r.pass_(f"TCP {host}:{port}", label)
        elif level == "critical":
            r.fail(f"TCP {host}:{port}", f"{label} 未开放 —— 驱动连不上!")
        else:
            r.warn(f"TCP {host}:{port}", f"{label} 未开放")


def check_visa(host: str, backend: str, r: Report) -> SDS7404 | None:
    section("VISA / SCPI 层")
    try:
        import pyvisa_py
        r.info("pyvisa-py 版本", pyvisa_py.__version__)
    except ImportError:
        if backend == "@py":
            r.fail("pyvisa-py 未安装", "pip install pyvisa-py")
            return None

    try:
        rm = pyvisa.ResourceManager(backend)
        try:
            backend_path = rm.visalib.library_path.path
        except AttributeError:
            backend_path = type(rm.visalib).__module__
        r.info("当前后端", f"{backend}  →  {backend_path}")
    except Exception as e:
        r.fail("pyvisa ResourceManager", f"{type(e).__name__}: {e}")
        return None

    try:
        scope, elapsed = timed(SDS7404, host, visa_backend=backend)
        r.pass_("open_resource", f"TCPIP0::{host}::inst0::INSTR", elapsed)
    except Exception as e:
        r.fail("open_resource", f"{type(e).__name__}: {e}")
        return None

    try:
        idn, elapsed = timed(scope.idn)
        r.pass_("*IDN?", idn, elapsed)
    except Exception as e:
        r.fail("*IDN?", f"{type(e).__name__}: {e}")
        scope.close()
        return None

    return scope


def query(scope: SDS7404, cmd: str) -> str:
    return scope._scope.query(cmd).strip()  # noqa: SLF001


def check_scope_state(scope: SDS7404, r: Report) -> tuple[str, list[str]]:
    """查当前示波器状态(不动 acquisition)。返回 (原触发态, 开启通道列表)。"""
    section("示波器当前状态")
    trig = "?"
    try:
        trig = query(scope, ":TRIGger:STATus?")
        r.info(":TRIGger:STATus?", trig)
    except Exception as e:
        r.warn(":TRIGger:STATus?", f"{type(e).__name__}: {e}")

    try:
        sr = float(query(scope, ":ACQuire:SRATe?"))
        r.info("采样率", f"{sr / 1e9:.4f} GSa/s")
    except Exception as e:
        r.warn(":ACQuire:SRATe?", f"{type(e).__name__}: {e}")

    try:
        mdepth = query(scope, ":ACQuire:MDEPth?")
        r.info("存储深度", mdepth)
    except Exception as e:
        r.warn(":ACQuire:MDEPth?", f"{type(e).__name__}: {e}")

    try:
        tbase = float(query(scope, ":TIMebase:SCALe?"))
        r.info("时基", f"{tbase:.3e} s/div")
    except Exception as e:
        r.warn(":TIMebase:SCALe?", f"{type(e).__name__}: {e}")

    on_channels: list[str] = []
    switch_states: list[str] = []
    for ch in CHANNELS:
        idx = ch[-1]
        try:
            sw = query(scope, f":CHANnel{idx}:SWITch?").upper()
        except Exception:
            sw = "?"
        switch_states.append(f"{ch}={sw}")
        if sw == "ON":
            on_channels.append(ch)
    r.info("通道开关", "  ".join(switch_states))

    for ch in on_channels:
        idx = ch[-1]
        try:
            vdiv = float(query(scope, f":CHANnel{idx}:SCALe?"))
            voff = float(query(scope, f":CHANnel{idx}:OFFSet?"))
            cpl = query(scope, f":CHANnel{idx}:COUPling?")
            r.info(f"  {ch}", f"vdiv={vdiv:.3f} V/div  voffset={voff:+.3f} V  coupling={cpl}")
        except Exception as e:
            r.warn(f"  {ch} 参数查询", f"{type(e).__name__}: {e}")

    return trig, on_channels


def check_driver(
    scope: SDS7404,
    on_channels: list[str],
    do_waveform: bool,
    do_screenshot: bool,
    r: Report,
) -> None:
    section("驱动功能")

    try:
        _, elapsed = timed(scope.stop)
        r.pass_("scope.stop()", "采集已冻结", elapsed)
    except Exception as e:
        r.fail("scope.stop()", f"{type(e).__name__}: {e}")
        return

    if not on_channels:
        r.warn("跳过波形读取", "当前没有任何通道处于 ON 状态")
    else:
        probe_ch = on_channels[0]
        try:
            pre, elapsed = timed(scope._read_preamble, probe_ch)  # noqa: SLF001
            r.pass_(f"读 preamble {probe_ch}", f"N={pre.total_points:,}  Δt={pre.interval:.3e} s", elapsed)
        except Exception as e:
            r.fail(f"读 preamble {probe_ch}", f"{type(e).__name__}: {e}")
            return

        if do_waveform:
            try:
                codes, elapsed = timed(scope._read_codes, probe_ch, pre.total_points)  # noqa: SLF001
                r.pass_(f"读单通道完整波形 {probe_ch}", f"{codes.size:,} 点", elapsed)
            except Exception as e:
                r.fail(f"读单通道完整波形 {probe_ch}", f"{type(e).__name__}: {e}")

            try:
                frame, elapsed = timed(scope.read_channels, on_channels)
                r.pass_(
                    f"scope.read_channels({on_channels})",
                    f"{len(frame.voltages)} 通道 × {frame.num_points:,} 点",
                    elapsed,
                )
            except Exception as e:
                r.fail(f"scope.read_channels({on_channels})", f"{type(e).__name__}: {e}")
        else:
            r.info("跳过整帧拉取", "--no-waveform")

    if do_screenshot:
        try:
            img, elapsed = timed(scope.screenshot, "PNG")
            magic_ok = img[:8] == b"\x89PNG\r\n\x1a\n"
            r.pass_(
                "scope.screenshot('PNG')",
                f"{len(img):,} 字节,PNG 魔数 {'OK' if magic_ok else '错误!'}",
                elapsed,
            )
        except Exception as e:
            r.fail("scope.screenshot('PNG')", f"{type(e).__name__}: {e}")
    else:
        r.info("跳过截图", "--no-screenshot")


def restore_trigger(scope: SDS7404, original_trig: str, r: Report) -> None:
    if original_trig in ("Run", "Auto", "Ready"):
        try:
            scope.run()
            r.info("恢复触发", f"原状态 {original_trig} → :TRIGger:RUN 已发送")
        except Exception as e:
            r.warn("恢复触发", f"{type(e).__name__}: {e}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("host", help="示波器 IP 地址或主机名")
    parser.add_argument("--vnc-port", type=int, default=5900, help="VNC 端口(默认 5900)")
    parser.add_argument(
        "--backend", default="@py",
        help='VISA 后端,默认 @py(pyvisa-py 纯 Python)。NI-VISA 用 @ivi',
    )
    parser.add_argument("--no-waveform", action="store_true", help="跳过整帧波形拉取(节省几秒)")
    parser.add_argument("--no-screenshot", action="store_true", help="跳过屏幕截图")
    args = parser.parse_args()

    r = Report()
    print(f"目标: {args.host}    VISA 后端: {args.backend}\n")

    check_network(args.host, args.vnc_port, r)

    scope = check_visa(args.host, args.backend, r)
    if scope is None:
        print_summary(r)
        return 1

    try:
        original_trig, on_channels = check_scope_state(scope, r)
        check_driver(scope, on_channels, not args.no_waveform, not args.no_screenshot, r)
        restore_trigger(scope, original_trig, r)
    finally:
        scope.close()

    return print_summary(r)


def print_summary(r: Report) -> int:
    section("摘要")
    total = r.passed + r.failed
    print(f"  通过 {r.passed}/{total}    警告 {r.warned}    失败 {r.failed}")
    if r.failed == 0:
        print("  示波器远控完全可用 ✓")
        return 0
    print("  存在失败项,请查看上方明细。")
    return 2


if __name__ == "__main__":
    sys.exit(main())
