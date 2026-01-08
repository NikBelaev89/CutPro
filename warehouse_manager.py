import os
from datetime import datetime
import pandas as pd

BASE_DIR = os.path.dirname(__file__)
DATA_DIR = os.path.join(BASE_DIR, "data")
FILE_PATH = os.path.join(DATA_DIR, "warehouse.xlsx")

COL_NAME = "Название"
COL_LEN = "Длина"
COL_QTY = "Количество"
COL_IN = "Дата добавления"
COL_OUT = "Дата списания"

def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def _ensure_file_exists():
    if not os.path.exists(DATA_DIR):
        os.makedirs(DATA_DIR)
    if not os.path.exists(FILE_PATH):
        df = pd.DataFrame(columns=[COL_NAME, COL_LEN, COL_QTY, COL_IN, COL_OUT])
        df.to_excel(FILE_PATH, index=False)

def _read_df() -> pd.DataFrame:
    _ensure_file_exists()
    df = pd.read_excel(FILE_PATH)
    for c in [COL_NAME, COL_LEN, COL_QTY, COL_IN, COL_OUT]:
        if c not in df.columns:
            df[c] = "" if c in (COL_NAME, COL_IN, COL_OUT) else 0
    df = df.fillna("")
    return df

def _write_df(df: pd.DataFrame):
    # сортируем по названию и длине
    df[COL_NAME] = df[COL_NAME].astype(str)
    # length иногда строкой — приводим
    df[COL_LEN] = pd.to_numeric(df[COL_LEN], errors="coerce").fillna(0.0)
    df[COL_QTY] = pd.to_numeric(df[COL_QTY], errors="coerce").fillna(0).astype(int)

    df = df.sort_values(by=[COL_NAME, COL_LEN], ascending=[True, True]).reset_index(drop=True)
    df.to_excel(FILE_PATH, index=False)

def get_warehouse_data():
    df = _read_df()
    data = []
    for _, r in df.iterrows():
        data.append({
            "name": str(r[COL_NAME]),
            "length": float(r[COL_LEN]) if r[COL_LEN] != "" else 0.0,
            "quantity": int(r[COL_QTY]) if r[COL_QTY] != "" else 0,
            "date_in": str(r[COL_IN]),
            "date_out": str(r[COL_OUT]),
        })
    return data

def add_item(name, length, quantity):
    df = _read_df()
    name = str(name or "").strip()
    length = float(length)
    quantity = int(quantity)
    now = _now_str()

    if df.empty:
        df = pd.DataFrame([{COL_NAME: name, COL_LEN: length, COL_QTY: quantity, COL_IN: now, COL_OUT: ""}])
        _write_df(df)
        return

    mask = (df[COL_NAME].astype(str) == name) & (pd.to_numeric(df[COL_LEN], errors="coerce") == length)

    if mask.any():
        df.loc[mask, COL_QTY] = pd.to_numeric(df.loc[mask, COL_QTY], errors="coerce").fillna(0).astype(int) + quantity
        # Дата добавления — если пустая, поставим
        if (df.loc[mask, COL_IN] == "").any():
            df.loc[mask, COL_IN] = now
        # Дату списания не трогаем
    else:
        new_row = pd.DataFrame([{COL_NAME: name, COL_LEN: length, COL_QTY: quantity, COL_IN: now, COL_OUT: ""}])
        df = pd.concat([df, new_row], ignore_index=True)

    _write_df(df)

def remove_item(index: int, quantity: int | None = None):
    """
    Списание со склада:
    - если quantity не задано или >= остатка → удаляем строку
    - иначе уменьшаем количество
    - в любом случае ставим 'Дата списания' = сейчас
    """
    df = _read_df()
    if not (0 <= index < len(df)):
        return False

    now = _now_str()
    cur_qty = int(pd.to_numeric(df.loc[index, COL_QTY], errors="coerce") or 0)

    if quantity is None:
        quantity = cur_qty
    quantity = int(quantity)

    if quantity >= cur_qty:
        # удаляем полностью
        df.loc[index, COL_OUT] = now
        df = df.drop(index)
    else:
        df.loc[index, COL_QTY] = cur_qty - quantity
        df.loc[index, COL_OUT] = now

    _write_df(df)
    return True

def import_remnants(remnants_list):
    # remnants_list: [{'name':..., 'length':..., 'quantity':...}, ...]
    for item in remnants_list:
        add_item(item["name"], item["length"], item["quantity"])