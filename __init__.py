"""鼎阳 SDS7404A H12 LAN 驱动包。

把核心句柄与数据类重新导出到包顶层,这样作为依赖被引用时(例如其他项目
以 git submodule 形式放在 ``vendor/sds7404`` 下),调用方可以直接::

    from sds7404 import SDS7404, MultiChannelFrame

仓库内的 CLI 脚本(check_connection.py / read_multi_channel.py 等)仍按原样
``from sds7404 import ...`` 使用,不受影响。
"""
from .sds7404 import (
    CHANNELS,
    MultiChannelFrame,
    SDS7404,
    WaveformPreamble,
)

__all__ = ["CHANNELS", "MultiChannelFrame", "SDS7404", "WaveformPreamble"]
