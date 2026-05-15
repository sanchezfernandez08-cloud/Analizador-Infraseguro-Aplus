import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import io
import zipfile
import uuid
from datetime import datetime

# --- IMPORTACIONES PARA REPORTE PDF ---
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

# --- CONFIGURACIÓN DE LA PÁGINA WEB ---
st.set_page_config(
    page_title="Analizador Técnico de Infraseguro y Prorrateo",
    page_icon="🏢",
    layout="wide"
)

# --- CONSTANTE DE MONEDA ---
MONEDA = "UF"

# Umbral de déficit individual a partir del cual se emite advertencia (en UF)
UMBRAL_ALERTA_DEFICIT = 50.0

# --- HELPER DE FORMATO ---
def fmt(valor: float) -> str:
    """Formatea un número con símbolo UF y 2 decimales."""
    return f"{valor:,.2f} {MONEDA}"

# --- MOTOR DE CÁLCULO ---
class EvaluadorSeguros:
    @staticmethod
    def calcular(superficie: float, costo_m2: float, escombros: float,
                 monto_poliza: float, deducible: float, dano_siniestro: float) -> dict:
        costo_obra = superficie * costo_m2
        vrn_total = costo_obra + escombros
        deficit = vrn_total - monto_poliza
        if deficit > 0:
            estado = "INFRASEGURO"
            porcentaje_infraseguro = (deficit / vrn_total) * 100
            factor_pago = monto_poliza / vrn_total
        else:
            estado = "COBERTURA CORRECTA"
            porcentaje_infraseguro = 0.0
            factor_pago = 1.0

        indemnizacion_bruta = dano_siniestro * factor_pago
        indemnizacion_neta = max(0.0, indemnizacion_bruta - deducible)
        perdida_cliente = dano_siniestro - indemnizacion_neta

        return {
            "vrn_total": vrn_total,
            "estado": estado,
            "deficit": max(0.0, deficit),
            "porcentaje_infraseguro": porcentaje_infraseguro,
            "factor_pago": factor_pago,
            "indemnizacion_neta": indemnizacion_neta,
            "perdida_cliente": perdida_cliente,
        }


# --- ✅ MEJORA 1: GRÁFICO GAUGE DE INFRASEGURO ---
def crear_gauge_infraseguro(porcentaje_infraseguro: float, factor_pago: float) -> go.Figure:
    """
    Gauge que muestra el porcentaje de cobertura real (factor_pago * 100).
    Verde = cobertura completa, Amarillo = riesgo moderado, Rojo = infraseguro severo.
    """
    cobertura_pct = factor_pago * 100

    fig = go.Figure(go.Indicator(
        mode="gauge+number+delta",
        value=cobertura_pct,
        number={"suffix": "%", "font": {"size": 28}},
        delta={
            "reference": 100,
            "increasing": {"color": "#00CC96"},
            "decreasing": {"color": "#EF553B"},
            "suffix": "%",
        },
        title={"text": "Cobertura Real de la Póliza", "font": {"size": 14}},
        gauge={
            "axis": {"range": [0, 100], "ticksuffix": "%", "tickfont": {"size": 11}},
            "bar": {"color": "#636EFA", "thickness": 0.25},
            "steps": [
                {"range": [0, 50],  "color": "#FFDDD9"},   # rojo suave
                {"range": [50, 80], "color": "#FFF3CD"},   # amarillo suave
                {"range": [80, 100],"color": "#D4EDDA"},   # verde suave
            ],
            "threshold": {
                "line": {"color": "#1E3D59", "width": 4},
                "thickness": 0.75,
                "value": 100,
            },
        },
    ))
    fig.update_layout(height=280, margin=dict(t=40, b=10, l=20, r=20))
    return fig


