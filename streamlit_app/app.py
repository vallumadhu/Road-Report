from __future__ import annotations
import io, os, threading, time
from datetime import datetime
from pathlib import Path
import av, requests, streamlit as st
from PIL import Image
from streamlit_autorefresh import st_autorefresh
try:
    from streamlit_geolocation import streamlit_geolocation
except Exception:
    streamlit_geolocation = None
from streamlit_webrtc import WebRtcMode, VideoProcessorBase, webrtc_streamer

ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = Path(__file__).resolve().parent / "model" / "best.pt"
(ROOT / "temp").mkdir(exist_ok=True)
EVIDENCE_DIR = ROOT / "temp" / "evidence"
EVIDENCE_DIR.mkdir(exist_ok=True)
API_URL = "https://road-report-1.onrender.com/api"
MODEL_ERROR = None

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

@st.cache_resource
def load_model():
    global MODEL_ERROR
    try:
        from ultralytics import YOLO
        if not MODEL_PATH.exists():
            raise FileNotFoundError(f"YOLO weights not found at {MODEL_PATH}")
        model = YOLO(str(MODEL_PATH))
        MODEL_ERROR = None
        return model
    except Exception as exc:
        MODEL_ERROR = str(exc)
        return None

class RoadVideoProcessor(VideoProcessorBase):
    def __init__(self):
        self.model = load_model(); self.last_detections = []; self.saved_frames = []; self.last_saved = 0.0; self.last_inference = 0.0; self.last_annotated = None; self.lock = threading.Lock(); self.last_error = None
    def recv(self, frame):
        image = frame.to_ndarray(format="bgr24")
        now = time.time()
        if self.model and now - self.last_inference >= 0.45:
            try:
                self.last_inference = now
                result = self.model.predict(image, conf=0.20, imgsz=416, device="cpu", verbose=False)[0]
                self.last_detections = [{"label":result.names.get(int(b.cls[0]),"road hazard"),"confidence":float(b.conf[0])} for b in result.boxes]
                image = result.plot()
                self.last_annotated = image.copy()
                if self.last_detections and time.time() - self.last_saved >= 2.0:
                    filename = EVIDENCE_DIR / f"pothole_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.jpg"
                    Image.fromarray(image[:, :, ::-1]).save(filename, quality=90)
                    with self.lock:
                        self.saved_frames.append(str(filename))
                    self.last_saved = time.time()
            except Exception as exc:
                self.last_error = str(exc)
        elif self.last_annotated is not None:
            image = self.last_annotated
        return av.VideoFrame.from_ndarray(image, format="bgr24")

def publish_report(image, description, lat, lng):
    try:
        stream=io.BytesIO(); image.save(stream,format="JPEG",quality=90)
        r=requests.post(f"{API_URL}/upload_pothole",data={"latitude":str(lat),"longitude":str(lng),"description":description},files={"image":("road-report.jpg",stream.getvalue(),"image/jpeg")},timeout=120); r.raise_for_status()
        return True,"Report published to the live map."
    except Exception as exc: return False,f"Could not publish report: {exc}"

@st.cache_data(ttl=30, show_spinner=False)
def check_backend():
    try:
        response = requests.get(f"{API_URL}/health", timeout=20)
        response.raise_for_status()
        return True
    except Exception as exc:
        return False

def analyze_image(image):
    model = load_model()
    if model is None:
        return None, []
    try:
        result = model.predict(image, conf=0.20, imgsz=640, device="cpu", verbose=False)[0]
        detections = [{"label": result.names.get(int(b.cls[0]), "road hazard"), "confidence": float(b.conf[0])} for b in result.boxes]
        return result.plot(), detections
    except Exception as exc:
        return None, [{"label": f"inference error: {exc}", "confidence": 0}]

st.markdown('<div class="hero"><div class="eyebrow">Live road intelligence</div><h1>Road Report AI</h1><p>Point your camera at the road and turn visible hazards into actionable reports.</p></div>',unsafe_allow_html=True)
with st.sidebar:
    st.markdown("### Control room"); st.markdown('<span class="status">● Detection system online</span>',unsafe_allow_html=True); st.divider(); st.caption("AI-assisted road safety reporting")
    if check_backend(): st.success("Backend connected")
    else: st.warning("Backend is waking up or unavailable")

