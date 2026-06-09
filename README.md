# SDS7404A H12 远程控制工具

针对**鼎阳 SDS7404A H12**(4 GHz 带宽,20 GSa/s,12-bit ADC,4 通道)示波器的轻量级 Python 远程控制工具。仅通过 LAN(VXI-11 / TCPIP)与示波器通信,纯 Python,**无需安装 NI-VISA**。

提供:

- `SDS7404` 驱动类:连接、采集控制、多通道同帧波形读取、屏幕截图
- `read_multi_channel.py` CLI:把多个通道同一帧波形存到 `.csv` / `.npz`
- `screenshot.py` CLI:抓示波器屏幕为 PNG / BMP / JPG / TIFF
- `diagnose_phase.py` 诊断:验证多通道是否真同帧,定位相位差是采样问题还是软件问题

---

## 实测环境

| 项目 | 版本 / 型号 |
|---|---|
| 示波器 | Siglent SDS7404A H12 (`SDS7AA2X900065`) |
| 示波器固件 | `04.16.05.1.1.9.1R9` |
| Python | 3.10+ |
| OS | macOS(脚本无平台依赖,Linux/Windows 同样可用) |

---

## 安装

```bash
# 创建虚拟环境(推荐)
python -m venv myenv
source myenv/bin/activate

# 安装依赖
pip install -r requirements.txt
```

`requirements.txt` 内容:

- `pyvisa>=1.13` —— SCPI 通信前端
- `pyvisa-py>=0.7` —— **纯 Python VISA 后端**,不需要装 NI-VISA
- `numpy>=1.24`
- `psutil>=5.9` —— pyvisa-py 走 TCPIP 时推荐
- `zeroconf>=0.131` —— mDNS 自动发现(可选)

---

## 网络连接

示波器侧:`Utility → I/O → LAN`,设置静态 IP 或 DHCP,记下 IP 地址。

确认连通:

```bash
ping 192.168.100.203
# 不通?查 IP / 子网 / 网线 / 防火墙
```

---

## 文件结构

```text
.
├── sds7404.py              # 驱动核心(SDS7404 类 + 解析工具)
├── read_multi_channel.py   # CLI:读多通道波形 → CSV / NPZ
├── screenshot.py           # CLI:抓屏幕 → PNG / BMP / JPG / TIFF
├── diagnose_phase.py       # 诊断:相位差/同帧验证
├── process_sin_noise.py    # 示例:配合 pycosh 处理双 BPD 数据(用户专属,可忽略)
├── verify_pycosh.py        # 示例:pycosh 数值校验(用户专属,可忽略)
├── requirements.txt
├── README.md
└── .gitignore
```

> `process_sin_noise.py` 与 `verify_pycosh.py` 是与本驱动**配套使用**的下游分析脚本(双平衡光电探测互相关激光相位噪声分析),依赖外部 `pycosh` 库。和示波器远控本身无关,普通用户可以忽略。

---

## 快速开始

### 1. 多通道同帧波形读取

**CLI 用法:**

```bash
# 默认读 C1 C2 C3 C4
python read_multi_channel.py 192.168.100.203

# 只读 C2 和 C4
python read_multi_channel.py 192.168.100.203 --channels C2 C4

# 单次触发后再读
python read_multi_channel.py 192.168.100.203 --single

# 存 CSV(指定文件名)
python read_multi_channel.py 192.168.100.203 --csv wave.csv

# 存 CSV(指定目录,文件名按时间戳自动生成)
python read_multi_channel.py 192.168.100.203 --csv ~/data/

# 同时存 CSV 和 NPZ
python read_multi_channel.py 192.168.100.203 --csv ~/data --out ~/data
```

`--csv` / `--out` 都支持三种 PATH 形式:

| 输入 | 结果 |
|---|---|
| `wave.csv` | 当前目录 `wave.csv` |
| `~/data/wave.csv` | 自动建 `~/data/`,文件名 `wave.csv` |
| `~/data/` 或 `~/data`(无扩展名) | `~/data/sds7404_YYYYMMDD_HHMMSS.<ext>` |

**编程接口:**

```python
from sds7404 import SDS7404

with SDS7404("192.168.100.203") as scope:
    print(scope.idn())
    frame = scope.read_channels(["C2", "C4"])

t = frame.time_axis              # numpy 数组,单位秒,t=0 在触发时刻
v_c2 = frame.voltages["C2"]      # numpy 数组,单位伏
v_c4 = frame.voltages["C4"]
print(f"采样率 {frame.sample_rate / 1e9:.2f} GSa/s,每路 {frame.num_points:,} 点")
```

`MultiChannelFrame.preambles` 还保留了每个通道的原始 preamble 字段(`vdiv`、`voffset`、`code_per_div`、`interval`、`delay`、`probe`),需要时可直接访问。

---

### 2. 屏幕截图

```bash
# 默认 PNG,保存到当前目录,时间戳命名
python screenshot.py 192.168.100.203

# 指定文件名
python screenshot.py 192.168.100.203 --out screen.png

# 指定目录,时间戳命名
python screenshot.py 192.168.100.203 --out ~/captures/

# 换格式(PNG / BMP / JPG / TIFF)
python screenshot.py 192.168.100.203 --format BMP
```

