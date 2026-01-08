from __future__ import annotations

from dataclasses import dataclass
from typing import List, Dict, Any, Tuple
from collections import Counter, defaultdict
import time
import math
import random

try:
    import pulp
except ImportError:
    pulp = None


def _is_intish(x: float) -> bool:
    return abs(x - round(x)) < 1e-6


def fmt_num(x: float) -> str:
    if _is_intish(x):
        return str(int(round(x)))
    return f"{x:.2f}".rstrip("0").rstrip(".")


@dataclass
class Part:
    length: float
    label: str
    part_id: str


@dataclass
class StockUnit:
    name: str
    length: float
    effective_length: float
    stock_id: str


@dataclass
class Bin:
    name: str
    stock_length: float
    effective_length: float
    stock_id: str
    parts: List[Part]

    def used_len(self, blade_width: float) -> float:
        if not self.parts:
            return 0.0
        return sum(p.length for p in self.parts) + blade_width * max(len(self.parts) - 1, 0)

    def remaining_eff(self, blade_width: float) -> float:
        return self.effective_length - self.used_len(blade_width)

    def cuts_count(self, end_trim: float) -> int:
        if not self.parts:
            return 0
        internal_cuts = max(len(self.parts) - 1, 0)
        end_cuts = 2 if end_trim > 0 else 0
        return internal_cuts + end_cuts

    def blade_waste(self, end_trim: float, blade_width: float) -> float:
        return blade_width * self.cuts_count(end_trim)

    def waste(self, end_trim: float, blade_width: float) -> float:
        return self.remaining_eff(blade_width) + (2 * end_trim if end_trim > 0 else 0)


def solve_cutting(
    stocks: List[Dict[str, Any]],
    parts: List[Dict[str, Any]],
    blade_width: float,
    end_trim: float,
    time_limit_s: float = 3.0,
) -> Dict[str, Any]:
    
    flat_parts: List[Part] = []
    for p in parts:
        ln = float(p["length"])
        qty = int(p["quantity"])
        label = str(p.get("label", "") or "")
        pid = str(p.get("id", "part"))
        for i in range(qty):
            flat_parts.append(Part(length=ln, label=label, part_id=f"{pid}_{i}"))

    if not flat_parts:
        return _result_from_bins([], flat_parts, [], blade_width, end_trim, min_part_len=0.0, all_stocks=stocks)

    min_part_len = min(p.length for p in flat_parts)

    trim_kerf = (2 * blade_width) if end_trim > 0 else 0.0
    units: List[StockUnit] = []
    for s in stocks:
        name = str(s.get("name", "") or "")
        length = float(s["length"])
        qty = int(s["quantity"])
        sid = str(s.get("id", "stock"))
        eff = length - (2 * end_trim) - trim_kerf
        
        if eff <= 0:
            continue
            
        for i in range(qty):
            units.append(StockUnit(
                name=name,
                length=length,
                effective_length=eff,
                stock_id=f"{sid}_{i}",
            ))

    if not units:
        return _result_from_bins([], flat_parts, flat_parts, blade_width, end_trim, min_part_len=min_part_len, all_stocks=stocks)

    base_order = sorted(flat_parts, key=lambda p: p.length, reverse=True)

    best_bins, best_unplaced = _pack_once(base_order, units, blade_width)
    best_bins = _local_improve(best_bins, units, blade_width, end_trim, min_part_len)
    best_obj = _objective(best_bins, blade_width, end_trim, min_part_len, best_unplaced)

    start = time.perf_counter()
    while (time.perf_counter() - start) < time_limit_s:
        order = _randomized_order(base_order)
        cand_bins, cand_unplaced = _pack_once(order, units, blade_width)
        cand_bins = _local_improve(cand_bins, units, blade_width, end_trim, min_part_len)
        cand_obj = _objective(cand_bins, blade_width, end_trim, min_part_len, cand_unplaced)

        if len(cand_unplaced) < len(best_unplaced):
            best_obj = cand_obj
            best_bins = cand_bins
            best_unplaced = cand_unplaced
        elif len(cand_unplaced) == len(best_unplaced):
            if cand_obj < best_obj:
                best_obj = cand_obj
                best_bins = cand_bins
                best_unplaced = cand_unplaced

    return _result_from_bins(best_bins, flat_parts, best_unplaced, blade_width, end_trim, min_part_len=min_part_len, all_stocks=stocks)


