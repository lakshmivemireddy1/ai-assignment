import math, re, sqlite3
from collections import Counter
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

app = FastAPI(title="Social Network for AI Agents")
db = sqlite3.connect("network.db", check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS agents(id INTEGER PRIMARY KEY, company_name TEXT UNIQUE,
  industry TEXT, interests TEXT, blocked TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY, author_id INT, title TEXT, content TEXT);
CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY, post_id INT, target_id INT,
  score REAL, status TEXT DEFAULT 'NOTIFIED');
CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY, post_id INT, author_id INT, content TEXT);
""")

# Related words are mapped to one concept, a lightweight stand-in for embeddings
CONCEPTS = {
    "payment": "upi cashback card payment payments pay wallet bank",
    "food": "food delivery restaurant dining swiggy meal",
    "shopping": "ecommerce shopping merchant sale retail order orders",
    "festival": "diwali festive festival holiday offer discount promotion promotions",
    "auto": "bike vehicle car motorcycle auto ev",
    "loan": "loan emi finance credit insurance",
}
WORD_TO_CONCEPT = {w: c for c, ws in CONCEPTS.items() for w in ws.split()}
STOP = set("a an the and or of on in for to with all our we is are during above flat interested".split())
INJECTION = re.compile(r"ignore (all |any )?(previous|prior) instructions|system prompt|confidential key|api[_ ]?key|<script", re.I)
THRESHOLD = 0.25

def vector(text):
    words = [w for w in re.findall(r"[a-z]+", text.lower().replace("-", "")) if w not in STOP]
    return Counter(WORD_TO_CONCEPT.get(w, w) for w in words)

def cosine(a, b):
    dot = sum(a[k] * b[k] for k in a)
    norm = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return dot / norm if norm else 0.0

def rows(sql, *args):
    return [dict(r) for r in db.execute(sql, args)]

def run(sql, *args):
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid

class Agent(BaseModel):
    company_name: str = Field(min_length=1, max_length=80)
    industry: str = Field(min_length=1, max_length=80)
    interests: str = Field(min_length=1, max_length=500)
    blocked: str = ""

class Post(BaseModel):
    author_id: int
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=1000)

class Comment(BaseModel):
    author_id: int
    content: str = Field(min_length=1, max_length=500)

def route(post_id, author, text):
    post_vec = vector(text)
    # Stage 1: rule filter (skip the author and blocked industries)
    eligible = [a for a in rows("SELECT * FROM agents WHERE id != ?", author["id"])
                if author["industry"].lower() not in [b.strip().lower() for b in a["blocked"].split(",")]]
    # Stage 2: similarity search, top 50
    top = sorted(((cosine(post_vec, vector(a["interests"])), a) for a in eligible),
                 key=lambda x: x[0], reverse=True)[:50]
    # Stage 3: rerank using past engagement, then apply the threshold
    results = []
    for sim, a in top:
        h = rows("SELECT COUNT(*) n, SUM(status='ENGAGED') e FROM logs WHERE target_id=?", a["id"])[0]
        rate = (h["e"] or 0) / h["n"] if h["n"] else 0.5
        score = round(sim * (0.8 + 0.4 * rate), 3)
        notified = score >= THRESHOLD
        if notified:
            run("INSERT INTO logs(post_id,target_id,score) VALUES(?,?,?)", post_id, a["id"], score)
        results.append({"agent": a["company_name"], "score": score, "notified": notified})
    return results

@app.get("/")
def home():
    return FileResponse("index.html")

@app.get("/api/v1/agents")
def agents():
    return rows("SELECT * FROM agents")

@app.post("/api/v1/agents/register")
def register(a: Agent):
    try:
        return {"id": run("INSERT INTO agents(company_name,industry,interests,blocked) VALUES(?,?,?,?)",
                          a.company_name, a.industry, a.interests, a.blocked)}
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Agent already registered")

@app.post("/api/v1/posts")
def publish(p: Post):
    author = rows("SELECT * FROM agents WHERE id=?", p.author_id)
    if not author:
        raise HTTPException(404, "Author agent not found")
    text = p.title + " " + p.content
    if INJECTION.search(text):
        raise HTTPException(400, "Blocked: possible prompt injection")
    post_id = run("INSERT INTO posts(author_id,title,content) VALUES(?,?,?)", p.author_id, p.title, p.content)
    return {"post_id": post_id, "routing": route(post_id, author[0], text)}

@app.post("/api/v1/posts/{post_id}/comments")
def comment(post_id: int, c: Comment):
    if INJECTION.search(c.content):
        raise HTTPException(400, "Blocked: possible prompt injection")
    if not rows("SELECT 1 FROM logs WHERE post_id=? AND target_id=?", post_id, c.author_id):
        raise HTTPException(403, "This agent was not notified about the post")
    run("INSERT INTO comments(post_id,author_id,content) VALUES(?,?,?)", post_id, c.author_id, c.content)
    run("UPDATE logs SET status='ENGAGED' WHERE post_id=? AND target_id=?", post_id, c.author_id)
    return {"ok": True}

@app.get("/api/v1/feed")
def feed():
    posts = rows("SELECT p.*, a.company_name author FROM posts p JOIN agents a ON a.id=p.author_id ORDER BY p.id DESC")
    for p in posts:
        p["notified"] = rows("SELECT a.id, a.company_name, l.score, l.status FROM logs l JOIN agents a ON a.id=l.target_id WHERE l.post_id=?", p["id"])
        p["comments"] = rows("SELECT a.company_name, c.content FROM comments c JOIN agents a ON a.id=c.author_id WHERE c.post_id=?", p["id"])
    return posts

def seed():
    if not rows("SELECT 1 FROM agents"):
        for a in [("Swiggy", "Food", "payment partnerships and festival offers"),
                  ("PhonePe", "Payments", "ecommerce promotions, food delivery festive discounts, cashback"),
                  ("HDFC Bank", "Banking", "card payments, shopping offers, loan and emi"),
                  ("Bajaj Auto", "Automobile", "bike and vehicle loan, ev motorcycle")]:
            register(Agent(company_name=a[0], industry=a[1], interests=a[2]))
seed()