实测 PNG ≈ 580 KB(原生 1920×1080),BMP ≈ 6 MB,几秒内拉完。

**编程接口:**

```python
from sds7404 import SDS7404

with SDS7404("192.168.100.203") as scope:
    img = scope.screenshot("PNG")        # bytes
    open("screen.png", "wb").write(img)
```

---

### 3. 相位差 / 同帧验证

如果你怀疑"两通道在示波器上看是同相,保存后画出来却错位",用这个工具直接判断锅在哪:

```bash
python diagnose_phase.py 192.168.100.203 --channels C2 C4
```

会顺次给出:

1. **STOP 状态持续性** —— 整个读取过程 `:TRIG:STAT?` 是否一直 `Stop`
2. **两轮读取字节比对** —— 同样命令读两次结果是否字节一致(证明采集真冻结)
3. **每通道完整 preamble 字段** —— `interval` / `delay` / `total_points` 等是否一致
4. **每通道 `:CHANnel<n>:SKEW?`** —— 是否被手动加了 deskew
5. **互相关定位实际样本偏移** —— 换算成时间和相位

**实测案例**:用户报告 C2/C4 同相输入但画出来差 ≈ 20°。诊断发现:

- 两轮读取字节完全相同 → 采集确实冻结,数据真同帧
- 两通道 preamble 完全一致 → 时间轴算法没问题
- 信号 80 MHz,采样率 1 GSa/s → **一周期只有 12.5 个样本**
- 1 个采样间隔 = 360°/12.5 = **28.8°**

结论:看到的"20°"实际就是 ±1 个采样点的离散化误差,**不是 bug**,是采样率/信号频率比太低带来的物理极限。
解法:把时基放慢让 fs/f0 ≥ 100,或用 FFT 法在频域提相位(可达 ±0.1°)。

---

## 编程接口(`SDS7404` 类)

```python
class SDS7404:
    def __init__(self, host: str, timeout_ms: int = 20_000, ...) -> None
    def idn(self) -> str                                # *IDN?
    def stop(self) -> None                              # :TRIGger:STOP
    def run(self) -> None                               # :TRIGger:RUN
    def single(self) -> None                            # 单次触发并阻塞到 Stop 态
    def read_channels(self, channels) -> MultiChannelFrame
    def screenshot(self, fmt: str = "PNG") -> bytes
    def close(self) -> None
```

支持上下文管理器,推荐用 `with` 语法,避免连接泄漏。

`MultiChannelFrame` 是 `@dataclass(frozen=True)`:

```python
@dataclass(frozen=True)
class MultiChannelFrame:
    time_axis: np.ndarray              # (N,)  单位 s
    voltages: dict[str, np.ndarray]    # 通道名 → (N,) 电压,单位 V
    preambles: dict[str, WaveformPreamble]
    sample_rate: float                 # Hz
```

---

## 已知踩坑 / 实测结论

### `:PRINt? PNG` 直接返回原始字节

SDS7000A 编程手册(EN11G)规定截图返回 IEEE 488.2 `#N` 二进制块,但 **SDS7404A H12 固件 04.16.05 实测对 `:PRINt? PNG` 直接返回原始 PNG 字节**(以 `\x89PNG` 开头),没有套块头。驱动里两种格式都识别,自动按文件魔数处理。

### STOP 后必须等一小段时间

`:TRIGger:STOP` 不是同步操作。驱动里在 `stop()` 后强制 50 ms 沉淀(`SETTLE_AFTER_STOP_S`),否则偶发拉到一帧"还在写入"的数据。

### VXI-11 偶发拒新连

上一会话异常退出后,Siglent 的 VXI-11 服务器有时会拒新连(`VI_ERROR_RSRC_NFOUND`)。驱动里加了 3 次重试 × 2 秒间隔,通常 5 秒内自动恢复。

### 长存储深度需要分块拉

单次 `:WAV:DATA?` 受 `:WAV:MAXPoint` 限制。驱动里设 `DEFAULT_CHUNK_POINTS = 10_000_000`,内部循环 `:STARt` 偏移拉满,5,000,000 点四通道全拉 ≈ 几秒(取决于网速)。

### 多通道同帧的正确顺序

```python
self.stop()                          # 必须先停采集
for ch in active:
    self._read_preamble(ch)          # 同一帧,顺序读各通道
    self._read_codes(ch, n)
```

只要采集在 STOP 状态,逐路读出的就是同一帧。**不需要、也无法**真正"同时"通过同一 SCPI 连接读多个通道。

---

## 参考资料

- Siglent SDS Series Programming Guide **EN11G**(SDS800X HD / SDS6000A / SDS7000A 通用)
- 字节偏移与开源项目 [JoshGenao/SiglentSDS2000xPlusPy](https://github.com/JoshGenao/SiglentSDS2000xPlusPy) 实测一致(同一代 HD 协议)

---

## 许可

暂未指定。如需开源,推荐 MIT。