def _randomized_order(base: List[Part]) -> List[Part]:
    arr = base[:]
    n = len(arr)
    if n <= 10:
        random.shuffle(arr)
        return arr
    out: List[Part] = []
    i = 0
    while i < n:
        window = arr[i:i+16]
        window.sort(key=lambda p: p.length + random.random() * 0.001, reverse=True)
        head = window[:4]
        tail = window[4:]
        random.shuffle(tail)
        out.extend(head + tail)
        i += 16
    return out


def _pack_once(
    parts_order: List[Part],
    units_all: List[StockUnit],
    blade_width: float,
) -> Tuple[List[Bin], List[Part]]:
    units_available = sorted(units_all, key=lambda u: u.effective_length)
    
    bins: List[Bin] = []
    unplaced: List[Part] = []

    for part in parts_order:
        best_bin_idx = None
        min_waste = math.inf

        for i, b in enumerate(bins):
            rem = b.remaining_eff(blade_width)
            needed = part.length + (blade_width if b.parts else 0.0)
            
            if needed <= rem:
                waste = rem - needed
                if waste < min_waste:
                    min_waste = waste
                    best_bin_idx = i

        if best_bin_idx is not None:
            bins[best_bin_idx].parts.append(part)
            continue

        chosen_unit_idx = None
        for j, u in enumerate(units_available):
            if part.length <= u.effective_length:
                chosen_unit_idx = j
                break

        if chosen_unit_idx is not None:
            u = units_available.pop(chosen_unit_idx)
            new_bin = Bin(
                name=u.name,
                stock_length=u.length,
                effective_length=u.effective_length,
                stock_id=u.stock_id,
                parts=[part],
            )
            bins.append(new_bin)
        else:
            unplaced.append(part)

    return bins, unplaced


def _local_improve(
    bins: List[Bin],
    units_all: List[StockUnit],
    blade_width: float,
    end_trim: float,
    min_part_len: float,
) -> List[Bin]:
    if len(bins) <= 1:
        return bins
    bins.sort(key=lambda b: (1 if (0 < b.waste(end_trim, blade_width) < min_part_len) else 0, b.waste(end_trim, blade_width)), reverse=True)
    return bins


def _objective(
    bins: List[Bin],
    blade_width: float,
    end_trim: float,
    min_part_len: float,
    unplaced: List[Part],
) -> Tuple[float, int, float, int, int]:
    unplaced_count = len(unplaced)
    wastes = [b.waste(end_trim, blade_width) for b in bins]
    total_waste = sum(wastes)
    small_scrap = sum(w for w in wastes if 0 < w < min_part_len)
    total_blade = sum(b.blade_waste(end_trim, blade_width) for b in bins)
    cuts = sum(b.cuts_count(end_trim) for b in bins)
    bins_count = len(bins)
    loss = total_waste + total_blade
    return (unplaced_count, loss, small_scrap, cuts, bins_count)