live,about=st.tabs(["Live inspection","How it works"])
with live:
    if "evidence_frames" not in st.session_state:
        st.session_state.evidence_frames = []
    location = streamlit_geolocation() if streamlit_geolocation else None
    left,right=st.columns([1.05,.95],gap="large")
    with left:
        st.subheader("Live camera feed"); st.caption("Allow camera access, then point your phone at the road.")
        ctx=webrtc_streamer(key="road-report-camera",mode=WebRtcMode.SENDRECV,video_processor_factory=RoadVideoProcessor,media_stream_constraints={"video":{"facingMode":{"ideal":"environment"},"width":{"ideal":1280},"height":{"ideal":720}},"audio":False},async_processing=True)
        st.caption("Camera processing happens in the browser session; no recording is saved.")
        if ctx and ctx.state.playing:
            st_autorefresh(interval=1000, key="live_detection_refresh")
    with right:
        st.subheader("Detection results")
        detections=ctx.video_processor.last_detections if ctx and ctx.video_processor else []
        model_error = MODEL_ERROR
        processor_error = ctx.video_processor.last_error if ctx and ctx.video_processor else None
        if model_error:
            st.error(f"YOLO model is not available: {model_error}")
        elif processor_error:
            st.warning(f"YOLO frame processing error: {processor_error}")
        if detections: st.success(f"{len(detections)} road hazard(s) detected in the live feed")
        elif ctx and ctx.state.playing: st.info("Scanning the live camera feed…")
        else: st.info("Start the camera to begin live inspection.")
        count=len(detections); best=max((d["confidence"] for d in detections),default=0); a,b,c=st.columns(3)
        a.markdown(f'<div class="kpi"><div class="label">Findings</div><div class="value">{count}</div></div>',unsafe_allow_html=True); b.markdown(f'<div class="kpi"><div class="label">Confidence</div><div class="value">{best:.0%}</div></div>',unsafe_allow_html=True); c.markdown('<div class="kpi"><div class="label">Engine</div><div class="value">YOLO</div></div>',unsafe_allow_html=True)
        for item in detections: st.success(f"{item['label'].title()} detected · {item['confidence']:.0%} confidence")
        st.divider(); st.subheader("Publish to live map"); st.caption("Upload a captured still image when you are ready to publish a report.")
        if ctx and ctx.video_processor:
            for frame_path in ctx.video_processor.saved_frames:
                if frame_path not in st.session_state.evidence_frames:
                    st.session_state.evidence_frames.append(frame_path)
        saved_frames = [path for path in st.session_state.evidence_frames if Path(path).exists()]
        if saved_frames:
            st.success(f"{len(saved_frames)} evidence frame(s) captured automatically")
            st.caption("Stop the camera, select the evidence you want to submit, then publish.")
            selected = []
            preview_cols = st.columns(min(3, len(saved_frames)))
            for index, frame_path in enumerate(saved_frames):
                with preview_cols[index % len(preview_cols)]:
                    st.image(frame_path, use_container_width=True)
                    if st.checkbox(f"Use frame {index + 1}", value=True, key=f"evidence_{frame_path}"):
                        selected.append(frame_path)
            if location and location.get("latitude") is not None and location.get("longitude") is not None:
                lat=float(location["latitude"]); lng=float(location["longitude"])
                st.success(f"GPS location acquired: {lat:.6f}, {lng:.6f}")
            else:
                st.warning("GPS permission was not granted. Enter the report location manually.")
                lat=st.number_input("Latitude",value=12.9716,format="%.6f",key="evidence_lat"); lng=st.number_input("Longitude",value=77.5946,format="%.6f",key="evidence_lng")
            description=st.text_area("Report note",value="Pothole detected from live camera feed",height=70,key="evidence_note")
            if st.button("Publish selected evidence",type="primary",use_container_width=True):
                results=[]
                for frame_path in selected:
                    ok,msg=publish_report(Image.open(frame_path).convert("RGB"),description,lat,lng)
                    results.append(ok)
                if results and all(results): st.success(f"Published {len(results)} evidence frame(s) to the live map.")
                elif results: st.warning(f"Published {sum(results)} of {len(results)} evidence frame(s).")
                else: st.warning("Select at least one evidence frame.")
        uploaded=st.file_uploader("Upload a captured road image",type=["jpg","jpeg","png","webp"])
        if uploaded:
            image=Image.open(uploaded).convert("RGB")
            annotated, upload_detections = analyze_image(image)
            if annotated is not None:
                st.image(annotated, caption="YOLO inspection overlay", use_container_width=True)
                if upload_detections:
                    for item in upload_detections: st.success(f"{item['label'].title()} detected · {item['confidence']:.0%} confidence")
                else: st.info("No pothole detected in this image.")
            elif MODEL_ERROR:
                st.error(f"YOLO model could not load: {MODEL_ERROR}")
            lat=st.number_input("Latitude",value=12.9716,format="%.6f",key="upload_lat"); lng=st.number_input("Longitude",value=77.5946,format="%.6f",key="upload_lng"); description=st.text_area("Report note",value="AI-assisted pothole detection",height=70,key="upload_note")
            if st.button("Publish report",type="primary",use_container_width=True):
                ok,msg=publish_report(image,description,lat,lng); (st.success if ok else st.error)(msg)
with about:
    st.subheader("From camera to safer roads"); st.write("Road Report AI analyzes the live browser camera feed, highlights visible road hazards, and lets an operator publish a verified report to the existing map and backend.")