# --- ✅ MEJORA 4: GENERADOR DE REPORTES PDF MEJORADO ---
class GeneradorPDF:
    @staticmethod
    def crear_certificado_individual(datos_comunidad: dict, datos_depto: dict,
                                     numero_certificado: str, fecha_emision: str) -> bytes:
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=letter,
                                rightMargin=40, leftMargin=40,
                                topMargin=40, bottomMargin=40)
        story = []
        styles = getSampleStyleSheet()

        # Estilos
        style_titulo    = ParagraphStyle('T1', parent=styles['Heading1'],  fontSize=16, leading=20,
                                          textColor=colors.HexColor('#1E3D59'), alignment=1, spaceAfter=6)
        style_subtitulo = ParagraphStyle('S1', parent=styles['Heading3'],  fontSize=10, leading=13,
                                          textColor=colors.HexColor('#17B890'), alignment=1, spaceAfter=4)
        style_meta      = ParagraphStyle('M1', parent=styles['Normal'],    fontSize=8,  leading=11,
                                          textColor=colors.HexColor('#888888'), alignment=1, spaceAfter=12)
        style_parrafo   = ParagraphStyle('P1', parent=styles['Normal'],    fontSize=10, leading=14,
                                          textColor=colors.HexColor('#333333'), spaceAfter=10, alignment=4)
        style_alerta    = ParagraphStyle('A1', parent=styles['Normal'],    fontSize=10, leading=14,
                                          textColor=colors.HexColor('#842029'), spaceAfter=10, alignment=4)

        # ✅ Encabezado con número de certificado y fecha
        story.append(Paragraph("CERTIFICADO TÉCNICO DE SUFICIENCIA DE SEGURO", style_titulo))
        story.append(Paragraph("INFORME DE COBERTURA INDIVIDUAL — RIESGO DE INFRASEGURO", style_subtitulo))
        story.append(Paragraph(
            f"N° Certificado: <b>{numero_certificado}</b> &nbsp;&nbsp;|&nbsp;&nbsp; Fecha de emisión: <b>{fecha_emision}</b>",
            style_meta
        ))
        story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor('#E2E8F0'), spaceAfter=10))

        # Texto introductorio
        texto_intro = (
            f"El presente documento emite el diagnóstico técnico de suficiencia de póliza para la unidad habitacional "
            f"<b>{datos_depto['Departamento']}</b>. Este análisis evalúa la brecha entre el costo real estimado de "
            f"reconstrucción a nuevo y el capital respaldado por la póliza colectiva actual de la copropiedad."
        )
        story.append(Paragraph(texto_intro, style_parrafo))

        # Tabla de datos
        moneda = MONEDA
        datos_tabla = [
            [Paragraph("<b>Concepto Técnico / Financiero</b>", style_parrafo),
             Paragraph(f"<b>Valor Calculado ({moneda})</b>", style_parrafo)],
            ["Identificación de la Unidad",                    str(datos_depto['Departamento'])],
            ["Porcentaje de Alícuota / Derecho Común",         f"{datos_depto['Alicuota'] * 100:.4f}%"],
            ["VRN Individual Sugerido",                        f"{datos_depto['VRN Individual Sugerido']:,.2f} {moneda}"],
            ["Monto Asegurado Actual Asignado",                f"{datos_depto['Monto Asegurado Actual']:,.2f} {moneda}"],
            ["Déficit de Cobertura (Brecha)",                  f"{datos_depto['Déficit de Cobertura']:,.2f} {moneda}"],
            ["Estado de Cobertura Global de la Comunidad",     datos_comunidad['estado']],
            ["Factor Máximo de Pago Esperable (Aseguradora)",  f"{datos_comunidad['factor_pago']*100:.1f}%"],
        ]

        t = Table(datos_tabla, colWidths=[270, 230])
        estilo_tabla = [
            ('BACKGROUND',  (0, 0), (1, 0), colors.HexColor('#1E3D59')),
            ('TEXTCOLOR',   (0, 0), (1, 0), colors.white),
            ('GRID',        (0, 0), (-1, -1), 1, colors.HexColor('#E2E8F0')),
            ('TOPPADDING',  (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING',(0, 0),(-1, -1), 5),
        ]
        for i in range(1, len(datos_tabla)):
            color_fila = colors.white if i % 2 != 0 else colors.HexColor('#F8FAFC')
            estilo_tabla.append(('BACKGROUND', (0, i), (-1, i), color_fila))

        # Resaltar fila de déficit si es alto
        deficit_val = datos_depto['Déficit de Cobertura']
        if deficit_val > UMBRAL_ALERTA_DEFICIT:
            estilo_tabla.append(('BACKGROUND', (1, 5), (1, 5), colors.HexColor('#FFDDD9')))
            estilo_tabla.append(('TEXTCOLOR',  (1, 5), (1, 5), colors.HexColor('#842029')))

        t.setStyle(TableStyle(estilo_tabla))
        story.append(t)
        story.append(Spacer(1, 12))

        # ✅ Alerta de déficit alto en el PDF
        if deficit_val > UMBRAL_ALERTA_DEFICIT:
            story.append(Paragraph(
                f"⚠ <b>ALERTA:</b> El déficit de cobertura de esta unidad supera las {UMBRAL_ALERTA_DEFICIT:.0f} {moneda}. "
                f"Se recomienda revisar el monto asegurado de la póliza colectiva con carácter urgente.",
                style_alerta
            ))

        # Escenario de siniestro
        story.append(Paragraph("<b>ESCENARIO DE SINIESTRO PARCIAL SIMULADO</b>", styles['Heading4']))
        texto_siniestro = (
            f"Bajo un escenario de siniestro en la comunidad donde los daños materiales totales asciendan a "
            f"<b>{datos_comunidad['dano_siniestro']:,.2f} {moneda}</b>, y tras la aplicación de la regla proporcional "
            f"por infraseguro, esta unidad registrará una pérdida directa indexada a su alícuota de: "
            f"<b>{datos_depto['Pérdida en Siniestro Simulado']:,.2f} {moneda}</b>. "
            f"Este monto deberá ser financiado por el copropietario para levantar la reconstrucción de sus áreas comunes y privadas."
        )
        story.append(Paragraph(texto_siniestro, style_parrafo))

        # Firmas
        story.append(Spacer(1, 35))
        datos_firma = [
            ["_________________________", "_________________________"],
            ["Firma del Tasador Técnico", "Firma Administración / Comité"]
        ]
        tf = Table(datos_firma, colWidths=[250, 250])
        tf.setStyle(TableStyle([
            ('ALIGN',    (0, 0), (-1, -1), 'CENTER'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
        ]))
        story.append(tf)

        doc.build(story)
        buffer.seek(0)
        return buffer.getvalue()


# =============================================================================
# --- INTERFAZ GRÁFICA ---
# =============================================================================
st.title("🏢 Tasación de Reconstrucción, Infraseguro y Prorrateo Masivo")
tab_general, tab_masivo = st.tabs(["📊 Análisis General y Siniestros", "📂 Prorrateo Masivo y Descarga ZIP"])

with st.sidebar:
    st.header("🛠️ Parámetros Técnicos")
    st.caption(f"Todos los valores monetarios en **{MONEDA}**")
    superficie   = st.slider("Superficie Total Edificada (m²)",     min_value=50,   max_value=30000, value=5200,  step=50)
    costo_m2     = st.slider(f"Costo Reconstrucción Técnico ({MONEDA}/m²)", min_value=5.0,  max_value=50.0,  value=22.5,  step=0.5)
    escombros    = st.number_input(f"Gastos de Demolición y Escombros ({MONEDA})", min_value=0,    value=3500,  step=500)
    monto_poliza = st.number_input(f"Monto Asegurado Estructura — Póliza ({MONEDA})", min_value=1000, value=80000, step=1000)
    deducible    = st.number_input(f"Deducible Contratado ({MONEDA})",               min_value=0,    value=150)

    # Bug 3 corregido: valor inicial nunca supera el máximo
    max_dano = max(int(superficie * costo_m2), 1000)
    dano_siniestro = st.slider(
        f"Costo Estimado de Daños ({MONEDA})",
        min_value=0,
        max_value=max_dano,
        value=min(12000, max_dano),
        step=500
    )

    st.markdown("---")
    st.caption(f"🔔 Alerta de déficit individual activada a partir de **{UMBRAL_ALERTA_DEFICIT:.0f} {MONEDA}**")

res = EvaluadorSeguros.calcular(superficie, costo_m2, escombros, monto_poliza, deducible, dano_siniestro)

# =============================================================================
with tab_general:
    # --- Métricas principales ---
    st.subheader("Diagnóstico de Cobertura")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("VRN Técnico Requerido",  fmt(res['vrn_total']))
    c2.metric("Monto en Póliza",        fmt(monto_poliza))
    c3.metric("Indemnización Neta",     fmt(res['indemnizacion_neta']))
    if res['estado'] == "INFRASEGURO":
        c4.metric("Déficit de Capital", fmt(res['deficit']), delta=f"-{res['porcentaje_infraseguro']:.1f}%", delta_color="inverse")
        st.error(f"⚠️ **ESTADO: INFRASEGURO** — La aseguradora liquidará como máximo el **{res['factor_pago']*100:.1f}%** del daño declarado.")
    else:
        c4.metric("Déficit de Capital", "0,00 UF", delta_color="normal")
        st.success("✅ **ESTADO: COBERTURA ADECUADA** — La póliza respalda el 100% del VRN técnico.")

    st.markdown("---")

    col_izq, col_der = st.columns(2)

    with col_izq:
        # ✅ MEJORA 1: Gauge de infraseguro
        st.subheader("Índice de Cobertura")
        fig_gauge = crear_gauge_infraseguro(res['porcentaje_infraseguro'], res['factor_pago'])
        st.plotly_chart(fig_gauge, use_container_width=True)

        # Gráfico de barras VRN vs Póliza
        st.subheader("VRN Técnico vs. Seguro Contratado")
        fig_barras = go.Figure()
        fig_barras.add_trace(go.Bar(name=f'VRN Técnico Real ({MONEDA})',    x=['Capital'], y=[res['vrn_total']], marker_color='#EF553B'))
        fig_barras.add_trace(go.Bar(name=f'Seguro Contratado ({MONEDA})',   x=['Capital'], y=[monto_poliza],     marker_color='#636EFA'))
        fig_barras.update_layout(barmode='group', yaxis_title=MONEDA, height=300, margin=dict(t=20, b=20))
        st.plotly_chart(fig_barras, use_container_width=True)

    with col_der:
        st.subheader("Simulación de Siniestro Parcial")
        fig_siniestro = go.Figure(data=[
            go.Bar(name=f'Daño Evaluado ({MONEDA})',         x=['Siniestro'], y=[dano_siniestro],          marker_color='#FECB52'),
            go.Bar(name=f'Pago de Aseguradora ({MONEDA})',   x=['Siniestro'], y=[res['indemnizacion_neta']], marker_color='#00CC96'),
            go.Bar(name=f'Pérdida Comunidad ({MONEDA})',     x=['Siniestro'], y=[res['perdida_cliente']],   marker_color='#AB63FA'),
        ])
        fig_siniestro.update_layout(barmode='group', yaxis_title=MONEDA, height=300, margin=dict(t=20, b=20))
        st.plotly_chart(fig_siniestro, use_container_width=True)

        # Resumen numérico del siniestro
        st.markdown(f"""
        | Concepto | Monto ({MONEDA}) |
        |---|---|
        | Daño total del siniestro | `{dano_siniestro:,.2f}` |
        | Pago neto de aseguradora | `{res['indemnizacion_neta']:,.2f}` |
        | Pérdida que asume la comunidad | `{res['perdida_cliente']:,.2f}` |
        | Deducible aplicado | `{deducible:,.2f}` |
        """)


# =============================================================================
with tab_masivo:
    st.subheader("Carga de Excel, Emisión de Informes e Impresión ZIP Masiva")
    archivo_cargado = st.file_uploader("Sube el archivo Excel (.xlsx) con columnas: Departamento, Alicuota", type=["xlsx"])

    if archivo_cargado is not None:
        try:
            df = pd.read_excel(archivo_cargado)
            df.columns = df.columns.str.strip()

            if "Departamento" in df.columns and "Alicuota" in df.columns:
                # Normalizar alícuota
                if df["Alicuota"].dtype == object:
                    df["Alicuota"] = df["Alicuota"].str.replace("%", "").astype(float)
                if df["Alicuota"].max() > 1.0:
                    df["Alicuota"] = df["Alicuota"] / 100.0

                # Calcular columnas derivadas
                df["VRN Individual Sugerido"]      = df["Alicuota"] * res["vrn_total"]
                df["Monto Asegurado Actual"]       = df["Alicuota"] * monto_poliza
                df["Déficit de Cobertura"]         = df["VRN Individual Sugerido"] - df["Monto Asegurado Actual"]
                df["Pérdida en Siniestro Simulado"]= df["Alicuota"] * res["perdida_cliente"]

                # ✅ MEJORA 3: Columna de alerta por déficit alto
                df["⚠️ Alerta Déficit"] = df["Déficit de Cobertura"].apply(
                    lambda x: f"🔴 Déficit > {UMBRAL_ALERTA_DEFICIT:.0f} {MONEDA}" if x > UMBRAL_ALERTA_DEFICIT else "✅ OK"
                )

                n_alertas = (df["Déficit de Cobertura"] > UMBRAL_ALERTA_DEFICIT).sum()
                if n_alertas > 0:
                    st.warning(f"⚠️ **{n_alertas} unidad(es)** presentan déficit individual superior a {UMBRAL_ALERTA_DEFICIT:.0f} {MONEDA}. Revisa la columna '⚠️ Alerta Déficit'.")

                # Vista visual formateada
                df_visual = df.copy()
                for col in ["VRN Individual Sugerido", "Monto Asegurado Actual",
                            "Déficit de Cobertura", "Pérdida en Siniestro Simulado"]:
                    df_visual[col] = df_visual[col].map(lambda x: f"{x:,.2f} {MONEDA}")
                df_visual["Alicuota"] = (df["Alicuota"] * 100).map("{:.4f}%".format)

                st.dataframe(df_visual, use_container_width=True)

                # ✅ MEJORA 2: Exportación a Excel
                st.markdown("---")
                st.subheader("📥 Exportar tabla a Excel")

                excel_buffer = io.BytesIO()
                with pd.ExcelWriter(excel_buffer, engine="openpyxl") as writer:
                    # Hoja 1: datos numéricos limpios para cálculos posteriores
                    df.to_excel(writer, index=False, sheet_name="Datos_Numéricos")
                    # Hoja 2: vista formateada igual a la tabla en pantalla
                    df_visual.to_excel(writer, index=False, sheet_name="Vista_Formateada")
                excel_buffer.seek(0)

                st.download_button(
                    label="📊 Descargar tabla como Excel (.xlsx)",
                    data=excel_buffer.getvalue(),
                    file_name="Prorrateo_Infraseguro_Comunidad.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )

                # --- Descarga ZIP de certificados PDF ---
                st.markdown("---")
                st.subheader("📦 Descarga Masiva de Certificados PDF")

                datos_comunidad_pdf = {
                    "estado": res["estado"],
                    "factor_pago": res["factor_pago"],
                    "dano_siniestro": dano_siniestro
                }
                fecha_emision = datetime.now().strftime("%d/%m/%Y")

                if st.button("🔄 Generar paquete ZIP de certificados"):
                    with st.spinner("Generando certificados PDF individuales..."):
                        zip_buffer = io.BytesIO()
                        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
                            for index, row in df.iterrows():
                                fila_depto = row.to_dict()
                                # ✅ MEJORA 4: número de certificado único por depto
                                num_cert = f"CERT-{datetime.now().strftime('%Y%m%d')}-{str(index+1).zfill(4)}"
                                pdf_bytes = GeneradorPDF.crear_certificado_individual(
                                    datos_comunidad_pdf, fila_depto, num_cert, fecha_emision
                                )
                                nombre_archivo = f"Certificado_Depto_{str(fila_depto['Departamento']).replace(' ', '_')}.pdf"
                                zip_file.writestr(nombre_archivo, pdf_bytes)
                        zip_buffer.seek(0)
                        st.session_state["zip_data"] = zip_buffer.getvalue()
                    st.success(f"✅ Paquete con {len(df)} certificados listo para descargar.")

                if "zip_data" in st.session_state:
                    st.download_button(
                        label="⚡ DESCARGAR TODOS LOS CERTIFICADOS (ZIP)",
                        data=st.session_state["zip_data"],
                        file_name="Certificados_Infraseguro_Comunidad.zip",
                        mime="application/zip"
                    )

                # --- Descarga individual ---
                st.markdown("---")
                st.subheader("🖨️ Descarga Individual de Certificado")
                lista_deptos = df["Departamento"].astype(str).tolist()
                depto_sel = st.selectbox("Seleccione una unidad:", lista_deptos)
                if depto_sel:
                    idx_sel   = lista_deptos.index(depto_sel)
                    fila_sel  = df[df["Departamento"].astype(str) == depto_sel].iloc[0].to_dict()
                    num_cert  = f"CERT-{datetime.now().strftime('%Y%m%d')}-{str(idx_sel+1).zfill(4)}"
                    pdf_ind   = GeneradorPDF.crear_certificado_individual(
                        datos_comunidad_pdf, fila_sel, num_cert, fecha_emision
                    )
                    st.download_button(
                        label=f"📥 Descargar PDF — Depto {depto_sel}",
                        data=pdf_ind,
                        file_name=f"Certificado_Depto_{depto_sel}.pdf",
                        mime="application/pdf"
                    )
            else:
                st.error("❌ El archivo Excel debe contener las columnas: 'Departamento' y 'Alicuota'.")

        except Exception as e:
            st.error(f"❌ Error operativo: {e}")