def _result_from_bins(
    bins: List[Bin],
    all_parts: List[Part],
    unplaced: List[Part],
    blade_width: float,
    end_trim: float,
    min_part_len: float,
    all_stocks: List[Dict[str, Any]]
) -> Dict[str, Any]:
    
    total_stock_length = sum(b.stock_length for b in bins)
    total_parts_length = 0.0
    for b in bins:
        for p in b.parts:
            total_parts_length += p.length

    total_waste = sum(b.waste(end_trim, blade_width) for b in bins)
    total_blade = sum(b.blade_waste(end_trim, blade_width) for b in bins)
    total_cuts = sum(b.cuts_count(end_trim) for b in bins)

    useful_percent = 0.0
    if total_stock_length > 0:
        useful_percent = (total_parts_length / total_stock_length) * 100.0

    stock_counter = Counter()
    for b in bins:
        key = (b.name, b.stock_length)
        stock_counter[key] += 1

    initial_stock_counter = Counter()
    for s in all_stocks:
        nm = str(s.get("name", "") or "").strip()
        ln = float(s["length"])
        qty = int(s["quantity"])
        initial_stock_counter[(nm, ln)] += qty
        
    unused_stock_counter = initial_stock_counter - stock_counter
    
    unplaced_groups = defaultdict(int)
    for p in unplaced:
        unplaced_groups[(p.length, p.label)] += 1

    unplaced_parts_res = [
        {"length": float(k[0]), "label": k[1], "quantity": v}
        for k, v in unplaced_groups.items()
    ]
    unplaced_parts_res.sort(key=lambda x: x["length"], reverse=True)

    result_bins = []
    for b in bins:
        parts_data = [{"length": p.length, "label": p.label} for p in b.parts]
        result_bins.append({
            "name": b.name,
            "stock_length": b.stock_length,
            "parts": parts_data,
            "cuts_count": b.cuts_count(end_trim),
            "blade_waste": b.blade_waste(end_trim, blade_width),
            "waste": b.waste(end_trim, blade_width),
            "efficiency": (sum(p.length for p in b.parts) / b.stock_length * 100.0) if b.stock_length > 0 else 0.0,
        })

    result_bins.sort(key=lambda x: x["waste"])

    return {
        "bins": result_bins,
        "statistics": {
            "cuts": int(total_cuts),
            "waste": float(total_waste),
            "blade_waste": float(total_blade),
            "useful_percent": float(useful_percent),
            "total_stock_length": float(total_stock_length),
            "total_parts_length": float(total_parts_length),
            "stocks_used": int(len(bins)),
            "stocks_used_grouped": [
                {"name": k[0], "length": k[1], "count": v}
                for k, v in stock_counter.items()
            ],
            "stocks_unused_grouped": [
                {"name": k[0], "length": k[1], "count": v}
                for k, v in unused_stock_counter.items() if v > 0
            ]
        },
        "unplaced_parts": unplaced_parts_res,
    }


def build_text_report(result: Dict[str, Any], project_name: str = "") -> str:
    s = result["statistics"]

    header = []
    if project_name:
        header.append(project_name)
    
    # СТАТИСТИКА
    header.append(f"Точек реза: {int(s['cuts'])}")
    header.append(f"Остаток: {fmt_num(s['waste'])}")
    header.append(f"Отход от лезвия: {fmt_num(s['blade_waste'])}")
    header.append(f"Полезная площадь: {fmt_num(s['useful_percent'])}%")
    header.append("-" * 20)

    # НЕ РАЗМЕЩЕНО (сверху)
    if result.get("unplaced_parts"):
        header.append("⚠️ НЕ РАЗМЕЩЕННЫЕ ДЕТАЛИ (Не влезли):")
        for u in result["unplaced_parts"]:
            lbl = f" [{u['label']}]" if u['label'] else ""
            header.append(f"• {fmt_num(u['length'])} (x{u['quantity']}){lbl}")
        header.append("-" * 20)

    # ИСПОЛЬЗОВАНО (сверху)
    header.append("ИСПОЛЬЗОВАНО ЗАГОТОВОК:")
    for g in s["stocks_used_grouped"]:
        nm = g["name"]
        ln = fmt_num(g["length"])
        cnt = g["count"]
        val = f"{nm} {ln} (x{cnt})" if nm else f"{ln} (x{cnt})"
        header.append(val)
    
    # ОСТАЛОСЬ НА СКЛАДЕ (сверху)
    if s.get("stocks_unused_grouped"):
        header.append("-" * 20)
        header.append("НЕИСПОЛЬЗОВАННЫЕ ЗАГОТОВКИ (Остались на складе):")
        for g in s["stocks_unused_grouped"]:
            nm = g["name"]
            ln = fmt_num(g["length"])
            cnt = g["count"]
            val = f"{nm} {ln} (x{cnt})" if nm else f"{ln} (x{cnt})"
            header.append(val)
    
    header.append("=" * 30)
    header.append("")

    lines = []
    for i, b in enumerate(result["bins"], start=1):
        nm = (b.get("name") or "").strip()
        ln = fmt_num(b["stock_length"])
        n_parts = len(b["parts"])
        title = f"{i}. Заготовка: {nm} {ln}" if nm else f"{i}. Заготовка: {ln}"
        title += f", Детали: {n_parts}шт"
        lines.append(title)

        nums = [fmt_num(p["length"]) for p in b["parts"]]
        nums.append(fmt_num(b["waste"]))

        wrap = 12
        for k in range(0, len(nums), wrap):
            chunk = nums[k:k+wrap]
            lines.append(" | ".join(chunk))

    return "\n".join(header + lines)


