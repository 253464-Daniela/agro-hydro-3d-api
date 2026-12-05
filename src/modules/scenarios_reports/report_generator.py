"""Generador de reportes técnicos en Excel (.xlsx) y PDF (.pdf) (RF-10, RN-TRA-01)."""

from io import BytesIO

from fpdf import FPDF
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from src.modules.hydrology.models import Simulation
from src.modules.parcels_agro.models import Parcel


def build_excel_report(parcel: Parcel, simulation: Simulation) -> bytes:
    """Genera un libro Excel (.xlsx) con resumen hidrológico y distribución de riesgo."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen Hidrologico"

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    ws.append(["AgroHydro 3D — Reporte Técnico de Escurrimiento Superficial"])
    ws["A1"].font = Font(size=13, bold=True)
    ws.append(["Etiqueta de Origen (RN-TRA-01)", simulation.origin_tag])
    ws.append([])

    rows = [
        ("Parcela", f"{parcel.code} — {parcel.name}"),
        ("Superficie (ha)", parcel.area_ha),
        ("Zona UTM", f"EPSG:{parcel.utm_epsg}"),
        ("Simulación", simulation.name),
        ("Método Hidrológico", simulation.hydro_method),
        ("Condición AMC", simulation.amc_condition),
        ("CN Ponderado", simulation.weighted_cn),
        ("Infiltración Estimada (mm)", simulation.estimated_infiltration_mm),
        ("Lámina Escurrimiento Q (mm)", simulation.estimated_runoff_depth_mm),
        ("Volumen Escurrido V (m³)", simulation.estimated_runoff_volume_m3),
        ("Caudal Pico Qp (m³/s)", simulation.estimated_peak_flow_m3_s or "N/A"),
        ("Tiempo de Concentración Tc (min)", simulation.time_of_concentration_min or "N/A"),
    ]
    ws.append(["Parámetro", "Valor"])
    for cell in ws[ws.max_row]:
        cell.fill = header_fill
        cell.font = header_font
    for k, v in rows:
        ws.append([k, v])

    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 44

    # Segunda hoja: Riesgo
    ws_risk = wb.create_sheet("Susceptibilidad Riesgo")
    ws_risk.append(["Tipo de Riesgo", "Nivel", "Superficie (ha)", "Porcentaje (%)"])
    for cell in ws_risk[1]:
        cell.fill = header_fill
        cell.font = header_font

    for r in simulation.risk_summaries or []:
        ws_risk.append([r.risk_type, r.level, r.affected_area_ha, r.affected_area_pct])

    for col in ("A", "B", "C", "D"):
        ws_risk.column_dimensions[col].width = 22

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_pdf_report(parcel: Parcel, simulation: Simulation) -> bytes:
    """Genera un reporte técnico en formato PDF con trazabilidad RN-TRA-01."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 10, "AgroHydro 3D - Reporte Tecnico Hidrologico", ln=True)

    pdf.set_font("Helvetica", "B", 9)
    pdf.set_text_color(14, 116, 144)
    pdf.cell(0, 6, f"ORIGEN: {simulation.origin_tag}", ln=True)
    pdf.set_text_color(0, 0, 0)
    pdf.ln(3)

    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "1. Datos de la Parcela y Escenario", ln=True)
    pdf.set_font("Helvetica", "", 10)
    lines = [
        f"Parcela: {parcel.code} - {parcel.name} ({parcel.area_ha:.2f} ha, EPSG:{parcel.utm_epsg})",
        f"Simulacion: {simulation.name} | Metodo: {simulation.hydro_method} | {simulation.amc_condition}",
        f"CN Ponderado: {simulation.weighted_cn} | Infiltracion F: {simulation.estimated_infiltration_mm} mm",
        f"Escurrimiento Q: {simulation.estimated_runoff_depth_mm} mm | Volumen V: {simulation.estimated_runoff_volume_m3} m3",
        f"Caudal Pico Qp: {simulation.estimated_peak_flow_m3_s or 'N/A'} m3/s | Tc: {simulation.time_of_concentration_min or 'N/A'} min",
    ]
    for line in lines:
        pdf.cell(0, 6, line, ln=True)

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "2. Grafica de Balance Hidrico (Escurrimiento vs Infiltracion)", ln=True)
    total_rain = max(0.01, float(simulation.estimated_runoff_depth_mm) + float(simulation.estimated_infiltration_mm))
    q_pct = float(simulation.estimated_runoff_depth_mm) / total_rain
    f_pct = max(0.0, 1.0 - q_pct)
    bar_x, bar_y, bar_w, bar_h = 12.0, pdf.get_y() + 1.0, 180.0, 8.0
    pdf.set_fill_color(14, 165, 233)
    if q_pct > 0:
        pdf.rect(bar_x, bar_y, bar_w * q_pct, bar_h, "F")
    pdf.set_fill_color(16, 185, 129)
    if f_pct > 0:
        pdf.rect(bar_x + bar_w * q_pct, bar_y, bar_w * f_pct, bar_h, "F")
    pdf.set_y(bar_y + bar_h + 2.0)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.cell(
        0,
        5,
        f"Azul = Escurrimiento {simulation.estimated_runoff_depth_mm:.2f} mm ({q_pct*100:.1f}%) | "
        f"Verde = Infiltracion {simulation.estimated_infiltration_mm:.2f} mm ({f_pct*100:.1f}%)",
        ln=True,
    )

    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "3. Distribucion de Susceptibilidad (Inundacion y Erosion)", ln=True)
    risk_colors = {
        "MUY_BAJA": (15, 115, 71),
        "BAJA": (51, 204, 102),
        "MEDIA": (242, 204, 38),
        "ALTA": (242, 115, 26),
        "MUY_ALTA": (224, 38, 38),
    }
    for rtype, rlabel in (("INUNDACION", "Inundacion (TWI/ISI)"), ("EROSION", "Erosion (SPI/RUSLE)")):
        items = {r.level: r for r in (simulation.risk_summaries or []) if r.risk_type == rtype}
        if not items:
            continue
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(0, 5, rlabel, ln=True)
        rx, ry = 12.0, pdf.get_y() + 0.5
        cursor_x = rx
        for lvl in ("MUY_BAJA", "BAJA", "MEDIA", "ALTA", "MUY_ALTA"):
            item = items.get(lvl)
            if item and item.affected_area_pct > 0:
                seg_w = bar_w * (item.affected_area_pct / 100.0)
                rgb = risk_colors[lvl]
                pdf.set_fill_color(*rgb)
                pdf.rect(cursor_x, ry, seg_w, 6.0, "F")
                cursor_x += seg_w
        pdf.set_y(ry + 7.5)

    pdf.set_font("Helvetica", "", 9)
    for r in simulation.risk_summaries or []:
        pdf.cell(
            0,
            5.5,
            f"  - {r.risk_type} [{r.level}]: {r.affected_area_ha:.4f} ha ({r.affected_area_pct:.2f}%)",
            ln=True,
        )

    if simulation.model_warnings:
        pdf.ln(4)
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, "4. Notas Tecnicas y Advertencias", ln=True)
        pdf.set_font("Helvetica", "", 9)
        for w in simulation.model_warnings:
            safe_w = w.encode("latin-1", "replace").decode("latin-1")
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(pdf.epw, 5, f"* {safe_w}")

    return bytes(pdf.output())
