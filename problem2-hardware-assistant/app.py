import json, os, platform, shutil, subprocess
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

app = FastAPI(title="Linux Hardware Q&A Assistant")

# Allow-list: only these fixed commands can run. User text is never put in a command.
TOOLS = {
    "cpu": ["lscpu"],
    "disk": ["lsblk", "-d", "-J", "-o", "NAME,SIZE,TYPE,MODEL,ROTA"],
    "memory": ["free", "-h"],
    "gpu": ["lspci"],
    "slots": ["sudo", "-n", "dmidecode", "-t", "memory"],
}
KEYWORDS = {
    "slots": ["upgrade", "slot", "maximum ram", "max ram"],
    "memory": ["ram", "memory"],
    "cpu": ["cpu", "processor", "core", "thread"],
    "disk": ["disk", "storage", "ssd", "hdd", "drive"],
    "gpu": ["gpu", "graphics", "video card"],
}
SAMPLE = {
    "cpu": "Model name: Sample Intel Core i5\nCPU(s): 8\nArchitecture: x86_64",
    "disk": '{"blockdevices":[{"name":"sda","size":"512G","type":"disk","model":"Sample SSD","rota":false}]}',
    "memory": "       total  used  free\nMem:   16Gi   6Gi   10Gi",
    "gpu": "00:02.0 VGA compatible controller: Sample Intel Graphics",
    "slots": "Maximum Capacity: 32 GB\nSize: 16 GB\nSize: No Module Installed",
}
DEMO = os.getenv("DEMO") == "1" or platform.system() != "Linux"

def run(tool):
    if DEMO:
        return SAMPLE[tool]
    cmd = TOOLS[tool]
    if not shutil.which(cmd[0]):
        return None
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=5, shell=False)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None

def answer(tool, out):
    if tool == "memory" and out is None and Path("/proc/meminfo").exists():
        out = Path("/proc/meminfo").read_text().splitlines()[0]
    if out is None:
        return "I cannot determine this from system data (tool missing or no permission)."
    lines = [l.strip() for l in out.splitlines()]
    if tool == "cpu":
        keep = ("Model name", "CPU(s):", "Architecture", "Thread(s)", "Core(s)")
        return "\n".join(l for l in lines if l.startswith(keep))
    if tool == "disk":
        return "\n".join(f"{d['name']}: {d['size']} {d.get('model') or ''} ({'HDD' if d['rota'] in (True, '1') else 'SSD / non-rotating'})"
                         for d in json.loads(out)["blockdevices"] if d["type"] == "disk") or "No disks reported."
    if tool == "gpu":
        return "\n".join(l for l in lines if "VGA" in l or "3D controller" in l) or "No GPU reported."
    if tool == "slots":
        cap = next((l for l in lines if l.startswith("Maximum Capacity")), "Maximum Capacity: unknown")
        sizes = [l for l in lines if l.startswith("Size:")]
        empty = sum("No Module" in s for s in sizes)
        return f"{cap}\nSlots: {len(sizes)}, empty: {empty}"
    return out.strip()

class Question(BaseModel):
    text: str = Field(max_length=300)
    last_tool: str = ""

@app.post("/ask")
def ask(q: Question):
    text = q.text.lower()
    words = set("".join(c if c.isalnum() else " " for c in text).split())
    tool = next((t for t, ks in KEYWORDS.items()
                 if any(k in text if " " in k else (k in words or k + "s" in words) for k in ks)), None)
    if not tool and q.last_tool in TOOLS and words & {"it", "that", "more", "again"}:
        tool = q.last_tool
    if not tool:
        return {"tool": "", "answer": "Ask me about CPU, RAM, upgrades, disk or GPU."}
    note = "[SAMPLE DATA]\n" if DEMO else ""
    return {"tool": tool, "answer": note + answer(tool, run(tool))}

@app.get("/", response_class=HTMLResponse)
def home():
    return """<meta name="viewport" content="width=device-width,initial-scale=1">
<body style="font-family:system-ui;max-width:600px;margin:auto;padding:16px">
<h2>Linux Hardware Q&amp;A Assistant</h2><pre id="log" style="white-space:pre-wrap"></pre>
<input id="q" placeholder="How much RAM do I have?" style="width:75%;padding:8px">
<button onclick="ask()" style="padding:8px">Ask</button>
<script>
let last='';
async function ask(){const t=q.value;if(!t)return;q.value='';
const r=await(await fetch('/ask',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:t,last_tool:last})})).json();
last=r.tool||last;log.textContent+='You: '+t+'\\n'+r.answer+'\\n\\n'}
q.onkeydown=e=>{if(e.key==='Enter')ask()}
</script>"""