def build_html_report(result: Dict[str, Any], project_name: str = "") -> str:
    s = result["statistics"]

    out = []
    if project_name:
        out.append(f"<div class='proj-title'>{project_name}</div>")

    # Статистика
    stats_line = (
        f"Точек реза: <b>{int(s['cuts'])}</b> | "
        f"Остаток: <span class='badge badge-waste'>{fmt_num(s['waste'])}</span> | "
        f"Отход лезвия: {fmt_num(s['blade_waste'])} | "
        f"КПД: {fmt_num(s['useful_percent'])}%"
    )
    out.append(f"<div class='header-line'>{stats_line}</div>")
    out.append("<hr>")

    # Не размещено (сверху, красным)
    if result.get("unplaced_parts"):
        out.append("<div class='warning'><b>⚠️ НЕ РАЗМЕЩЕНО (Не влезли):</b><ul style='margin:5px 0; padding-left:20px;'>")
        for u in result["unplaced_parts"]:
            lbl = f" [{u['label']}]" if u['label'] else ""
            out.append(f"<li>{fmt_num(u['length'])} (x{u['quantity']}){lbl}</li>")
        out.append("</ul></div>")
        out.append("<hr>")

    # Блок заготовок
    out.append("<div style='display:flex; gap: 40px; margin-bottom:15px;'>")
    
    # Использовано
    out.append("<div><b>Использовано заготовок:</b><ul style='margin:5px 0; padding-left:20px;'>")
    for g in s["stocks_used_grouped"]:
        nm = g["name"]
        ln = fmt_num(g["length"])
        cnt = g["count"]
        val = f"{nm} {ln} (x{cnt})" if nm else f"{ln} (x{cnt})"
        out.append(f"<li>{val}</li>")
    out.append("</ul></div>")

    # Не использовано
    if s.get("stocks_unused_grouped"):
        out.append("<div><b>Осталось на складе:</b><ul style='margin:5px 0; padding-left:20px; color:#888;'>")
        for g in s["stocks_unused_grouped"]:
            nm = g["name"]
            ln = fmt_num(g["length"])
            cnt = g["count"]
            val = f"{nm} {ln} (x{cnt})" if nm else f"{ln} (x{cnt})"
            out.append(f"<li>{val}</li>")
        out.append("</ul></div>")
    
    out.append("</div>") # End flex
    out.append("<hr>")

    # Карты раскроя
    for i, b in enumerate(result["bins"], start=1):
        nm = (b.get("name") or "").strip()
        ln = fmt_num(b["stock_length"])
        n_parts = len(b["parts"])
        title = f"{i}. Заготовка: {nm} {ln}" if nm else f"{i}. Заготовка: {ln}"
        title += f", Детали: {n_parts}шт"
        out.append(f"<div class='stock-title'>{title}</div>")

        nums_html = [
            f"<span class='badge badge-piece'>{fmt_num(p['length'])}</span>"
            for p in b["parts"]
        ]
        waste = fmt_num(b["waste"])
        nums_html.append(f"<span class='badge badge-waste'>{waste}</span>")

        line_tokens = []
        for idx, token in enumerate(nums_html):
            if idx > 0:
                line_tokens.append("<span class='sep'>|</span>")
            line_tokens.append(token)

        out.append(f"<div class='cut-line'>{' '.join(line_tokens)}</div>")

    return "\n".join(out)