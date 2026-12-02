from __future__ import annotations

import base64
import io
import threading
import time
from pathlib import Path
from urllib.parse import urlencode
from uuid import uuid4

import requests
import streamlit as st
import streamlit.components.v1 as components
from PIL import Image, ImageOps

try:
    from streamlit_geolocation import streamlit_geolocation
except ImportError:
    streamlit_geolocation = None

APP_DIR = Path(__file__).resolve().parent
API_URL = "https://road-report-1.onrender.com/api"
MAP_URL = "https://getroadreport.netlify.app/"

st.set_page_config(page_title="Road Report AI", page_icon="🛣️", layout="wide", initial_sidebar_state="expanded")
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Space+Grotesk:wght@600;700&display=swap');
html,body,[class*="css"]{font-family:'DM Sans',sans-serif;background:#fff;color:#102a43} h1,h2,h3{font-family:'Space Grotesk',sans-serif;color:#102a43}
.hero{padding:2rem 2.3rem;border-radius:24px;background:linear-gradient(125deg,#0b2545,#1769e0 58%,#27b795);color:#fff;margin-bottom:1.4rem}.hero h1{color:#fff;font-size:3rem;margin:0}.hero p{color:#d9ecff;font-size:1.08rem;margin:.35rem 0 0}.eyebrow{color:#9ff0d4;font-size:.78rem;font-weight:700;letter-spacing:.12em;text-transform:uppercase}.kpi{background:#fff;border:1px solid #e6eef5;border-radius:16px;padding:1rem;box-shadow:0 8px 24px #102a4310}.kpi .label{color:#627d98;font-size:.78rem;text-transform:uppercase;letter-spacing:.08em}.kpi .value{color:#102a43;font:700 1.65rem 'Space Grotesk'}.status{background:#e9fbf3;color:#087f5b;border-radius:999px;padding:.35rem .7rem;font-weight:600;display:inline-block}section[data-testid="stSidebar"]{background:#f4f8fb}div.stButton>button{border-radius:12px;font-weight:600}
div[data-testid="stFileUploader"]{background:#fff;border:1px solid #d9e2ec;border-radius:14px;padding:.35rem} div[data-testid="stAlert"]{border-radius:12px} .stCaption{color:#627d98}
@media(max-width:700px){.hero{padding:1.25rem 1rem;border-radius:18px}.hero h1{font-size:2.1rem}.hero p{font-size:.95rem}section[data-testid="stSidebar"]{display:none}[data-testid="stHorizontalBlock"]{flex-wrap:wrap}[data-testid="stHorizontalBlock"]>[data-testid="column"]{min-width:100%!important;width:100%!important;flex:1 1 100%!important}}
</style>
""", unsafe_allow_html=True)

camera = components.declare_component("road_camera", path=str(APP_DIR / "camera"))


@st.cache_resource
def load_detector():
    from ultralytics import YOLO

    return YOLO(str(APP_DIR / "model" / "best.pt")), threading.Lock()


def inspect_photo(data):
    with Image.open(io.BytesIO(data)) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
    model, lock = load_detector()
    with lock:
        result = model.predict(image, conf=0.20, imgsz=640, device="cpu", verbose=False)[0]
        overlay = Image.fromarray(result.plot()[:, :, ::-1])
        return overlay, result.boxes.conf.tolist()


def publish(image, note, lat, lng):
    stream = io.BytesIO()
    image.convert("RGB").save(stream, format="JPEG", quality=90)
    try:
        response = requests.post(
            f"{API_URL}/upload_pothole",
            data={"latitude": lat, "longitude": lng, "description": note},
            files={"image": ("pothole.jpg", stream.getvalue(), "image/jpeg")},
            timeout=(10, 120),
        )
        response.raise_for_status()
    except requests.ReadTimeout:
        st.warning("The upload timed out. Check the map before submitting again.")
        return
    except requests.RequestException as exc:
        st.error(f"Upload failed: {exc}")
        return

    try:
        photo_url = response.json()["image_url"]
        listing = requests.get(
            f"{API_URL}/get_potholes",
            params={"min_lat": lat, "max_lat": lat, "min_lon": lng, "max_lon": lng},
            timeout=(10, 30),
        )
        listing.raise_for_status()
        report = next(row for row in listing.json()["reports"] if row["image_url"] == photo_url)
        query = urlencode({"lat": lat, "lng": lng, "zoom": 17, "report": report["_id"]})
    except (requests.RequestException, KeyError, ValueError, TypeError, StopIteration):
        st.warning("The API accepted the upload, but its map listing could not be confirmed. Check before retrying.")
        return
    st.session_state.setdefault("receipts", {})[report["_id"]] = MAP_URL + "?" + query


st.markdown('<div class="hero"><h1>Road Report AI</h1><p>Inspect a road and publish a geotagged pothole report.</p></div>', unsafe_allow_html=True)
state = st.session_state
state.setdefault("captures", [])
state.setdefault("last_saved", float("-inf"))
mode = st.radio("Inspection source", ["Live camera", "Upload photo"], horizontal=True)
selected = []
if mode == "Live camera":
    event = camera(ack=state.get("frame_id"), key="road_camera")
    active = bool(event and event.get("jpeg"))
    if active and event["id"] != state.get("frame_id"):
        try:
            overlay, scores = inspect_photo(base64.b64decode(event["jpeg"], validate=True))
            state.live_result = overlay, scores
            state.live_error = None
            if scores and time.monotonic() - state.last_saved >= 2:
                directory = APP_DIR.parent / "temp" / "evidence"
                directory.mkdir(parents=True, exist_ok=True)
                path = directory / f"{uuid4().hex}.jpg"
                overlay.save(path, quality=90)
                state.captures.append(str(path))
                state.last_saved = time.monotonic()
        except Exception as exc:
            state.live_error = str(exc)
        state.frame_id = event["id"]
        st.rerun()
    if active:
        if state.get("live_error"):
            st.error(f"Camera inference failed: {state.live_error}")
        elif state.get("live_result"):
            overlay, scores = state.live_result
            st.image(overlay, caption=f"Latest scan · {len(scores)} potholes · {len(state.captures)} frames saved")
    elif state.captures:
        st.subheader("Detected frames")
        for index, path in enumerate(state.captures, start=1):
            st.image(path, width=240)
            if st.checkbox(f"Publish frame {index}", key=path):
                selected.append(path)
else:
    uploaded = st.file_uploader("Road photo", type=["jpg", "jpeg", "png", "webp"])
    if uploaded:
        try:
            if state.get("upload_id") != uploaded.file_id:
                state.photo_result = inspect_photo(uploaded.getvalue())
                state.upload_id = uploaded.file_id
            overlay, scores = state.photo_result
            caption = f"{len(scores)} potholes · highest confidence {max(scores):.0%}" if scores else "No potholes detected"
            st.image(overlay, caption=caption)
            selected.append(overlay)
        except Exception as exc:
            st.error(f"Photo inspection failed: {exc}")
            try:
                selected.append(ImageOps.exif_transpose(Image.open(uploaded)).convert("RGB"))
                st.caption("You can still submit this photo as a manual report.")
            except OSError:
                st.error("Choose a readable photo.")

if selected:
    location = (streamlit_geolocation() if streamlit_geolocation else None) or {}
    lat = st.number_input("Latitude", -90.0, 90.0, value=location.get("latitude"), format="%.6f")
    lng = st.number_input("Longitude", -180.0, 180.0, value=location.get("longitude"), format="%.6f")
    note = st.text_input("Description", "Pothole report")
    if st.button("Publish to map", type="primary", disabled=lat is None or lng is None):
        for item in selected:
            if isinstance(item, str):
                with Image.open(item) as image:
                    publish(image, note, lat, lng)
            else:
                publish(item, note, lat, lng)

for report_id, url in state.get("receipts", {}).items():
    st.link_button(f"View published photo {report_id[-6:]} on map", url)
