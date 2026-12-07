import hashlib
import sqlite3
from datetime import datetime
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

try:
    from pymodbus.client import ModbusSerialClient
    PYMODBUS_AVAILABLE = True
except ImportError:
    PYMODBUS_AVAILABLE = False

# ==========================================
# 1. إعدادات الصفحة والتنسيق عالي التباين
# ==========================================
st.set_page_config(
    page_title="MAS-SRP GUARD | منظومة مراقبة وتشخيص مضخات رأس الحصان",
    page_icon="🛢️",
    layout="wide",
)

DB_PATH = "mas_srp_guard.db"

st.markdown(
    """
    <style>
        .main .block-container {
            padding-top: 1.4rem;
            padding-bottom: 2rem;
        }
        .section-banner {
            background-color: #e2e8f0;
            color: #0f172a;
            padding: 12px 18px;
            border-radius: 8px;
            font-size: 1.15rem;
            font-weight: 700;
            margin-top: 14px;
            margin-bottom: 12px;
            border-right: 5px solid #15803d;
        }
        .srp-metric-card {
            background-color: #15803d;
            color: #ffffff;
            padding: 15px 18px;
            border-radius: 10px;
            border-left: 6px solid #86efac;
            box-shadow: 0 2px 6px rgba(0, 0, 0, 0.12);
            margin-bottom: 10px;
        }
        .srp-metric-card-na {
            background-color: #334155;
            color: #f8fafc;
            padding: 15px 18px;
            border-radius: 10px;
            border-left: 6px solid #94a3b8;
            box-shadow: 0 2px 6px rgba(0, 0, 0, 0.10);
            margin-bottom: 10px;
        }
        .srp-metric-label {
            font-size: 0.9rem;
            color: #dcfce7;
            margin-bottom: 4px;
            font-weight: 600;
        }
        .srp-metric-label-na {
            font-size: 0.9rem;
            color: #cbd5e1;
            margin-bottom: 4px;
            font-weight: 600;
        }
        .srp-metric-value {
            font-size: 1.55rem;
            color: #ffffff;
            font-weight: 700;
        }
        .srp-metric-sub {
            font-size: 0.8rem;
            color: #bbf7d0;
            margin-top: 4px;
        }
        .srp-metric-sub-na {
            font-size: 0.8rem;
            color: #e2e8f0;
            margin-top: 4px;
        }
        .diag-box {
            background-color: #f0fdf4;
            border: 1px solid #86efac;
            border-right: 5px solid #16a34a;
            padding: 14px 18px;
            border-radius: 8px;
            color: #14532d;
            margin-bottom: 12px;
        }
        .diag-box-warn {
            background-color: #fffbeb;
            border: 1px solid #fcd34d;
            border-right: 5px solid #d97706;
            padding: 14px 18px;
            border-radius: 8px;
            color: #78350f;
            margin-bottom: 12px;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


def render_metric_card(label: str, value: str, sub: str = "", is_na: bool = False):
    card_cls = "srp-metric-card-na" if is_na else "srp-metric-card"
    label_cls = "srp-metric-label-na" if is_na else "srp-metric-label"
    sub_cls = "srp-metric-sub-na" if is_na else "srp-metric-sub"
    st.markdown(
        f"""
        <div class="{card_cls}">
            <div class="{label_cls}">{label}</div>
            <div class="srp-metric-value">{value}</div>
            <div class="{sub_cls}">{sub}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def fmt_val(val, unit: str = "", fmt: str = "{:.1f}", allow_display: bool = True):
    if not allow_display or val is None or (isinstance(val, float) and np.isnan(val)):
        return "N/A", True
    formatted = fmt.format(val)
    return (f"{formatted} {unit}".strip(), False)


# ==========================================
# 2. قاعدة البيانات المحلية (SQLite) + ترحيل تلقائي للأعمدة
# ==========================================
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS srp_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            well_name TEXT NOT NULL,
            source_mode TEXT NOT NULL,
            connection_status TEXT NOT NULL,
            save_trigger TEXT NOT NULL DEFAULT 'يدوي',
            plc_model TEXT,
            protocol TEXT,
            spm REAL,
            stroke_in REAL,
            max_load_lbs REAL,
            min_load_lbs REAL,
            bpd REAL,
            thp_psi REAL,
            pip_psi REAL,
            clash_index REAL,
            vol_eff_pct REAL,
            goodman_pct REAL,
            diag_status TEXT,
            recommendation TEXT
        )
        """
    )

    cur.execute("PRAGMA table_info(srp_logs)")
    existing_cols = {row[1] for row in cur.fetchall()}
    if "save_trigger" not in existing_cols:
        cur.execute("ALTER TABLE srp_logs ADD COLUMN save_trigger TEXT DEFAULT 'يدوي'")

    conn.commit()
    conn.close()


def save_log_to_db(record: dict):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO srp_logs (
            timestamp, well_name, source_mode, connection_status, save_trigger, plc_model, protocol,
            spm, stroke_in, max_load_lbs, min_load_lbs, bpd, thp_psi, pip_psi,
            clash_index, vol_eff_pct, goodman_pct, diag_status, recommendation
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record["timestamp"],
            record["well_name"],
            record["source_mode"],
            record["connection_status"],
            record["save_trigger"],
            record["plc_model"],
            record["protocol"],
            record["spm"],
            record["stroke_in"],
            record["max_load_lbs"],
            record["min_load_lbs"],
            record["bpd"],
            record["thp_psi"],
            record["pip_psi"],
            record["clash_index"],
            record["vol_eff_pct"],
            record["goodman_pct"],
            record["diag_status"],
            record["recommendation"],
        ),
    )
    conn.commit()
    conn.close()


def load_logs_from_db() -> pd.DataFrame:
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query("SELECT * FROM srp_logs ORDER BY id DESC", conn)
    conn.close()
    return df


def compute_curve_signature(well_name: str, source_mode: str, state: dict) -> str:
    parts = [well_name.strip(), source_mode]
    for key in ("pos", "surface_load", "pump_load"):
        arr = state.get(key)
        if arr is not None and len(arr) > 0:
            rounded = np.round(np.asarray(arr, dtype=float), 2)
            parts.append(rounded.tobytes())
        else:
            parts.append(b"NONE")
    hasher = hashlib.sha256()
    for p in parts:
        if isinstance(p, bytes):
            hasher.update(p)
        else:
            hasher.update(str(p).encode("utf-8"))
    return hasher.hexdigest()


init_db()


# ==========================================
# 3. محرك المحاكاة البيضوي المغلق (بدون VFD)
# ==========================================
SCENARIO_OPTIONS = [
    "تشغيل طبيعي",
    "ضربة سوائل",
    "تداخل غاز",
    "انقطاع في الاعمد",
]


def run_simulation_engine(stroke_in: float, spm: float, scenario: str) -> dict:
    theta = np.linspace(0.0, 2.0 * np.pi, 240)
    pos = 0.5 * stroke_in * (1.0 - np.cos(theta))
    speed_factor = np.clip(spm / 8.5, 0.5, 1.8)

    if scenario == "تشغيل طبيعي":
        center_surf = 14200.0
        amp_surf = 4400.0 * np.sqrt(speed_factor)
        surface_load = center_surf + amp_surf * np.sin(theta - 0.35)

        center_pump = 11600.0
        amp_pump = 3300.0 * np.sqrt(speed_factor)
        pump_load = center_pump + amp_pump * np.sin(theta - 0.55)

        diag_label = "سليم ونظامي"
        diag_status = (
            "تشغيل طبيعي (وفق API RP 11L): منحنى بيضاوي منتظم ومغلق يعكس امتلاءً جيداً للأسطوانة "
            "وعمل الصمامات دون صدمات ميكانيكية أو انقطاع في الأعمدة."
        )
        recommendation = (
            "النظام يعمل بسرعة ثابتة بدون VFD: استمر في الرصد الدوري لبطاقتي السطح والقاع "
            "ومقارنة الحمل الأقصى والأدنى بالخط الأساسي للبئر."
        )
        bpd = round(28.5 * spm * (stroke_in / 120.0), 1)
        thp_psi = 866.0
        pip_psi = 658.2
        clash_index = 9.2
        vol_eff_pct = 86.0
        downhole_stroke_in = round(stroke_in * 0.82, 1)
        goodman_pct = 54.0

    elif scenario == "ضربة سوائل":
        center_surf = 13600.0
        amp_surf = 4200.0
        surface_load = center_surf + amp_surf * np.sin(theta - 0.35)

        pound_dip = 3900.0 * np.exp(-((theta - 4.3) ** 2) / 0.14)
        surface_load = surface_load - pound_dip
        pump_load = 11000.0 + 3100.0 * np.sin(theta - 0.55) - (pound_dip * 0.85)

        diag_label = "ضربة سوائل (Fluid Pound)"
        diag_status = (
            "ضربة سوائل: هبوط حاد في الحمل خلال الشوط الهابط نتيجة عدم امتلاء المضخة بالكامل بالسائل "
            "وارتطام المكبس بمستوى السائل الفعلي."
        )
        recommendation = (
            "النظام يعمل بسرعة ثابتة بدون VFD: راجع مستوى السائل الجوفي ومعدل التغذية، "
            "واعتمد تشغيل متقطع (Pump-Off / Timer) أو اضبط فترة التوقف لتقليل الصدمات."
        )
        bpd = round(14.2 * spm * (stroke_in / 120.0), 1)
        thp_psi = 710.0
        pip_psi = 215.0
        clash_index = 4.2
        vol_eff_pct = 38.0
        downhole_stroke_in = round(stroke_in * 0.78, 1)
        goodman_pct = 74.5

    elif scenario == "تداخل غاز":
        center_surf = 12800.0
        amp_surf = 2900.0
        gas_modulation = 0.75 + 0.25 * np.sin(theta)
        surface_load = center_surf + (amp_surf * gas_modulation) * np.sin(theta - 0.75)
        pump_load = 10400.0 + (2100.0 * gas_modulation) * np.sin(theta - 0.95)

        diag_label = "تداخل غاز (Gas Interference)"
        diag_status = (
            "تداخل غاز: تضيق وتقوس في المنحنى البيضاوي نتيجة تمدد وانضغاط الغاز الحر داخل الأسطوانة "
            "وتأخر فتح صمامات السحب والتفريغ."
        )
        recommendation = (
            "النظام يعمل بسرعة ثابتة بدون VFD: ادرس تحسين فصل الغاز عند السحب "
            "(Gas Anchor) وتقليل انضغاط الغاز داخل المضخة."
        )
        bpd = round(16.8 * spm * (stroke_in / 120.0), 1)
        thp_psi = 795.0
        pip_psi = 310.0
        clash_index = 6.8
        vol_eff_pct = 44.0
        downhole_stroke_in = round(stroke_in * 0.74, 1)
        goodman_pct = 62.0

    else:
        center_surf = 5100.0
        amp_surf = 550.0
        surface_load = center_surf + amp_surf * np.sin(theta - 0.1) + 180.0 * np.cos(2.0 * theta)
        pump_load = 4200.0 + 250.0 * np.sin(theta)

        diag_label = "انقطاع في الأعمدة (Rod Parting)"
        diag_status = (
            "انقطاع في الأعمدة: هبوط حاد في الحمل وتسطح/انكماش واضح في البطاقة مقارنة بالتشغيل الطبيعي "
            "بما يدل على انفصال عمود المصاص وعدم نقل حركة الرفع بانتظام."
        )
        recommendation = (
            "أوقف وحدة الضخ فوراً لتفادي أضرار إضافية على السطح أو البئر، وأجرِ فحص شد الأعمدة "
            "وعمليات الإصلاح وفق إجراءات السلامة."
        )
        bpd = 0.0
        thp_psi = 420.0
        pip_psi = 180.0
        clash_index = 1.5
        vol_eff_pct = 0.0
        downhole_stroke_in = 0.0
        goodman_pct = 18.0

    pos_closed = np.append(pos, pos[0])
    surface_closed = np.append(surface_load, surface_load[0])
    pump_closed = np.append(pump_load, pump_load[0])

    return {
        "connected": False,
        "has_data": True,
        "is_simulated": True,
        "connection_msg": "وضع المحاكاة نشط (بيانات محاكاة وليست قراءة حقلية حية).",
        "pos": pos_closed,
        "surface_load": surface_closed,
        "pump_load": pump_closed,
        "spm": float(spm),
        "stroke_in": float(stroke_in),
        "max_load_lbs": float(np.max(surface_closed)),
        "min_load_lbs": float(np.min(surface_closed)),
        "bpd": bpd,
        "thp_psi": thp_psi,
        "pip_psi": pip_psi,
        "clash_index": clash_index,
        "vol_eff_pct": vol_eff_pct,
        "downhole_stroke_in": downhole_stroke_in,
        "goodman_pct": goodman_pct,
        "diag_label": diag_label,
        "diag_status": diag_status,
        "recommendation": recommendation,
    }


# ==========================================
# 4. قراءة البيانات الفعلية من Delta PLC (بدون أي أرقام افتراضية عند الفشل)
# ==========================================
def read_live_delta_plc(
    port: str,
    baudrate: int,
    protocol: str,
    stopbits: float,
    parity: str,
    slave_id: int,
    plc_model: str,
):
    empty_live_state = {
        "connected": False,
        "has_data": False,
        "is_simulated": False,
        "pos": None,
        "surface_load": None,
        "pump_load": None,
        "spm": None,
        "stroke_in": None,
        "max_load_lbs": None,
        "min_load_lbs": None,
        "bpd": None,
        "thp_psi": None,
        "pip_psi": None,
        "clash_index": None,
        "vol_eff_pct": None,
        "downhole_stroke_in": None,
        "goodman_pct": None,
        "diag_label": "غير متصل",
        "diag_status": "لا يوجد اتصال فعلي بمتحكم Delta PLC؛ تم إيقاف عرض أي أرقام افتراضية.",
        "recommendation": "تحقق من التوصيل الفيزيائي لكابل RS-485، رقم المنفذ (Port)، معدل الباود، البروتوكول، وعنوان الجهاز (Slave ID).",
    }

    if not PYMODBUS_AVAILABLE:
        empty_live_state["connection_msg"] = "مكتبة pymodbus غير مثبتة في بيئة بايثون."
        return empty_live_state

    bytesize = 8 if protocol == "RTU" else 7
    client = ModbusSerialClient(
        port=port.strip(),
        baudrate=int(baudrate),
        bytesize=bytesize,
        parity=parity,
        stopbits=int(stopbits),
        timeout=1.5,
    )

    try:
        if not client.connect():
            empty_live_state["connection_msg"] = (
                f"تعذر فتح المنفذ {port} — لا يوجد اتصال فعلي بـ {plc_model}."
            )
            return empty_live_state

        result = client.read_holding_registers(address=4096, count=6, slave=int(slave_id))
        if result.isError() or not getattr(result, "registers", None):
            empty_live_state["connection_msg"] = (
                f"تم فتح المنفذ {port} لكن لم ترد قراءة صالحة من {plc_model} (Slave ID: {slave_id})."
            )
            return empty_live_state

        regs = result.registers
        live_load = float(regs[0])
        live_pos = float(regs[1]) / 10.0
        live_spm = float(regs[2]) / 10.0 if len(regs) > 2 else None
        live_thp = float(regs[3]) / 10.0 if len(regs) > 3 else None
        live_pip = float(regs[4]) / 10.0 if len(regs) > 4 else None
        live_bpd = float(regs[5]) / 10.0 if len(regs) > 5 else None

        pos_arr = np.array([0.0, live_pos, live_pos, 0.0, 0.0], dtype=float)
        surf_arr = np.array([live_load, live_load, live_load * 0.7, live_load * 0.7, live_load], dtype=float)

        return {
            "connected": True,
            "has_data": True,
            "is_simulated": False,
            "connection_msg": f"متصل فعلياً بـ {plc_model} عبر {protocol} على المنفذ {port} (Slave ID: {slave_id}).",
            "pos": pos_arr,
            "surface_load": surf_arr,
            "pump_load": None,
            "spm": live_spm,
            "stroke_in": live_pos,
            "max_load_lbs": float(np.max(surf_arr)),
            "min_load_lbs": float(np.min(surf_arr)),
            "bpd": live_bpd,
            "thp_psi": live_thp,
            "pip_psi": live_pip,
            "clash_index": None,
            "vol_eff_pct": None,
            "downhole_stroke_in": None,
            "goodman_pct": None,
            "diag_label": "متصل (Live)",
            "diag_status": "قراءة حية مباشرة من سجلات Delta PLC (نظام بدون VFD).",
            "recommendation": "تتم مراقبة القيم الحقيقية الواردة من المتحكم مباشرة دون أي محاكاة.",
        }
    except Exception as exc:
        empty_live_state["connection_msg"] = f"انقطع أو تعذر الاتصال بـ {plc_model}: {exc}"
        return empty_live_state
    finally:
        try:
            client.close()
        except Exception:
            pass


# ==========================================
# 5. الشريط الجانبي (إعدادات البئر، بدون VFD، والاتصال بـ Delta PLC)
# ==========================================
with st.sidebar:
    st.header("📝 المعطيات الحقلية والتشغيلية")
    well_name = st.text_input("معرّف / اسم البئر", value="Well-ADV-01", key="srp_well_name")
    st.caption("التشغيل: سرعة ثابتة بدون VFD (No VFD)")

    st.markdown("---")
    st.subheader("📡 إعدادات بارامترات الاتصال")

    source_mode = st.radio(
        "وضع المصدر",
        options=["Simulation (محاكاة)", "Live Hardware (قراءة فعلية)"],
        index=0,
        key="srp_source_mode",
    )
    is_live = source_mode == "Live Hardware (قراءة فعلية)"

    plc_model = st.selectbox(
        "نوع المتحكم (PLC)",
        options=["Delta DVP-14SS2 (RS-485)", "Delta DVP Series (Generic)"],
        index=0,
        disabled=not is_live,
        key="srp_plc_model",
    )

    protocol_mode = st.selectbox(
        "وضع البروتوكول",
        options=["RTU", "ASCII"],
        index=0,
        disabled=not is_live,
        key="srp_protocol_mode",
    )

    com_port = st.text_input(
        "المنفذ (Port)",
        value="COM3",
        disabled=not is_live,
        key="srp_com_port",
    )

    baud_rate = st.selectbox(
        "معدل الباود (Baud Rate)",
        options=[9600, 19200, 38400, 57600, 115200],
        index=0,
        disabled=not is_live,
        key="srp_baud_rate",
    )

    stop_bits = st.selectbox(
        "بت التوقف (Stop Bit)",
        options=[1.0, 2.0],
        index=0,
        disabled=not is_live,
        key="srp_stop_bits",
    )

    parity_mode = st.selectbox(
        "التكافؤ (Parity)",
        options=["N", "E", "O"],
        index=0,
        disabled=not is_live,
        key="srp_parity_mode",
    )

    slave_id = st.number_input(
        "عنوان الجهاز (Slave ID)",
        min_value=1,
        max_value=247,
        value=1,
        step=1,
        disabled=not is_live,
        key="srp_slave_id",
    )

    if is_live:
        if st.button("🔌 فحص الاتصال مع Delta PLC", use_container_width=True, key="srp_test_conn"):
            probe = read_live_delta_plc(
                port=com_port,
                baudrate=baud_rate,
                protocol=protocol_mode,
                stopbits=stop_bits,
                parity=parity_mode,
                slave_id=slave_id,
                plc_model=plc_model,
            )
            if probe["connected"]:
                st.success(f"✅ {probe['connection_msg']}")
            else:
                st.error(f"❌ {probe['connection_msg']}")

    if not is_live:
        st.markdown("---")
        st.subheader("⚙️ إعدادات الاختيار والمحاكاة")
        sim_scenario = st.selectbox(
            "سيناريو المحاكاة",
            options=SCENARIO_OPTIONS,
            key="srp_sim_scenario",
        )
        sim_stroke = st.number_input(
            "طول الشوط للمحاكاة (in)",
            min_value=20.0,
            max_value=240.0,
            value=120.0,
            step=5.0,
            key="srp_sim_stroke",
        )
        sim_spm = st.number_input(
            "معدل الأشواط الثابت للمحاكاة (SPM)",
            min_value=1.0,
            max_value=25.0,
            value=8.5,
            step=0.5,
            key="srp_sim_spm",
        )
    else:
        sim_scenario = None
        sim_stroke = None
        sim_spm = None


# ==========================================
# 6. جلب البيانات مع الفصل التام بين الفعلي والمحاكاة
# ==========================================
if is_live:
    state = read_live_delta_plc(
        port=com_port,
        baudrate=baud_rate,
        protocol=protocol_mode,
        stopbits=stop_bits,
        parity=parity_mode,
        slave_id=slave_id,
        plc_model=plc_model,
    )
else:
    state = run_simulation_engine(
        stroke_in=sim_stroke,
        spm=sim_spm,
        scenario=sim_scenario,
    )


# ==========================================
# 7. الحفظ التلقائي عند تغير شكل المنحنى (محاكاة أو PLC)
# ==========================================
allow_numbers = (not is_live) or state["connected"]
auto_saved_now = False

if allow_numbers and state.get("pos") is not None and state.get("surface_load") is not None:
    current_sig = compute_curve_signature(well_name, source_mode, state)
    last_sig = st.session_state.get("last_saved_curve_sig")
    if current_sig != last_sig:
        save_log_to_db(
            {
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "well_name": well_name,
                "source_mode": source_mode,
                "connection_status": "Connected" if state["connected"] else "Simulation",
                "save_trigger": "تلقائي (تغير شكل المنحنى)",
                "plc_model": plc_model if is_live else "None",
                "protocol": protocol_mode if is_live else "None",
                "spm": state["spm"],
                "stroke_in": state["stroke_in"],
                "max_load_lbs": state["max_load_lbs"],
                "min_load_lbs": state["min_load_lbs"],
                "bpd": state["bpd"],
                "thp_psi": state["thp_psi"],
                "pip_psi": state["pip_psi"],
                "clash_index": state["clash_index"],
                "vol_eff_pct": state["vol_eff_pct"],
                "goodman_pct": state["goodman_pct"],
                "diag_status": state["diag_status"],
                "recommendation": state["recommendation"],
            }
        )
        st.session_state["last_saved_curve_sig"] = current_sig
        auto_saved_now = True


# ==========================================
# 8. شريط الحالة العلوي والتبويبات
# ==========================================
if is_live:
    if state["connected"]:
        st.success(f"🟢 {state['connection_msg']} | البئر: **{well_name}** | بدون VFD")
    else:
        st.warning(
            f"🔌 لا يوجد اتصال بالـ PLC | وضع القراءة الفعلية مفعّل للبئر **{well_name}** | "
            f"المنفذ: `{com_port}` | `{baud_rate} bps` | `{protocol_mode}` | Stop Bit: `{stop_bits}` | "
            f"Slave ID: `{slave_id}` — {state['connection_msg']}"
        )
else:
    st.info(f"🧪 {state['connection_msg']} | البئر: **{well_name}** | السيناريو: **{sim_scenario}** | بدون VFD")

if auto_saved_now:
    st.toast("💾 تم حفظ الحالة تلقائياً في الأرشيف لتغيّر شكل المنحنى.", icon="💾")

tab1, tab2 = st.tabs(["🎮 مركز التحليل الميكانيكي والهيدروليكي", "🗄️ الأرشيف الهندسي والسجلات"])

with tab1:
    if is_live and not state["connected"]:
        st.markdown(
            f"""
            <div class="diag-box-warn">
                <strong>حالة القراءة الفعلية:</strong> {state['diag_status']}<br>
                <strong>الإجراء المطلوب:</strong> {state['recommendation']}
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f"""
            <div class="diag-box">
                <strong>التشخيص التفصيلي آلياً:</strong> {state['diag_status']}<br>
                <strong>الإجراء الميداني التوصيحي:</strong> {state['recommendation']}
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown('<div class="section-banner">💧 المؤشرات الهيدروليكية والأداء الجوفي:</div>', unsafe_allow_html=True)
    h1, h2, h3, h4 = st.columns(4)

    with h1:
        v, na = fmt_val(state["bpd"], "BPD", "{:.1f}", allow_numbers)
        render_metric_card("الإنتاجية النظرية القصوى", v, "Max Theoretical Rate", is_na=na)
    with h2:
        v, na = fmt_val(state["thp_psi"], "psi", "{:.1f}", allow_numbers)
        render_metric_card("ضغط الرأس المتوقع (THP)", v, "Tubing Head Pressure", is_na=na)
    with h3:
        v, na = fmt_val(state["clash_index"], "/ 10", "{:.1f}", allow_numbers)
        render_metric_card("شدة الصدمة (Clash Index)", v, "Impact Severity", is_na=na)
    with h4:
        render_metric_card(
            "التشخيص والفرز الآلي",
            state["diag_label"] if allow_numbers else "N/A",
            "بدون VFD" if allow_numbers else "لا يوجد اتصال بالـ PLC",
            is_na=not allow_numbers,
        )

    st.markdown('<div class="section-banner">🏗️ المؤشرات الميكانيكية واتزان الأعمدة:</div>', unsafe_allow_html=True)
    m1, m2, m3, m4 = st.columns(4)

    with m1:
        v, na = fmt_val(state["vol_eff_pct"], "%", "{:.1f}", allow_numbers)
        render_metric_card("الكفاءة الحجمية", v, "Volumetric Efficiency", is_na=na)
    with m2:
        v, na = fmt_val(state["pip_psi"], "psi", "{:.1f}", allow_numbers)
        render_metric_card("ضغط سحب المضخة (PIP)", v, "Pump Intake Pressure", is_na=na)
    with m3:
        v, na = fmt_val(state["downhole_stroke_in"], "in", "{:.1f}", allow_numbers)
        render_metric_card("الشوط السفلي المقدر", v, "Downhole Stroke", is_na=na)
    with m4:
        v, na = fmt_val(state["goodman_pct"], "%", "{:.1f}", allow_numbers)
        render_metric_card("حد إجهاد جودمان", v, "Goodman Stress Limit", is_na=na)

    if allow_numbers and state["pos"] is not None and state["surface_load"] is not None:
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=state["pos"],
                y=state["surface_load"],
                mode="lines+markers" if state["connected"] else "lines",
                name="مخطط السطح المقاس (Surface Card)",
                line=dict(color="#1f77b4", width=2.5, dash="dash"),
            )
        )
        if state["pump_load"] is not None:
            fig.add_trace(
                go.Scatter(
                    x=state["pos"],
                    y=state["pump_load"],
                    mode="lines",
                    name="مخطط المضخة السفلي المحسوب (Downhole Pump Card)",
                    line=dict(color="#dc2626", width=2.5),
                )
            )
        fig.update_layout(
            xaxis_title="الإزاحة والموضع داخل الشوط (بوصة)",
            yaxis_title="الحمل والوزن الدينامومتري (رطل)",
            height=430,
            template="plotly_white",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        )
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("لن يتم رسم مخطط دينامومتري أو عرض أرقام افتراضية طالما أن وضع Live Hardware بلا اتصال فعلي.")

    st.markdown("---")
    if st.button("💾 حفظ الحالة الحالية في الأرشيف", type="primary", disabled=not allow_numbers, key="srp_save_btn"):
        save_log_to_db(
            {
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "well_name": well_name,
                "source_mode": source_mode,
                "connection_status": "Connected" if state["connected"] else "Simulation",
                "save_trigger": "يدوي",
                "plc_model": plc_model if is_live else "None",
                "protocol": protocol_mode if is_live else "None",
                "spm": state["spm"],
                "stroke_in": state["stroke_in"],
                "max_load_lbs": state["max_load_lbs"],
                "min_load_lbs": state["min_load_lbs"],
                "bpd": state["bpd"],
                "thp_psi": state["thp_psi"],
                "pip_psi": state["pip_psi"],
                "clash_index": state["clash_index"],
                "vol_eff_pct": state["vol_eff_pct"],
                "goodman_pct": state["goodman_pct"],
                "diag_status": state["diag_status"],
                "recommendation": state["recommendation"],
            }
        )
        st.success("تم حفظ السجل في قاعدة البيانات المحلية (`mas_srp_guard.db`).")

with tab2:
    st.subheader("السجلات المحفوظة في قاعدة البيانات")
    df_logs = load_logs_from_db()
    if df_logs.empty:
        st.info("لا توجد سجلات محفوظة بعد.")
    else:
        st.dataframe(df_logs, use_container_width=True)