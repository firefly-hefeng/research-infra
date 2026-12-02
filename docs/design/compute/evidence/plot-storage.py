"""Render the two measured storage comparisons in the December 2026 read-only audit."""
import json
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent
GIB = 2**30


def main():
    evidence = json.loads((ROOT / "2026-12-02-storage.json").read_text(encoding="utf-8"))
    for font in ("Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC"):
        if font in font_manager.get_font_names():
            plt.rcParams["font.family"] = font
            break
    else:
        raise RuntimeError("请安装一款受支持的中文字体")
    plt.rcParams.update({"svg.fonttype": "none", "pdf.fonttype": 42, "font.size": 9})
    fig, axes = plt.subplots(1, 2, figsize=(8.2, 3.8))
    fig.subplots_adjust(left=.12, right=.965, top=.76, bottom=.22, wspace=.44)
    fig.suptitle("热盘余量与中间文件的两种容量口径", x=.02, y=.96, ha="left", weight="bold", fontsize=15)
    space = evidence["free_gib_rounded_at_1600"]
    ax = axes[0]
    y = [2, 1, 0]
    values = [space[k] for k in ("shared_hot", "101_local_data", "47_local_data")]
    ax.barh(y, values, color="#246986", height=.48)
    ax.set_yticks(y, ["共享热盘", "101 本地盘", "47 本地盘"])
    ax.set_xlim(0, 340)
    ax.set_title("A   可用空间", loc="left", fontsize=11, weight="bold")
    for row, value in zip(y, values):
        ax.text(value + 5, row, f"{value:g}", va="center")
    ax = axes[1]
    parts = [r for r in evidence["large_files"] if "raw_semantic.part" in r["name"]]
    sparse = [r for r in evidence["large_files"] if r["name"].endswith(".ranges")]
    for row, records in zip([1, 0], [parts, sparse]):
        for offset, key, color, label in [(0.14, "logical_bytes", "#9DAFBD", "逻辑长度"), (-0.14, "allocated_bytes", "#246986", "已分配块")]:
            amount = sum(r[key] for r in records) / GIB
            ax.barh(row + offset, amount, .24, color=color, label=label if row == 1 else None)
            ax.text(amount + 1.5, row + offset, f"{amount:.1f}", va="center", fontsize=8)
    ax.set_yticks([1, 0], ["4 个特征分片", "1 个 ranges 文件"])
    ax.set_xlim(0, 109)
    ax.set_title("B   抽查文件", loc="left", fontsize=11, weight="bold")
    ax.legend(loc="lower right", frameon=False, fontsize=8)
    ax.set_ylim(-.57, 1.45)
    for ax in axes:
        ax.set_axisbelow(True)
        ax.grid(axis="x", color="#DBE2E6", linewidth=.6)
        ax.set_xlabel("GiB")
        ax.tick_params(length=0)
        for sp in ax.spines.values():
            sp.set_visible(False)
    fig.text(.02, .071, "A 为 16:00 的挂载快照。B 为 47 节点首次观测，已分配块按每块 512 字节计算。单位为 GiB。", fontsize=8)
    fig.text(.02, .025, "同日 16:10 复核，四个特征分片已改为正式名称，实际占用合计 89.4 GiB，仍有进程映射。", fontsize=8)
    for ext in ("svg", "pdf", "png"):
        fig.savefig(ROOT / f"storage-audit.{ext}", dpi=275, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
