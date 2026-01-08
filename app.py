import threading
import time
import webbrowser
from typing import Any, Dict

from flask import Flask, render_template, request, jsonify, send_file, Response
from flask_cors import CORS

from solver import solve_cutting, build_text_report, build_html_report
from utils.pdf_generator import generate_pdf_report
import warehouse_manager

app = Flask(__name__, static_folder="static", template_folder="templates")
CORS(app)

LAST: Dict[str, Any] = {}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/warehouse")
def warehouse_page():
    return render_template("warehouse.html")


@app.route("/favicon.ico")
def favicon():
    return Response(status=204)


@app.post("/api/calculate")
def api_calculate():
    data = request.get_json(force=True)

    project_name = data.get("project_name", "").strip()
    stocks = data.get("stocks", [])
    parts = data.get("parts", [])
    blade_width = float(data.get("blade_width", 0))
    end_trim = float(data.get("end_trim", 0))
    min_useful = float(data.get("min_useful", 0))

    for i, s in enumerate(stocks):
        s.setdefault("id", f"s_{i}")
    for i, p in enumerate(parts):
        p.setdefault("id", f"p_{i}")

    if not stocks or not parts:
        return jsonify({"success": False, "error": "Нет данных для расчета"})

    result = solve_cutting(stocks, parts, blade_width, end_trim, time_limit_s=4.0)

    report_html = build_html_report(result, project_name)
    report_text = build_text_report(result, project_name)

    global LAST
    LAST = {
        "result": result,
        "settings": {
            "blade_width": blade_width,
            "end_trim": end_trim,
            "project_name": project_name,
            "min_useful": min_useful,
        },
        "report_html": report_html,
        "report_text": report_text,
    }

    return jsonify({"success": True, "result": result, "report_html": report_html})


@app.get("/api/pdf/report")
def api_pdf_report():
    if not LAST:
        return jsonify({"error": "No data"}), 400

    pdf = generate_pdf_report(LAST["result"], LAST["report_text"], LAST["settings"])

    name = LAST["settings"]["project_name"] or "cutting_report"
    safe_name = "".join([c for c in name if c.isalnum() or c in (" ", "-", "_")]).strip()
    return send_file(pdf, as_attachment=True, download_name=f"{safe_name}.pdf", mimetype="application/pdf")


@app.get("/api/report/download")
def api_report_download():
    if not LAST:
        return jsonify({"error": "No data"}), 400
    name = LAST["settings"]["project_name"] or "cutting_report"
    safe_name = "".join([c for c in name if c.isalnum() or c in (" ", "-", "_")]).strip()
    return Response(
        LAST["report_text"],
        mimetype="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.txt"'},
    )


@app.get("/api/warehouse")
def api_get_warehouse():
    return jsonify(warehouse_manager.get_warehouse_data())


@app.post("/api/warehouse/add")
def api_add_warehouse():
    data = request.get_json()
    warehouse_manager.add_item(data.get("name", ""), data["length"], data["quantity"])
    return jsonify({"success": True})


@app.post("/api/warehouse/take")
def api_take_warehouse():
    data = request.get_json()
    idx = int(data["index"])
    qty = data.get("quantity", None)
    warehouse_manager.remove_item(idx, qty)
    return jsonify({"success": True})


@app.post("/api/warehouse/to_stock")
def api_remnants_to_stock():
    data = request.get_json()
    warehouse_manager.import_remnants(data.get("remnants", []))
    return jsonify({"success": True})


def open_browser():
    time.sleep(1)
    webbrowser.open_new("http://127.0.0.1:5000/")


if __name__ == "__main__":
    threading.Thread(target=open_browser, daemon=True).start()
    app.run(host="127.0.0.1", port=5000, debug=False)