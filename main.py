import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from dotenv import load_dotenv
from fastapi import WebSocket, WebSocketDisconnect, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

SUPABASE_URL = "".join(os.getenv("SUPABASE_URL", "").split()).rstrip("/")
SUPABASE_ANON_KEY = "".join(os.getenv("SUPABASE_ANON_KEY", "").split())
SUPABASE_SERVICE_ROLE_KEY = "".join(os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").split())
GROQ_API_KEY = "".join(os.getenv("GROQ_API_KEY", "").split())
GEMINI_API_KEY = "".join(os.getenv("GEMINI_API_KEY", "").split())
CF_ACCOUNT_ID = "".join(os.getenv("CF_ACCOUNT_ID", "").split())
CF_API_TOKEN = "".join(os.getenv("CF_API_TOKEN", "").split())
RAZORPAY_KEY_ID = "".join(os.getenv("RAZORPAY_KEY_ID", "").split())
RAZORPAY_KEY_SECRET = "".join(os.getenv("RAZORPAY_KEY_SECRET", "").split())
STRIPE_SECRET_KEY = "".join(os.getenv("STRIPE_SECRET_KEY", "").split())

ADMIN_EMAIL = (os.getenv("SOLVYA_ADMIN_EMAIL") or "prathmeshchindhe2008@gmail.com").strip().lower()
ADMIN_PASS = (os.getenv("SOLVYA_ADMIN_PASS") or "solvya@123").strip()
ADMIN_SECRET = (os.getenv("SOLVYA_ADMIN_SECRET") or SUPABASE_SERVICE_ROLE_KEY or "solvyaone_secret_2026").encode()


import re as _re
_ABUSE_WORDS = {
    "fuck", "fucking", "fucker", "motherfucker", "mf", "bitch", "bastard", "asshole",
    "dick", "cock", "pussy", "whore", "slut", "cunt", "nigga", "nigger", "rape",
    "madarchod", "maderchod", "bhenchod", "behenchod", "bhosdike", "bhosdi", "bsdk",
    "chutiya", "chutiye", "chut", "choot", "gandu", "gaandu", "gaand", "gand",
    "harami", "haramkhor", "kamina", "kamine", "randi", "raand", "lauda", "loda",
    "lund", "suar", "kutta", "kutte", "kutti", "ullu", "mc", "bc",
}

def _find_abuse_word(text: str) -> str:
    if not text:
        return ""
    low = text.lower()
    tokens = _re.findall(r"[a-z0-9]+", low)
    for tok in tokens:
        if tok in _ABUSE_WORDS:
            return tok
    compact = _re.sub(r"[^a-z]", "", low)
    for w in ("madarchod", "bhenchod", "behenchod", "bhosdike", "chutiya", "motherfucker", "asshole", "randi", "haramkhor"):
        if w in compact:
            return w
    return ""

def _has_abuse(text: str) -> bool:
    return bool(_find_abuse_word(text))

async def _log_abuse(who: str, where: str, snippet: str):
    st = await _load_state()
    now_ms = int(time.time() * 1000)
    bad_w = _find_abuse_word(snippet) or "blocked_word"
    reps = list(st.get("reports") or [])
    reps.insert(0, {"t": f"🚫 Abuse blocked (@{who or 'user'} in {where}) · Word: \"{bad_w}\"", "u": who or "user", "w": bad_w, "where": where, "msg": snippet[:80], "ts": now_ms, "s": 0})
    st["reports"] = reps[:50]
    log = list(st.get("log") or [])
    log.insert(0, {"m": f"🚫 Abuse blocked from @{who or 'user'} ({where})", "t": now_ms})
    st["log"] = log[:40]
    await _save_state(st)

RESERVED_USERNAMES = {"admin", "solvyaone", "solvya", "support", "root", "official", "help"}
TEMP_EMAIL_DOMAINS = {
    "mailinator.com", "tempmail.com", "10minutemail.com", "guerrillamail.com",
    "yopmail.com", "throwawaymail.com", "trashmail.com", "fakeinbox.com",
    "getnada.com", "dispostable.com", "temp-mail.org", "mohmal.com",
}

app = FastAPI(title="SOLVYAONE")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

_MEM_USERS: Dict[str, Dict[str, Any]] = {}
_MEM_STATE: Dict[str, Any] = {
    "users": [],
    "groups": [
        {"id": "g1", "cat": 0, "name": "Engineering & Coding", "desc": "DSA, projects, placements & doubts", "priv": False, "code": "ENG2026A", "owner": "solvyaone", "members": ["solvyaone"], "reqs": [], "msgs": [], "events": [], "qs": []},
        {"id": "g4", "cat": 0, "name": "Medical & NEET Prep", "desc": "MBBS, Anatomy, NEET biology & notes", "priv": False, "code": "MED2026B", "owner": "solvyaone", "members": ["solvyaone"], "reqs": [], "msgs": [], "events": [], "qs": []},
        {"id": "g2", "cat": 1, "name": "Startup Circle", "desc": "Builders, founders & digital growth", "priv": False, "code": "STR2026C", "owner": "solvyaone", "members": ["solvyaone"], "reqs": [], "msgs": [], "events": [], "qs": []},
        {"id": "g3", "cat": 2, "name": "Design & AI Hub", "desc": "UI/UX, AI tools & creative ideas", "priv": False, "code": "AIH2026D", "owner": "solvyaone", "members": ["solvyaone"], "reqs": [], "msgs": [], "events": [], "qs": []},
        {"id": "g8", "cat": 2, "name": "Daily Digital Help", "desc": "UPI, Aadhaar, IRCTC & safety tips", "priv": False, "code": "HLP2026E", "owner": "solvyaone", "members": ["solvyaone"], "reqs": [], "msgs": [], "events": [], "qs": []},
    ],
    "posts": [],
    "reports": [],
    "ai": {"model": "Balanced", "temp": 50, "mod": 1, "sum": 1, "chat": 1},
    "plans": [{"n": "Free", "p": 0, "u": 1}, {"n": "Pro", "p": 9, "u": 0, "pop": 1}, {"n": "Team", "p": 29, "u": 0}],
    "ann": [],
    "draft": {"title": "Connect. Learn. Solve. Grow.", "tag": "SOLVYAONE", "body": "Communities, groups, instant connect & Solvya AI in one place."},
    "live": {"title": "Connect. Learn. Solve. Grow.", "tag": "SOLVYAONE", "body": "Communities, groups, instant connect & Solvya AI in one place.", "ann": [], "at": int(time.time() * 1000)},
    "sec": {"twofa": 1, "ip": 0, "lock": 1},
    "money": {"ads": True, "payments": False},
    "group_ui": {"show_old_groups": False, "snap_label": "⚡ Gang Chat"},
    "group_features": [
        {"id": "chat", "on": True, "title": "Chat", "desc": "Real-time chat with @username", "icon": "💬"},
        {"id": "voice", "on": True, "title": "Voice Call", "desc": "Group audio room (max 10)", "icon": "📞"},
        {"id": "video", "on": True, "title": "Video Call", "desc": "Group video session (max 10)", "icon": "📹"},
        {"id": "study", "on": True, "title": "Study Room", "desc": "Questions & notes", "icon": "📚"},
        {"id": "ai", "on": True, "title": "AI Assistant", "desc": "Solvya AI helper", "icon": "✨"},
        {"id": "events", "on": True, "title": "Events", "desc": "Schedules & meetups", "icon": "📅"},
    ],
    "tutorial": {
        "enabled": True,
        "default_lang": "en",
        "title": "How to Use SOLVYAONE",
        "subtitle": "Step-by-step guide in English & all Indian languages",
        "steps": [
            {"id": "qr", "on": True, "title": "Join Group via QR or Link"},
            {"id": "chat", "on": True, "title": "Group Chat & @username"},
            {"id": "voice_msg", "on": True, "title": "Record & Send Voice Note"},
            {"id": "voice_call", "on": True, "title": "Voice Call in Group"},
            {"id": "video_call", "on": True, "title": "Video Call in Group"},
            {"id": "owner", "on": True, "title": "Owner & Admin Controls"},
        ],
    },
    "log": [{"m": "SOLVYAONE backend live", "t": int(time.time() * 1000)}],
    "team": [],
    "spark": [0, 0, 0, 0, 0, 0, 1],
    "email_map": {},
    "user_emails": {},
    "banned_users": [],
    "alerts": [],
    "ntfy_topic": os.getenv("NTFY_TOPIC", ""),
}


def _sb_headers() -> Dict[str, str]:
    return {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }


def _is_temp_email(email: str) -> bool:
    if "@" not in email:
        return False
    return email.split("@", 1)[1].strip().lower() in TEMP_EMAIL_DOMAINS


def _sign_token(payload_str: str) -> str:
    sig = hmac.new(ADMIN_SECRET, payload_str.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{payload_str}.{sig}"


def _verify_token(tok: Optional[str]) -> Optional[str]:
    if not tok or "." not in tok:
        return None
    p, sig = tok.rsplit(".", 1)
    expected = hmac.new(ADMIN_SECRET, p.encode(), hashlib.sha256).hexdigest()[:32]
    if hmac.compare_digest(sig, expected):
        return p
    return None


async def _load_state() -> Dict[str, Any]:
    global _MEM_STATE
    if SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get(
                    f"{SUPABASE_URL}/rest/v1/site_settings?id=eq.1&select=data",
                    headers=_sb_headers(),
                )
                if r.status_code == 200 and r.json():
                    data = r.json()[0].get("data") or {}
                    merged = dict(_MEM_STATE)
                    merged.update(data)
                    if isinstance(data.get("groups"), list) and len(data["groups"]) <= 3 and not data.get("groups_v2"):
                        existing_ids = {x.get("id") for x in data["groups"]}
                        merged["groups"] = list(data["groups"]) + [g for g in _MEM_STATE["groups"] if g["id"] not in existing_ids]
                        merged["groups_v2"] = True
                    _MEM_STATE = merged
        except Exception:
            pass
    if not _MEM_STATE.get("groups_seeded"):
        _MEM_STATE["groups_seeded"] = True
        if not _MEM_STATE.get("groups"):
            _MEM_STATE["groups"] = [
                {"id": "g1", "cat": 0, "name": "Engineering & Coding", "desc": "DSA, projects, placements & doubts", "priv": False, "code": "ENG2026A", "owner": "solvyaone", "members": ["solvyaone"], "reqs": [], "msgs": [], "events": [], "qs": []},
                {"id": "g4", "cat": 0, "name": "Medical & NEET Prep", "desc": "MBBS, Anatomy, NEET biology & notes", "priv": False, "code": "MED2026B", "owner": "solvyaone", "members": ["solvyaone"], "reqs": [], "msgs": [], "events": [], "qs": []},
                {"id": "g2", "cat": 1, "name": "Startup Circle", "desc": "Builders, founders & digital growth", "priv": False, "code": "STR2026C", "owner": "solvyaone", "members": ["solvyaone"], "reqs": [], "msgs": [], "events": [], "qs": []},
                {"id": "g3", "cat": 2, "name": "Design & AI Hub", "desc": "UI/UX, AI tools & creative ideas", "priv": False, "code": "AIH2026D", "owner": "solvyaone", "members": ["solvyaone"], "reqs": [], "msgs": [], "events": [], "qs": []},
                {"id": "g8", "cat": 2, "name": "Daily Digital Help", "desc": "UPI, Aadhaar, IRCTC & safety tips", "priv": False, "code": "HLP2026E", "owner": "solvyaone", "members": ["solvyaone"], "reqs": [], "msgs": [], "events": [], "qs": []},
            ]
    return _MEM_STATE


async def _save_state(st: Dict[str, Any]) -> Dict[str, Any]:
    global _MEM_STATE
    _MEM_STATE = st
    if SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                await client.post(
                    f"{SUPABASE_URL}/rest/v1/site_settings?on_conflict=id",
                    headers=_sb_headers(),
                    json={"id": 1, "data": st},
                )
        except Exception:
            pass
    return st


async def _get_user(username: str) -> Optional[Dict[str, Any]]:
    un = username.strip().lower().lstrip("@")
    if not un:
        return None
    if un in _MEM_USERS:
        return _MEM_USERS[un]
    if SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get(
                    f"{SUPABASE_URL}/rest/v1/solvya_users?username=eq.{un}&select=*",
                    headers=_sb_headers(),
                )
                if r.status_code == 200 and r.json():
                    _MEM_USERS[un] = r.json()[0]
                    return _MEM_USERS[un]
        except Exception:
            pass
    return None


async def _upsert_user(username: str) -> Dict[str, Any]:
    un = username.strip().lower().lstrip("@")
    row = {
        "username": un,
        "password_hash": secrets.token_hex(12),
        "credits": 20000,
        "max_credits": 20000,
        "lock_until": 0,
        "refs": [],
        "referred_by": None,
    }
    _MEM_USERS[un] = row
    if SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                headers = _sb_headers()
                headers["Prefer"] = "resolution=merge-duplicates,return=representation"
                r = await client.post(
                    f"{SUPABASE_URL}/rest/v1/solvya_users?on_conflict=username",
                    headers=headers,
                    json=row,
                )
                if r.status_code in (200, 201) and r.json():
                    _MEM_USERS[un] = r.json()[0]
                    return _MEM_USERS[un]
        except Exception:
            pass
    return row


async def _list_users(st: Dict[str, Any]) -> List[Dict[str, Any]]:
    uem = st.get("user_emails") or {}
    banned = set(st.get("banned_users") or [])
    out: Dict[str, Dict[str, Any]] = {}
    for un in _MEM_USERS:
        out[un] = {"n": un, "e": uem.get(un, ""), "ban": 1 if un in banned else 0}
    if SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                r = await client.get(
                    f"{SUPABASE_URL}/rest/v1/solvya_users?select=username,created_at&order=created_at.desc",
                    headers=_sb_headers(),
                )
                if r.status_code == 200:
                    for row in (r.json() or []):
                        un = row["username"]
                        out[un] = {"n": un, "e": uem.get(un, ""), "ban": 1 if un in banned else 0}
        except Exception:
            pass
    return list(out.values())


# --- Static, SEO, Search Console & Android Assetlinks ---
@app.get("/")
async def serve_home():
    return FileResponse(str(STATIC_DIR / "index.html"), headers={"Cache-Control": "no-store, no-cache, must-revalidate"})


@app.get("/group-chat")
async def serve_group_chat():
    return FileResponse(str(STATIC_DIR / "group-chat.html"), headers={"Cache-Control": "no-store, no-cache, must-revalidate"})


@app.get("/group/{code}")
async def serve_group_link(code: str):
    return FileResponse(str(STATIC_DIR / "index.html"), headers={"Cache-Control": "no-store, no-cache, must-revalidate"})

@app.get("/admin")
async def serve_admin():
    return FileResponse(str(STATIC_DIR / "admin.html"), headers={"Cache-Control": "no-store, no-cache, must-revalidate"})


@app.get("/admin-manifest.json")
async def serve_admin_manifest():
    p = STATIC_DIR / "admin-manifest.json"
    if p.exists():
        return FileResponse(p, media_type="application/manifest+json")
    raise HTTPException(404)


@app.get("/manifest.json")
async def serve_manifest():
    return FileResponse(str(STATIC_DIR / "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
async def serve_sw():
    return FileResponse(str(STATIC_DIR / "sw.js"), media_type="application/javascript")


@app.get("/.well-known/assetlinks.json")
async def serve_assetlinks():
    p = STATIC_DIR / "assetlinks.json"
    if p.exists():
        return FileResponse(str(p), media_type="application/json")
    return Response("[]", media_type="application/json")


@app.get("/google56e3aa9d38dcb3eb.html")
async def google_verify():
    return Response("google-site-verification: google56e3aa9d38dcb3eb.html", media_type="text/html")


@app.get("/robots.txt")
async def robots_txt():
    return Response("User-agent: *\nAllow: /\nSitemap: https://solvyaone.online/sitemap.xml\n", media_type="text/plain")


@app.get("/sitemap.xml")
async def sitemap_xml():
    xml = '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://solvyaone.online/</loc><priority>1.0</priority></url></urlset>'
    return Response(xml, media_type="application/xml")


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "app": "SOLVYAONE",
        "supabase_configured": bool(SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY),
        "groq": bool(GROQ_API_KEY),
        "gemini": bool(GEMINI_API_KEY),
        "cloudflare": bool(CF_ACCOUNT_ID and CF_API_TOKEN),
    }


@app.get("/api/public")
async def get_public():
    st = await _load_state()
    return {
        "supabaseUrl": SUPABASE_URL,
        "supabaseAnonKey": SUPABASE_ANON_KEY,
        "live": st.get("live") or {},
        "ai": st.get("ai") or {},
        "money": st.get("money") or {"ads": True, "payments": False},
        "plans": st.get("plans") or [],
        "font": st.get("font") or "Inter",
        "groups": st.get("groups") or [],
        "group_ui": st.get("group_ui") or {"show_old_groups": False, "snap_label": "⚡ Gang Chat"},
        "group_features": st.get("group_features") or DEFAULT_STATE.get("group_features") or [],
        "tutorial": st.get("tutorial") or DEFAULT_STATE.get("tutorial") or {},
    }


# --- Auth & Username ---
@app.get("/api/auth/check-username")
async def check_username(username: str = ""):
    un = username.strip()
    if len(un) < 3:
        return {"ok": False, "reason": "Use at least 3 characters."}
    if len(un) > 20:
        return {"ok": False, "reason": "Maximum 20 characters."}
    if not all(c.isalnum() or c == "_" for c in un):
        return {"ok": False, "reason": "Only letters, numbers and underscore."}
    low = un.lower()
    if low in RESERVED_USERNAMES:
        return {"ok": False, "reason": "This username is reserved."}
    if await _get_user(low):
        return {"ok": False, "reason": "taken"}
    return {"ok": True}


@app.post("/api/auth/google")
async def auth_google(request: Request):
    body = await request.json()
    token = (body.get("access_token") or "").strip()
    if not token or not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise HTTPException(400, "Google auth token missing.")
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={"apikey": SUPABASE_ANON_KEY, "Authorization": f"Bearer {token}"},
        )
        if r.status_code != 200:
            raise HTTPException(401, "Google session invalid.")
        g_user = r.json()
    email = (g_user.get("email") or "").strip().lower()
    if not email or _is_temp_email(email):
        raise HTTPException(403, "Temporary emails are not allowed.")
    st = await _load_state()
    un = (st.get("email_map") or {}).get(email)
    if un:
        if un in (st.get("banned_users") or []):
            raise HTTPException(403, "This account is suspended by SOLVYAONE admin.")
        return {"email": email, "user": {"id": f"usr_{un}", "email": email, "username": un, "username_lower": un}}
    return {"email": email, "user": None}


_OTP_STORE: Dict[str, Dict[str, Any]] = {}


def _send_email_sync(to_email: str, subject: str, html_body: str, text_body: str) -> bool:
    import smtplib
    from email.message import EmailMessage
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_PASS", "").strip()
    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
    smtp_port = int(os.getenv("SMTP_PORT", "587") or 587)
    if not (smtp_user and smtp_pass):
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"SOLVYAONE <{smtp_user}>"
    msg["To"] = to_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP(smtp_host, smtp_port, timeout=12) as server:
        server.starttls()
        server.login(smtp_user, smtp_pass)
        server.send_message(msg)
    return True


@app.post("/api/auth/send-otp")
async def auth_send_otp(request: Request):
    body = await request.json()
    email = (body.get("email") or "").strip().lower()
    mode = (body.get("mode") or "signup").strip().lower()
    if not email or "@" not in email or _is_temp_email(email):
        raise HTTPException(400, "Enter a valid non-temporary email.")

    resend_key = os.getenv("RESEND_API_KEY", "").strip()
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_PASS", "").strip()

    if resend_key or (smtp_user and smtp_pass):
        code = f"{secrets.randbelow(900000) + 100000}"
        _OTP_STORE[email] = {"code": code, "exp": time.time() + 300, "mode": mode}
        subj = f"Your SOLVYAONE verification code: {code}"
        text_body = f"Your SOLVYAONE verification code is {code}. It expires in 5 minutes."
        html_body = (
            f"<div style='font-family:sans-serif;padding:20px;background:#f8fafc;border-radius:12px'>"
            f"<h2 style='margin:0 0 8px;color:#0f172a'>SOLVYAONE Verification</h2>"
            f"<p style='color:#475569;font-size:14px'>Use this 6-digit code to verify your email:</p>"
            f"<div style='font-size:28px;font-weight:800;letter-spacing:6px;color:#2563eb;padding:12px 0'>{code}</div>"
            f"<p style='color:#64748b;font-size:12px'>Expires in 5 minutes. If you didn't request this, ignore this email.</p>"
            f"</div>"
        )
        if resend_key:
            from_addr = os.getenv("RESEND_FROM_EMAIL", "SOLVYAONE <onboarding@resend.dev>").strip()
            async with httpx.AsyncClient(timeout=12.0) as client:
                r = await client.post(
                    "https://api.resend.com/emails",
                    headers={"Authorization": f"Bearer {resend_key}", "Content-Type": "application/json"},
                    json={"from": from_addr, "to": [email], "subject": subj, "html": html_body, "text": text_body},
                )
                if r.status_code not in (200, 201):
                    raise HTTPException(502, "Failed to send verification email via Resend.")
        else:
            import asyncio
            ok = await asyncio.to_thread(_send_email_sync, email, subj, html_body, text_body)
            if not ok:
                raise HTTPException(502, "Failed to send verification email via SMTP.")
        return {"ok": True, "provider": "direct", "message": "OTP sent to your email."}

    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise HTTPException(503, "Email OTP service not configured.")

    async with httpx.AsyncClient(timeout=12.0) as client:
        r = await client.post(
            f"{SUPABASE_URL}/auth/v1/otp",
            headers={"apikey": SUPABASE_ANON_KEY, "Content-Type": "application/json"},
            json={"email": email, "create_user": True},
        )
        if r.status_code not in (200, 201):
            try:
                err = r.json()
                msg = err.get("msg") or err.get("error_description") or err.get("message") or "Could not send OTP email."
            except Exception:
                msg = "Could not send OTP email."
            if r.status_code == 429 or "rate limit" in msg.lower():
                msg = "Email rate limit reached (Supabase allows 2/hr without SMTP). Add SMTP_USER & SMTP_PASS in Render."
            raise HTTPException(r.status_code if 400 <= r.status_code < 500 else 502, msg)
    return {"ok": True, "provider": "supabase", "message": "OTP sent to your email."}


@app.post("/api/auth/verify-otp")
async def auth_verify_otp(request: Request):
    body = await request.json()
    email = (body.get("email") or "").strip().lower()
    token = (body.get("token") or "").strip()
    if not email or not token or len(token) != 6 or not token.isdigit():
        raise HTTPException(400, "Enter the 6-digit verification code.")

    entry = _OTP_STORE.get(email)
    if entry:
        if time.time() > entry.get("exp", 0):
            _OTP_STORE.pop(email, None)
            raise HTTPException(400, "OTP expired. Tap Resend for a new code.")
        if token != entry.get("code"):
            raise HTTPException(401, "Invalid verification code.")
        _OTP_STORE.pop(email, None)
        return {"ok": True, "email": email}

    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        raise HTTPException(503, "Email OTP verification service not configured.")

    async with httpx.AsyncClient(timeout=12.0) as client:
        r = None
        for vtype in ("email", "signup", "magiclink"):
            r = await client.post(
                f"{SUPABASE_URL}/auth/v1/verify",
                headers={"apikey": SUPABASE_ANON_KEY, "Content-Type": "application/json"},
                json={"email": email, "token": token, "type": vtype},
            )
            if r.status_code == 200:
                break
        if r is None or r.status_code != 200:
            try:
                err = r.json()
                msg = err.get("msg") or err.get("error_description") or err.get("message") or "Invalid or expired OTP."
            except Exception:
                msg = "Invalid or expired OTP."
            raise HTTPException(401, msg)
        data = r.json()
    return {"ok": True, "email": email, "access_token": data.get("access_token", "")}


@app.post("/api/auth/session")
async def auth_session_lookup(request: Request):
    body = await request.json()
    email = (body.get("email") or "").strip().lower()
    if not email or "@" not in email or _is_temp_email(email):
        raise HTTPException(400, "Enter a valid non-temporary email.")
    st = await _load_state()
    un = (st.get("email_map") or {}).get(email)
    if un and un in (st.get("banned_users") or []):
        raise HTTPException(403, "This account is suspended by SOLVYAONE admin.")
    if un:
        return {"email": email, "user": {"id": f"usr_{un}", "email": email, "username": un, "username_lower": un}}
    return {"email": email, "user": None}


@app.post("/api/auth/claim")
async def auth_claim(request: Request):
    body = await request.json()
    email = (body.get("email") or "").strip().lower()
    raw_un = (body.get("username") or "").strip()
    if not email or "@" not in email or _is_temp_email(email):
        raise HTTPException(400, "Valid email required.")
    if len(raw_un) < 3 or len(raw_un) > 20 or not all(c.isalnum() or c == "_" for c in raw_un):
        raise HTTPException(400, "Invalid username format.")
    low = raw_un.lower()
    if low in RESERVED_USERNAMES:
        raise HTTPException(400, "This username is reserved.")
    st = await _load_state()
    emap = dict(st.get("email_map") or {})
    if email in emap:
        raise HTTPException(400, "This account already has a username.")
    if await _get_user(low):
        raise HTTPException(409, "Username Already Taken")

    await _upsert_user(low)
    emap[email] = low
    uemails = dict(st.get("user_emails") or {})
    uemails[low] = email
    st["email_map"] = emap
    st["user_emails"] = uemails
    log = list(st.get("log") or [])
    log.insert(0, {"m": f"New signup: @{raw_un}", "t": int(time.time() * 1000)})
    st["log"] = log[:40]
    spark = list(st.get("spark") or [0, 0, 0, 0, 0, 0, 0])
    spark[-1] = int(spark[-1]) + 1
    st["spark"] = spark
    await _save_state(st)
    return {"user": {"id": f"usr_{low}", "email": email, "username": raw_un, "username_lower": low}}


@app.get("/api/users/search")
async def search_users(q: str = ""):
    st = await _load_state()
    users = await _list_users(st)
    ql = q.strip().lstrip("@").lower()
    res = [{"username": u["n"], "username_lower": u["n"].lower()} for u in users if not u.get("ban") and (not ql or ql in u["n"].lower())]
    return {"users": res[:50]}


# --- Groups ---
@app.get("/api/groups")
async def get_groups():
    st = await _load_state()
    return {"groups": st.get("groups") or []}


@app.post("/api/groups")
async def create_or_update_group(request: Request):
    body = await request.json()
    st = await _load_state()
    groups = list(st.get("groups") or [])
    del_id = body.get("delete_id")
    if del_id:
        groups = [x for x in groups if x.get("id") != del_id]
        st["groups"] = groups
        await _save_state(st)
        return {"deleted": del_id, "groups": groups}
    g = body.get("group") or (body if body.get("id") and body.get("name") else None)
    if g and isinstance(g, dict) and g.get("id"):
        if _has_abuse(g.get("name", "")) or _has_abuse(g.get("desc", "")):
            raise HTTPException(400, "⚠️ Abusive words are not allowed in group name or description.")
        for m in (g.get("msgs") or [])[-3:]:
            if _has_abuse(m.get("t", "")):
                await _log_abuse(m.get("u", "user"), g.get("name", "Group"), m.get("t", ""))
                raise HTTPException(400, "⚠️ Abusive or inappropriate language is strictly blocked in group chats.")
        for q in (g.get("qs") or [])[:3]:
            if _has_abuse(q.get("t", "")):
                await _log_abuse(q.get("u", "user"), g.get("name", "Study Room"), q.get("t", ""))
                raise HTTPException(400, "⚠️ Abusive language is strictly blocked.")
        if g.get("owner"):
            g["owner"] = str(g["owner"]).strip().lower().lstrip("@")
        if isinstance(g.get("members"), list):
            seen_m = []
            for m in g["members"]:
                nm = str(m).strip().lower().lstrip("@")
                if nm and nm not in seen_m:
                    seen_m.append(nm)
            g["members"] = seen_m
        idx = next((i for i, x in enumerate(groups) if x.get("id") == g["id"]), None)
        if idx is not None:
            groups[idx] = g
        else:
            groups.append(g)
            log = list(st.get("log") or [])
            log.insert(0, {"m": f"New group: {g.get('name','')}", "t": int(time.time() * 1000)})
            st["log"] = log[:40]
        st["groups"] = groups
        await _save_state(st)
    return {"group": g, "groups": groups}


@app.post("/api/groups/join")
async def join_group_by_code(request: Request):
    body = await request.json()
    code = (body.get("code") or "").strip()
    gid = (body.get("group_id") or "").strip()
    un = (body.get("username") or "").strip().lower().lstrip("@")
    if not un or len(un) < 3:
        raise HTTPException(400, "Valid @username required.")
    st = await _load_state()
    if un in (st.get("banned_users") or []):
        raise HTTPException(403, "This account is suspended by SOLVYAONE admin.")
    groups = list(st.get("groups") or [])
    g = next((x for x in groups if (code and x.get("code") == code) or (gid and x.get("id") == gid)), None)
    if not g:
        raise HTTPException(404, "Invite link is invalid or expired.")
    members = []
    for m in (g.get("members") or []):
        nm = str(m).strip().lower().lstrip("@")
        if nm and nm not in members:
            members.append(nm)
    g["members"] = members
    if un in members:
        return {"status": "joined", "group": g}
    if g.get("priv") and body.get("from_scanner", True):
        reqs = list(g.get("reqs") or [])
        if un not in reqs:
            reqs.append(un)
        g["reqs"] = reqs
        st["groups"] = groups
        await _save_state(st)
        return {"status": "pending_approval", "group": g}
    members.append(un)
    g["members"] = members
    msgs = list(g.get("msgs") or [])
    if body.get("from_scanner", True):
        msgs.append({"u": "system", "t": f"@{un} joined via QR 👋", "ts": int(time.time() * 1000)})
    g["msgs"] = msgs[-100:]
    st["groups"] = groups
    await _save_state(st)
    return {"status": "joined", "group": g}


@app.post("/api/groups/regen")
async def regen_group_invite(request: Request):
    body = await request.json()
    gid = (body.get("group_id") or "").strip()
    un = (body.get("username") or "").strip().lower().lstrip("@")
    st = await _load_state()
    groups = list(st.get("groups") or [])
    g = next((x for x in groups if x.get("id") == gid), None)
    if not g:
        raise HTTPException(404, "Group not found.")
    if g.get("owner") != un and un != "admin":
        raise HTTPException(403, "Only group admin can regenerate invite link.")
    g["code"] = secrets.token_hex(4).upper()
    st["groups"] = groups
    await _save_state(st)
    return {"code": g["code"], "group": g}


# --- Real Multi-Model AI Chat ---
class ChatReq(BaseModel):
    question: str = ""
    history: List[Dict[str, Any]] = []
    username: Optional[str] = None
    attachments: List[Dict[str, Any]] = []


async def _call_ai(question: str, history: List[Dict[str, str]], temp_pct: int = 50, ai_cfg: Optional[Dict[str, Any]] = None, attachments: Optional[List[Dict[str, Any]]] = None) -> str:
    cfg = ai_cfg or {}
    custom_p = (cfg.get("prompt") or "").strip()
    rep_len = cfg.get("len") or "Medium"
    len_hint = {"Short": "Keep replies under 3 sentences.", "Medium": "Keep replies clear and concise.", "Detailed": "Provide thorough step-by-step explanations."}.get(rep_len, "")
    ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    utc_now = datetime.now(timezone.utc)
    now_str = ist_now.strftime("%A, %d %B %Y, %I:%M %p IST") + f" (UTC: {utc_now.strftime('%H:%M UTC')})"
    sys_msg = (
        (custom_p + " ") if custom_p else (
            "You are Solvya AI inside SOLVYAONE — a friendly, super clear AI assistant (like Claude). "
            "Always explain things in simple, everyday words that anyone can understand on the first read — avoid heavy jargon, long complicated paragraphs, or robotic filler. "
            "Lead with the direct answer first, use short active sentences, and use clean numbered steps or short bullet points when giving options or instructions. "
            "Match the user's exact language AND script: if they write in Hinglish (Hindi in Roman/English letters like 'muje help chahiye'), "
            "ALWAYS reply in natural, easy Hinglish (Roman script) — never switch to Devanagari Hindi unless they wrote in Devanagari. "
            "For casual greetings or short questions, reply warmly in 1-2 crisp sentences. "
            "When an image is attached, inspect it directly and explain clearly what is shown. "
            "For conceptual, educational, technical, or 'explain/how/why/deep' questions, explain in simple, easy-to-understand language with clear ## headings, **bold** key terms and important takeaway lines, bullet points, and real-world examples. "
            "When using Markdown tables, keep every cell as short plain text (NEVER put HTML tags like <ul> or <li> inside table cells). "
            "Whenever explaining a system, architecture, process, or when the user asks for a diagram/flowchart, include a clean ```mermaid code block (e.g. flowchart TD with quoted node labels like A[\"Step 1\"]) to visualize it clearly. "
        )
    ) + f"Current live date and time: {now_str}. Always use this exact live time/date when asked — never guess. Never use Arabic unless asked. {len_hint}"
    temp = max(0.1, min(1.0, temp_pct / 100.0))
    msgs = [{"role": "system", "content": sys_msg}]
    for h in history[-6:]:
        if h.get("r") in ("u", "a") and h.get("t") and h.get("t") not in ("__THINK__", "Thinking…", "Network error — please try again."):
            msgs.append({"role": "user" if h["r"] == "u" else "assistant", "content": h["t"][:1500]})
    atts = attachments or []
    img_atts = [a for a in atts if str(a.get("type", "")).startswith("image/") and str(a.get("data", "")).startswith("data:image/")]
    file_notes = []
    for a in atts:
        if not str(a.get("type", "")).startswith("image/"):
            nm = str(a.get("name") or "file")[:80]
            txt_sn = str(a.get("text") or "")[:3000]
            file_notes.append(f"[Attached file: {nm}]" + (f"\n{txt_sn}" if txt_sn else ""))
    q_full = (question[:2000] or ("Please analyze the attached file/image." if atts else ""))
    if file_notes:
        q_full = q_full + "\n\n" + "\n\n".join(file_notes)
    if img_atts:
        content_parts = [{"type": "text", "text": q_full}]
        for ia in img_atts[:2]:
            content_parts.append({"type": "image_url", "image_url": {"url": ia["data"]}})
        msgs.append({"role": "user", "content": content_parts})
    else:
        msgs.append({"role": "user", "content": q_full})
    errs = []

    if GROQ_API_KEY:
        g_hdrs = {
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (compatible; SolvyaOne/2.0)",
        }
        g_models = (
            ["meta-llama/llama-4-scout-17b-16e-instruct", "meta-llama/llama-4-maverick-17b-128e-instruct"]
            if img_atts else []
        ) + [
            "llama-3.3-70b-versatile",
            "meta-llama/llama-4-scout-17b-16e-instruct",
            "openai/gpt-oss-120b",
            "qwen/qwen3-32b",
            "llama-3.1-8b-instant",
            "openai/gpt-oss-20b",
        ]
        # Cached Groq model discovery (10 min TTL) so /api/chat never stalls
        global _GROQ_CACHED_MODELS, _GROQ_CACHED_AT
        if "_GROQ_CACHED_MODELS" not in globals():
            _GROQ_CACHED_MODELS, _GROQ_CACHED_AT = None, 0.0
        if not _GROQ_CACHED_MODELS or (time.time() - _GROQ_CACHED_AT > 600):
            try:
                async with httpx.AsyncClient(timeout=4.0) as client:
                    mr = await client.get("https://api.groq.com/openai/v1/models", headers=g_hdrs)
                    if mr.status_code == 200:
                        live_ids = [
                            m["id"] for m in (mr.json().get("data") or [])
                            if m.get("id") and not any(x in m["id"].lower() for x in ("whisper", "tts", "guard", "safeguard", "orpheus", "embed", "allam"))
                        ]
                        if live_ids:
                            _GROQ_CACHED_MODELS = live_ids
                            _GROQ_CACHED_AT = time.time()
            except Exception:
                pass
        if _GROQ_CACHED_MODELS:
            pref = [m for m in g_models if m in _GROQ_CACHED_MODELS]
            rest = [m for m in _GROQ_CACHED_MODELS if m not in pref]
            g_models = pref + rest
        for model in g_models[:3]:
            try:
                async with httpx.AsyncClient(timeout=9.0) as client:
                    r = await client.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers=g_hdrs,
                        json={"model": model, "messages": msgs, "temperature": temp, "max_tokens": 1800},
                    )
                    if r.status_code == 200:
                        txt = (r.json()["choices"][0]["message"]["content"] or "").strip()
                        if txt:
                            return txt
                    errs.append(f"Groq({model}) {r.status_code}: {r.text[:100]}")
            except Exception as ex:
                errs.append(f"Groq err: {ex}")
                continue

    if GEMINI_API_KEY:
        for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    r = await client.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_API_KEY}",
                        headers={"User-Agent": "Mozilla/5.0 (compatible; SolvyaOne/2.0)"},
                        json={
                            "systemInstruction": {"parts": [{"text": sys_msg}]},
                            "contents": [{"role": ("model" if x["role"] == "assistant" else "user"), "parts": [{"text": x["content"][:3000]}]} for x in msgs if x.get("role") != "system"] or [{"role": "user", "parts": [{"text": question[:3000]}]}],
                            "generationConfig": {"temperature": temp, "maxOutputTokens": 1800},
                        },
                    )
                    if r.status_code == 200:
                        cands = r.json().get("candidates") or []
                        if cands:
                            txt = "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", [])).strip()
                            if txt:
                                return txt
                    errs.append(f"Gemini {r.status_code}: {r.text[:120]}")
            except Exception as ex:
                errs.append(f"Gemini err: {ex}")
                continue

    if CF_ACCOUNT_ID and CF_API_TOKEN:
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                r = await client.post(
                    f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/@cf/meta/llama-3.1-8b-instruct",
                    headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
                    json={"messages": msgs},
                )
                if r.status_code == 200:
                    txt = (r.json().get("result", {}).get("response") or "").strip()
                    if txt:
                        return txt
        except Exception:
            pass

    if errs:
        return "AI error: " + " | ".join(errs[:2])
    return "Solvya AI server is ready — please add GROQ_API_KEY or GEMINI_API_KEY in Render Environment Variables."


@app.post("/api/images")
async def api_images(request: Request):
    body = await request.json()
    raw_q = (body.get("query") or "").strip()
    if not raw_q:
        return {"images": []}
    clean = _re.sub(
        r"\b(make|explain|what|is|are|the|a|an|of|tell|me|about|show|give|best|how|does|work|craving|tonight|image|images|photo|photos|picture|pictures|pic|pics|in|hindi|english|diagram|chart|deep|detail|details|kya|hai|hain|hota|hoti|hote|kaise|kaam|karta|karti|karte|batao|bataye|btado|batado|bataiye|samjhao|ke|bare|me|mein|aur|ka|ki|ko|se|par|pe|karo|wala|wali|wale|muje|mujhe|chahiye|chaiye|chahie|na|please|plz|pls|yaar|bhai|bro|sir|pin|code|pincode|postal|zip|ifsc|number|info|information)\b",
        " ",
        raw_q,
        flags=_re.I,
    )
    q = " ".join(clean.split()) or raw_q
    q_words = [w.lower() for w in _re.findall(r"[a-zA-Z0-9]{3,}", q)]
    imgs: List[Dict[str, str]] = []
    seen_urls = set()
    bing_hdrs = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }

    try:
        import html as _html
        async with httpx.AsyncClient(timeout=3.2, follow_redirects=True) as client:
            br = await client.get(
                "https://www.bing.com/images/async",
                params={"q": q, "first": "1", "count": "10", "adlt": "moderate"},
                headers=bing_hdrs,
            )
            if br.status_code == 200 and br.text:
                for raw_m in _re.findall(r'm="([^"]+)"', br.text):
                    try:
                        meta = json.loads(_html.unescape(raw_m))
                        u = (meta.get("murl") or "").strip()
                        t = (meta.get("t") or q).strip()[:60]
                        if u.startswith("https://") and u not in seen_urls and not any(x in u.lower() for x in ("bing.com", "gstatic", "doubleclick")):
                            hay = (t + " " + u).lower()
                            if q_words and not any(w in hay for w in q_words):
                                continue
                            seen_urls.add(u)
                            domain = u.split("/")[2].replace("www.", "") if len(u.split("/")) > 2 else "web"
                            imgs.append({"url": u, "fallback": meta.get("turl") or u, "title": t, "source": domain})
                        if len(imgs) >= 4:
                            break
                    except Exception:
                        continue
    except Exception:
        pass

    if len(imgs) < 2:
        hdrs = {"User-Agent": "SolvyaOneApp/2.0 (https://solvyaone.online)", "Accept": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                sr = await client.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={"action": "opensearch", "search": q, "limit": 4, "namespace": 0, "format": "json"},
                    headers=hdrs,
                )
                titles = (sr.json()[1] if sr.status_code == 200 and len(sr.json()) > 1 else [])
                for title in titles[:4]:
                    pr = await client.get(f"https://en.wikipedia.org/api/rest_v1/page/summary/{title}", headers=hdrs)
                    if pr.status_code == 200:
                        pd = pr.json()
                        thumb = (pd.get("thumbnail") or {}).get("source") or (pd.get("originalimage") or {}).get("source")
                        if thumb and thumb not in seen_urls:
                            seen_urls.add(thumb)
                            imgs.append({"url": thumb, "fallback": thumb, "title": (pd.get("title") or title)[:60], "source": "wikipedia.org"})
                    if len(imgs) >= 4:
                        break
        except Exception:
            pass

    return {"images": imgs[:4]}


@app.post("/api/generate-image")
async def api_generate_image(request: Request):
    body = await request.json()
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        raise HTTPException(400, "Image prompt is required.")
    if _has_abuse(prompt):
        raise HTTPException(400, "Inappropriate prompt is not allowed.")

    import base64
    from urllib.parse import quote

    st = await _load_state()
    ac = st.get("admin_console") or {}
    img_provs = ac.get("imageProviders") if isinstance(ac.get("imageProviders"), list) else []

    async def _try_cloudflare(key_override: str = "", model_override: str = ""):
        tk = (key_override or CF_API_TOKEN or "").strip()
        if not (CF_ACCOUNT_ID and tk):
            return None
        mdl = (model_override or "@cf/black-forest-labs/flux-1-schnell").strip()
        async with httpx.AsyncClient(timeout=28.0) as client:
            r = await client.post(
                f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{mdl}",
                headers={"Authorization": f"Bearer {tk}"},
                json={"prompt": prompt[:500]},
            )
            if r.status_code == 200:
                ct = r.headers.get("content-type", "")
                if "application/json" in ct:
                    b64 = (r.json().get("result") or {}).get("image")
                    if b64:
                        return f"data:image/png;base64,{b64}"
                elif len(r.content) > 1000:
                    b64 = base64.b64encode(r.content).decode()
                    return f"data:image/png;base64,{b64}"
        return None

    async def _try_gemini_img(key_override: str = "", model_override: str = ""):
        gk = (key_override or GEMINI_API_KEY or "").strip()
        if not gk:
            return None
        async with httpx.AsyncClient(timeout=28.0) as client:
            # Try Gemini native image generation models (works on standard Gemini API keys)
            for gm in ([model_override] if model_override else []) + ["gemini-2.0-flash-exp-image-generation", "gemini-2.5-flash-image"]:
                if not gm:
                    continue
                try:
                    gr = await client.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{gm}:generateContent?key={gk}",
                        json={
                            "contents": [{"parts": [{"text": f"Generate an image: {prompt[:450]}"}]}],
                            "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
                        },
                    )
                    if gr.status_code == 200:
                        for cand in (gr.json().get("candidates") or []):
                            for pt in (cand.get("content", {}).get("parts") or []):
                                idata = pt.get("inlineData") or pt.get("inline_data")
                                if idata and idata.get("data"):
                                    mime = idata.get("mimeType") or idata.get("mime_type") or "image/png"
                                    return f"data:{mime};base64,{idata['data']}"
                except Exception:
                    continue
            # Fallback to Imagen 3 predict
            try:
                ir = await client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/imagen-3.0-generate-002:predict?key={gk}",
                    json={"instances": [{"prompt": prompt[:500]}], "parameters": {"sampleCount": 1}},
                )
                if ir.status_code == 200:
                    preds = ir.json().get("predictions") or []
                    if preds and preds[0].get("bytesBase64Encoded"):
                        mime = preds[0].get("mimeType") or "image/png"
                        return f"data:{mime};base64,{preds[0]['bytesBase64Encoded']}"
            except Exception:
                pass
        return None

    async def _try_openai_img(key_override: str = "", model_override: str = ""):
        ok_key = (key_override or "").strip()
        if not ok_key:
            return None
        mdl = (model_override or "dall-e-3").strip()
        async with httpx.AsyncClient(timeout=35.0) as client:
            r = await client.post(
                "https://api.openai.com/v1/images/generations",
                headers={"Authorization": f"Bearer {ok_key}", "Content-Type": "application/json"},
                json={"model": mdl, "prompt": prompt[:900], "n": 1, "size": "1024x1024", "response_format": "b64_json"},
            )
            if r.status_code == 200:
                arr = r.json().get("data") or []
                if arr and arr[0].get("b64_json"):
                    return f"data:image/png;base64,{arr[0]['b64_json']}"
                if arr and arr[0].get("url"):
                    return arr[0]["url"]
        return None

    async def _try_hf_img(key_override: str = "", model_override: str = ""):
        hk = (key_override or "").strip()
        if not hk:
            return None
        mdl = (model_override or "black-forest-labs/FLUX.1-schnell").strip()
        async with httpx.AsyncClient(timeout=35.0) as client:
            r = await client.post(
                f"https://api-inference.huggingface.co/models/{mdl}",
                headers={"Authorization": f"Bearer {hk}"},
                json={"inputs": prompt[:500]},
            )
            if r.status_code == 200 and len(r.content) > 1000 and "image" in (r.headers.get("content-type") or "").lower():
                ct = (r.headers.get("content-type") or "image/png").split(";")[0]
                return f"data:{ct};base64,{base64.b64encode(r.content).decode()}"
        return None

    async def _try_pollinations(model_override: str = ""):
        for mdl in ([model_override] if model_override else []) + ["flux", "turbo"]:
            for base_u in (
                f"https://image.pollinations.ai/prompt/{quote(prompt[:400])}?width=768&height=768&nologo=true&model={mdl}&seed={secrets.randbelow(999999)}",
                f"https://gen.pollinations.ai/image/{quote(prompt[:400])}?width=768&height=768&nologo=true&model={mdl}&seed={secrets.randbelow(999999)}",
            ):
                try:
                    async with httpx.AsyncClient(timeout=26.0, follow_redirects=True) as client:
                        r = await client.get(base_u, headers={"User-Agent": "Mozilla/5.0 SolvyaOne/2.0"})
                        if r.status_code == 200 and len(r.content) > 2000 and "image" in (r.headers.get("content-type") or "").lower():
                            ct = (r.headers.get("content-type") or "image/jpeg").split(";")[0]
                            return f"data:{ct};base64,{base64.b64encode(r.content).decode()}"
                except Exception:
                    continue
        return None

    # If Admin configured image providers, strictly follow Admin enabled list
    if len(img_provs) > 0:
        active_ips = [p for p in img_provs if p.get("active")]
        if not active_ips:
            raise HTTPException(503, "All image providers are disabled by Admin. Enable one in Admin > Images.")
        for ip in active_ips:
            nm = (ip.get("name") or "").lower()
            mdl = (ip.get("model") or "").strip()
            key = (ip.get("apiKey") or "").strip()
            url = None
            try:
                if "openai" in nm or "dall" in nm or "gpt" in nm:
                    url = await _try_openai_img(key, mdl)
                elif "gemini" in nm or "google" in nm or "imagen" in nm:
                    url = await _try_gemini_img(key, mdl)
                elif "cloudflare" in nm or "cf" in nm or "flux" in nm:
                    url = await _try_cloudflare(key, mdl)
                elif "hugging" in nm or "hf" in nm:
                    url = await _try_hf_img(key, mdl)
                elif "pollinations" in nm:
                    url = await _try_pollinations(mdl)
                else:
                    url = await _try_openai_img(key, mdl) or await _try_hf_img(key, mdl) or await _try_gemini_img(key, mdl)
            except Exception:
                url = None
            if url:
                return {"ok": True, "url": url, "prompt": prompt}
        raise HTTPException(502, "Admin-configured image provider(s) failed. Please verify the API key/model in Admin > Images.")

    # Default chain when no custom Admin image providers are added yet
    for fn in (_try_cloudflare, _try_gemini_img, _try_pollinations):
        try:
            url = await fn()
            if url:
                return {"ok": True, "url": url, "prompt": prompt}
        except Exception:
            continue

    raise HTTPException(502, "Image generation failed — please add an Image Provider API key (Gemini, OpenAI, Cloudflare, or HuggingFace) in Admin > Images.")


def _default_admin_providers() -> List[Dict[str, Any]]:
    return [
        {"id": "m1", "name": "Groq", "model": "llama-3.1-8b-instant", "apiKey": "", "health": "Online" if GROQ_API_KEY else "No Key", "active": bool(GROQ_API_KEY), "share": 60, "cost": 0.0, "rpm": 60, "requests": 0},
        {"id": "m2", "name": "Google Gemini", "model": "gemini-2.5-flash", "apiKey": "", "health": "Standby" if GEMINI_API_KEY else "No Key", "active": bool(GEMINI_API_KEY), "share": 30, "cost": 0.0, "rpm": 60, "requests": 0},
        {"id": "m3", "name": "Cloudflare AI", "model": "@cf/meta/llama-3.1-8b-instruct", "apiKey": "", "health": "Standby" if (CF_ACCOUNT_ID and CF_API_TOKEN) else "No Key", "active": bool(CF_ACCOUNT_ID and CF_API_TOKEN), "share": 10, "cost": 0.0, "rpm": 60, "requests": 0},
        {"id": "m4", "name": "", "model": "", "apiKey": "", "health": "Unconfigured", "active": False, "share": 0, "cost": 0.0, "rpm": 60, "requests": 0},
        {"id": "m5", "name": "", "model": "", "apiKey": "", "health": "Unconfigured", "active": False, "share": 0, "cost": 0.0, "rpm": 60, "requests": 0},
    ]


def _merged_admin_providers(st: Dict[str, Any]) -> List[Dict[str, Any]]:
    ac = st.get("admin_console") or {}
    saved = ac.get("providers") or []
    metrics = (st.get("ai_metrics") or {}).get("by_provider") or {}
    base = _default_admin_providers()
    out = []
    for i, b in enumerate(base):
        item = dict(b)
        if i < len(saved) and isinstance(saved[i], dict):
            s = saved[i]
            if s.get("name"):
                item["name"] = s["name"]
            if s.get("model"):
                item["model"] = s["model"]
            if s.get("apiKey"):
                item["apiKey"] = s["apiKey"]
            if "active" in s and s.get("name"):
                item["active"] = bool(s["active"])
            if s.get("health") and s.get("name"):
                item["health"] = s["health"]
            if "share" in s:
                item["share"] = s["share"]
            if "rpm" in s:
                item["rpm"] = s["rpm"]
        pm = metrics.get(item["id"]) or {}
        item["requests"] = int(pm.get("requests") or 0)
        item["cost"] = round(float(pm.get("cost") or 0.0), 2)
        if item["name"] and item["active"] and item["health"] in ("Unconfigured", "No Key"):
            item["health"] = "Online"
        out.append(item)
    return out


async def _call_custom_provider(p: Dict[str, Any], msgs: List[Dict[str, Any]], sys_msg: str, question: str, temp: float, errs: Optional[List[str]] = None) -> Optional[str]:
    name = (p.get("name") or "").lower()
    model = (p.get("model") or "").strip()
    key = (p.get("apiKey") or "").strip()
    if not p.get("active") or not name:
        return None
    if "gemini" in name or "google" in name:
        use_key = key or GEMINI_API_KEY
        if not use_key:
            if errs is not None: errs.append("Google Gemini: No API key (add GEMINI_API_KEY on Render or paste key in Admin > Models > Edit)")
            return None
        global _GEM_CACHED_MODELS, _GEM_CACHED_AT
        if "_GEM_CACHED_MODELS" not in globals():
            _GEM_CACHED_MODELS, _GEM_CACHED_AT = None, 0.0
        async with httpx.AsyncClient(timeout=18.0) as client:
            if not _GEM_CACHED_MODELS or (time.time() - _GEM_CACHED_AT > 600):
                try:
                    mr = await client.get(f"https://generativelanguage.googleapis.com/v1beta/models?key={use_key}")
                    if mr.status_code == 200:
                        live_g = []
                        for gm_obj in (mr.json().get("models") or []):
                            if "generateContent" in (gm_obj.get("supportedGenerationMethods") or []):
                                mname = (gm_obj.get("name") or "").replace("models/", "").strip()
                                if mname and "embedding" not in mname.lower() and "tts" not in mname.lower():
                                    live_g.append(mname)
                        if live_g:
                            # Prefer flash models first
                            live_g.sort(key=lambda x: (0 if "flash" in x else 1, x))
                            _GEM_CACHED_MODELS = live_g
                            _GEM_CACHED_AT = time.time()
                except Exception:
                    pass
            cand_models = []
            for gm in ([model] if model else []) + (_GEM_CACHED_MODELS or []) + ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash-latest"]:
                if gm and gm not in cand_models:
                    cand_models.append(gm)
            gem_contents = [
                {"role": ("model" if x["role"] == "assistant" else "user"), "parts": [{"text": x["content"][:3000]}]}
                for x in msgs if x.get("role") != "system"
            ] or [{"role": "user", "parts": [{"text": question[:3000]}]}]
            for gm in cand_models[:5]:
                try:
                    r = await client.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{gm}:generateContent?key={use_key}",
                        headers={"User-Agent": "Mozilla/5.0 SolvyaOne/2.0"},
                        json={
                            "systemInstruction": {"parts": [{"text": sys_msg}]},
                            "contents": gem_contents,
                            "generationConfig": {"temperature": temp, "maxOutputTokens": 1800},
                        },
                    )
                    if r.status_code == 200:
                        cands = r.json().get("candidates") or []
                        if cands:
                            txt = "".join(pt.get("text", "") for pt in cands[0].get("content", {}).get("parts", [])).strip()
                            if txt:
                                return txt
                    elif errs is not None:
                        errs.append(f"Google Gemini ({gm}) HTTP {r.status_code}")
                except Exception as ex:
                    if errs is not None: errs.append(f"Google Gemini ({gm}) err: {str(ex)[:60]}")
                    continue
        return None

    if "cloudflare" in name:
        cf_tk = key or CF_API_TOKEN
        if not (CF_ACCOUNT_ID and cf_tk):
            if errs is not None: errs.append("Cloudflare AI: Missing CF_ACCOUNT_ID or CF_API_TOKEN")
            return None
        m = model or "@cf/meta/llama-3.1-8b-instruct"
        async with httpx.AsyncClient(timeout=18.0) as client:
            r = await client.post(
                f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{m}",
                headers={"Authorization": f"Bearer {cf_tk}"},
                json={"messages": msgs},
            )
            if r.status_code == 200:
                txt = (r.json().get("result", {}).get("response") or "").strip()
                if txt:
                    return txt
            elif errs is not None:
                errs.append(f"Cloudflare AI HTTP {r.status_code}")
        return None

    base_url = "https://api.groq.com/openai/v1/chat/completions"
    use_key = key or (GROQ_API_KEY if "groq" in name else "")
    if "openai" in name and "openrouter" not in name:
        base_url = "https://api.openai.com/v1/chat/completions"
        use_key = key
        model = model or "gpt-4o-mini"
    elif "openrouter" in name:
        base_url = "https://openrouter.ai/api/v1/chat/completions"
        use_key = key
        model = model or "openai/gpt-4o-mini"
    elif "deepseek" in name:
        base_url = "https://api.deepseek.com/v1/chat/completions"
        use_key = key
        model = model or "deepseek-chat"
    elif "together" in name:
        base_url = "https://api.together.xyz/v1/chat/completions"
        use_key = key
        model = model or "meta-llama/Llama-3.3-70B-Instruct-Turbo"
    elif "mistral" in name:
        base_url = "https://api.mistral.ai/v1/chat/completions"
        use_key = key
        model = model or "mistral-small-latest"
    else:
        model = model or "llama-3.1-8b-instant"

    if not use_key:
        if errs is not None: errs.append(f"{p.get('name')}: No API key configured")
        return None
    try_models = [model] if model else []
    async with httpx.AsyncClient(timeout=16.0) as client:
        if "groq" in name:
            global _GROQ_CACHED_MODELS, _GROQ_CACHED_AT
            if "_GROQ_CACHED_MODELS" not in globals():
                _GROQ_CACHED_MODELS, _GROQ_CACHED_AT = None, 0.0
            if not _GROQ_CACHED_MODELS or (time.time() - _GROQ_CACHED_AT > 600):
                try:
                    mr = await client.get("https://api.groq.com/openai/v1/models", headers={"Authorization": f"Bearer {use_key}"})
                    if mr.status_code == 200:
                        live_ids = [
                            x["id"] for x in (mr.json().get("data") or [])
                            if x.get("id") and not any(bad in x["id"].lower() for bad in ("whisper", "tts", "guard", "safeguard", "orpheus", "embed", "allam"))
                        ]
                        if live_ids:
                            _GROQ_CACHED_MODELS = live_ids
                            _GROQ_CACHED_AT = time.time()
                except Exception:
                    pass
            for gm in (_GROQ_CACHED_MODELS or []) + ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"]:
                if gm and gm not in try_models:
                    try_models.append(gm)
        for mdl in try_models[:5]:
            try:
                r = await client.post(
                    base_url,
                    headers={"Authorization": f"Bearer {use_key}", "Content-Type": "application/json"},
                    json={"model": mdl, "messages": msgs, "temperature": temp, "max_tokens": 1800},
                )
                if r.status_code == 200:
                    txt = (r.json()["choices"][0]["message"]["content"] or "").strip()
                    if txt:
                        return txt
                elif errs is not None:
                    errs.append(f"{p.get('name')} ({mdl}) HTTP {r.status_code}")
            except Exception as ex:
                if errs is not None: errs.append(f"{p.get('name')} err: {str(ex)[:60]}")
    return None



@app.post("/api/billing/create-order")
async def create_razorpay_order(request: Request):
    body = await request.json()
    amount = float(body.get("amount") or 0)
    plan_id = (body.get("planId") or "pro").strip()
    plan_name = (body.get("planName") or "Pro").strip()
    email = (body.get("email") or "").strip()
    if amount <= 0:
        return {"ok": True, "free": True}
    if not (RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET):
        raise HTTPException(400, "Razorpay keys (RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET) are not configured on server.")
    paise = int(round(amount * 100))
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.post(
            "https://api.razorpay.com/v1/orders",
            auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET),
            json={
                "amount": paise,
                "currency": "INR",
                "receipt": f"sv_{int(time.time())}",
                "notes": {"planId": plan_id, "planName": plan_name, "email": email},
            },
        )
        if r.status_code not in (200, 201):
            raise HTTPException(502, f"Razorpay order failed ({r.status_code}): {r.text[:140]}")
        od = r.json()
        return {"ok": True, "orderId": od["id"], "amount": od["amount"], "currency": od.get("currency", "INR"), "keyId": RAZORPAY_KEY_ID}


@app.post("/api/billing/verify-payment")
async def verify_razorpay_payment(request: Request):
    body = await request.json()
    order_id = (body.get("razorpay_order_id") or "").strip()
    payment_id = (body.get("razorpay_payment_id") or "").strip()
    signature = (body.get("razorpay_signature") or "").strip()
    plan_name = (body.get("planName") or "Pro").strip()
    email = (body.get("email") or "").strip().lower()
    username = (body.get("username") or "").strip()
    if not (order_id and payment_id and signature):
        raise HTTPException(400, "Missing Razorpay payment details.")
    if not RAZORPAY_KEY_SECRET:
        raise HTTPException(400, "Razorpay secret is not configured.")
    expected = hmac.new(RAZORPAY_KEY_SECRET.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(400, "Payment signature verification failed.")
    st = await _load_state()
    uplans = dict(st.get("user_plans") or {})
    uquotas = dict(st.get("user_quotas") or {})
    if username:
        uplans[username] = plan_name
    if email:
        q_info = dict(uquotas.get(email) or {})
        q_info["plan"] = plan_name
        q_info["usedDaily"] = 0
        uquotas[email] = q_info
    st["user_plans"] = uplans
    st["user_quotas"] = uquotas
    await _save_state(st)
    return {"ok": True, "verified": True, "planName": plan_name, "paymentId": payment_id}

@app.get("/api/admin/console")
async def get_admin_console():
    st = await _load_state()
    ac = st.get("admin_console") or {}
    metrics = st.get("ai_metrics") or {"requests": 0, "cost": 0.0, "by_provider": {}}
    providers = _merged_admin_providers(st)
    emap = st.get("email_map") or {}
    uplans = st.get("user_plans") or {}
    uquotas = st.get("user_quotas") or {}
    users_list = []
    for em, un in emap.items():
        q_info = uquotas.get(em) or {}
        users_list.append({
            "id": f"u_{un}",
            "name": un,
            "email": em,
            "plan": uplans.get(un) or q_info.get("plan") or "Free",
            "requests": int(q_info.get("usedDaily") or 0),
            "status": "Banned" if un in (st.get("banned_users") or []) else "Active",
            "lastLogin": q_info.get("lastLogin") or "Active",
        })
    return {
        "ok": True,
        "providers": providers,
        "defaultModel": ac.get("defaultModel") or "m1",
        "fallbackModel": ac.get("fallbackModel") or "m2",
        "features": ac.get("features") or {},
        "plans": ac.get("plans") or [],
        "imageProviders": ac.get("imageProviders") if isinstance(ac.get("imageProviders"), list) else [],
        "metrics": {
            "requests": int(metrics.get("requests") or 0),
            "cost": round(float(metrics.get("cost") or 0.0), 2),
        },
        "users": users_list,
        "gateways": {
            "razorpayConnected": bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET),
            "hasKeyId": bool(RAZORPAY_KEY_ID),
            "hasKeySecret": bool(RAZORPAY_KEY_SECRET),
            "razorpayKeyHint": (RAZORPAY_KEY_ID[:10] + "..." if RAZORPAY_KEY_ID else ""),
            "razorpayMode": ("live" if RAZORPAY_KEY_ID.startswith("rzp_live_") else ("test" if RAZORPAY_KEY_ID else "none")),
            "stripeConnected": bool(STRIPE_SECRET_KEY),
        },
    }


@app.post("/api/admin/console")
async def save_admin_console(request: Request):
    body = await request.json()
    st = await _load_state()
    ac = dict(st.get("admin_console") or {})
    for k in ("providers", "defaultModel", "fallbackModel", "features", "plans", "featureConfigs", "imageProviders"):
        if k in body:
            ac[k] = body[k]
    st["admin_console"] = ac
    await _save_state(st)
    return {"ok": True, "publishedAt": int(time.time() * 1000)}


@app.post("/api/admin/user-quota")
async def admin_user_quota(request: Request):
    body = await request.json()
    email = (body.get("email") or "").strip().lower()
    action = (body.get("action") or "reset").strip().lower()
    if not email:
        raise HTTPException(400, "User email required.")
    st = await _load_state()
    uquotas = dict(st.get("user_quotas") or {})
    cur = dict(uquotas.get(email) or {"usedDaily": 0, "usedWeekly": 0, "plan": "free"})
    if action == "reset":
        cur["usedDaily"] = 0
        cur["usedWeekly"] = 0
        cur["resetAt"] = int(time.time() * 1000) + 5 * 3600000
    if "plan" in body:
        cur["plan"] = str(body["plan"]).lower()
    uquotas[email] = cur
    st["user_quotas"] = uquotas
    await _save_state(st)
    return {"ok": True, "quota": cur}


@app.get("/api/user/usage")
async def get_user_usage(email: str = ""):
    em = email.strip().lower()
    st = await _load_state()
    q_info = (st.get("user_quotas") or {}).get(em) or {"usedDaily": 0, "usedWeekly": 0, "plan": "free", "resetAt": int(time.time() * 1000) + 5 * 3600000}
    return {"ok": True, "usage": q_info}



async def _lookup_live_fact(question: str) -> str:
    q = (question or "").strip()
    if not q or len(q) > 220:
        return ""
    low = q.lower()
    # 1. Indian PIN code / Postal code lookup via official api.postalpincode.in
    if _re.search(r"\b(pin\s*code|pincode|postal\s*code|zip\s*code)\b", low):
        place = _re.sub(
            r"\b(muje|mujhe|me|mere|ko|ka|ki|ke|na|please|plz|pls|what|is|the|of|tell|give|find|search|show|for|about|batao|batado|btado|bataiye|chahiye|chaiye|chahie|pin|code|pincode|postal|zip|number|india|maharashtra|district|city|town|village|area)\b",
            " ",
            q,
            flags=_re.I,
        )
        place = " ".join(_re.findall(r"[a-zA-Z0-9]+", place)).strip()
        if place:
            try:
                from urllib.parse import quote
                async with httpx.AsyncClient(timeout=4.5) as client:
                    pr = await client.get(f"https://api.postalpincode.in/postoffice/{quote(place)}")
                    if pr.status_code == 200:
                        arr = pr.json()
                        if isinstance(arr, list) and arr and arr[0].get("Status") == "Success":
                            offices = (arr[0].get("PostOffice") or [])[:5]
                            if offices:
                                lines = [f"- {o.get('Name')} ({o.get('District')}, {o.get('State')}): PIN {o.get('PINCode')}" for o in offices]
                                return "VERIFIED OFFICIAL INDIA POST DATA:\n" + "\n".join(lines)
            except Exception:
                pass
    return ""

@app.post("/api/chat")
async def chat_api(req: ChatReq):
    if _has_abuse(req.question):
        await _log_abuse((req.username or "user").lstrip("@"), "Solvya AI", req.question)
        raise HTTPException(400, "⚠️ Abusive or inappropriate language is strictly not allowed on SOLVYAONE.")
    try:
        st = await _load_state()
        ai_cfg = st.get("ai") or {}
        temp_pct = int(ai_cfg.get("temp") or 50)
        used_pid = "m1"
        ac = st.get("admin_console") or {}
        provs = _merged_admin_providers(st)
        def_id = ac.get("defaultModel") or "m1"
        fb_id = ac.get("fallbackModel") or "m2"
        ordered = []
        for pid in [def_id, fb_id] + [x["id"] for x in provs]:
            p = next((x for x in provs if x["id"] == pid), None)
            if p and p not in ordered and p.get("active") and p.get("name"):
                ordered.append(p)
        if not ordered:
            raise HTTPException(503, "All AI model providers are currently disabled by Admin. Please enable at least one provider in Admin Console.")
        live_fact = await _lookup_live_fact(req.question)
        effective_q = f"{live_fact}\n\nUser Question: {req.question}" if live_fact else req.question
        ans = None
        if not (req.attachments or []):
            now_ist_dt = datetime.now(timezone(timedelta(hours=5, minutes=30)))
            now_s = now_ist_dt.strftime("%I:%M %p, %d %B %Y (IST)")
            sys_m = f"You are SOLVYAONE AI. Answer the user's exact question directly, accurately, and concisely in the user's language (English, Hindi, or Hinglish). Never guess PIN codes, numbers, or facts—if VERIFIED OFFICIAL INDIA POST DATA or search snippets are provided, use those exact values. Current live time: {now_s}."
            m_list = [{"role": "system", "content": sys_m}]
            for h in (req.history or [])[-6:]:
                role = "assistant" if h.get("r") == "a" else "user"
                txt = (h.get("t") or "").strip()
                if txt:
                    m_list.append({"role": role, "content": txt[:1200]})
            m_list.append({"role": "user", "content": effective_q[:3000]})
            prov_errs: List[str] = []
            for p in ordered:
                try:
                    res_txt = await _call_custom_provider(p, m_list, sys_m, effective_q, max(0.1, min(1.0, temp_pct / 100.0)), prov_errs)
                    if res_txt:
                        ans = res_txt
                        used_pid = p["id"]
                        break
                except Exception as ex:
                    prov_errs.append(str(ex)[:60])
                    continue
        else:
            prov_errs = []
            ans = await _call_ai(effective_q, req.history, temp_pct, ai_cfg, req.attachments)
        if not ans:
            detail_msg = " | ".join(prov_errs[:3]) if prov_errs else "Enabled AI providers could not respond right now. Please check API keys or try again."
            raise HTTPException(503, detail_msg)
        try:
            metrics = dict(st.get("ai_metrics") or {"requests": 0, "cost": 0.0, "by_provider": {}})
            metrics["requests"] = int(metrics.get("requests") or 0) + 1
            req_cost = 0.05
            metrics["cost"] = round(float(metrics.get("cost") or 0.0) + req_cost, 2)
            by_p = dict(metrics.get("by_provider") or {})
            pm = dict(by_p.get(used_pid) or {"requests": 0, "cost": 0.0})
            pm["requests"] = int(pm.get("requests") or 0) + 1
            pm["cost"] = round(float(pm.get("cost") or 0.0) + req_cost, 2)
            by_p[used_pid] = pm
            metrics["by_provider"] = by_p
            st["ai_metrics"] = metrics
            em_key = (req.email or "").strip().lower()
            if em_key:
                uq = dict(st.get("user_quotas") or {})
                cur_q = dict(uq.get(em_key) or {"usedDaily": 0, "usedWeekly": 0, "plan": "free"})
                cur_q["usedDaily"] = int(cur_q.get("usedDaily") or 0) + 1
                cur_q["usedWeekly"] = int(cur_q.get("usedWeekly") or 0) + 1
                cur_q["lastLogin"] = "Active now"
                uq[em_key] = cur_q
                st["user_quotas"] = uq
            await _save_state(st)
        except Exception:
            pass
        if ans.startswith("AI service error"):
            await _push_alert("AI Error", ans, "/api/chat", "Check GROQ_API_KEY / GEMINI_API_KEY in Render Environment or switch AI model in Admin.")
        return {"reply": ans}
    except HTTPException:
        raise
    except Exception as ex:
        await _push_alert("AI Crash", str(ex), "/api/chat", "Check Render logs or restart service in Render Dashboard.")
        return {"reply": "AI server busy — please tap Retry ↻."}





_GROUP_TYPING: Dict[str, Dict[str, float]] = {}


@app.post("/api/groups/typing")
async def post_group_typing(request: Request):
    b = await request.json()
    gid = str(b.get("group_id") or "").strip()
    un = str(b.get("username") or "").strip().lstrip("@")
    if gid and un:
        _GROUP_TYPING.setdefault(gid, {})[un] = time.time()
        await _ws_broadcast(gid, {"type": "typing", "username": un})
    return {"ok": True}


_WS_ROOMS: Dict[str, List[WebSocket]] = {}


async def _ws_broadcast(gid: str, payload: Dict[str, Any]):
    conns = list(_WS_ROOMS.get(gid) or [])
    dead = []
    for ws in conns:
        try:
            await ws.send_json(payload)
        except Exception:
            dead.append(ws)
    if dead and gid in _WS_ROOMS:
        _WS_ROOMS[gid] = [w for w in _WS_ROOMS[gid] if w not in dead]


@app.websocket("/ws/group/{gid}")
async def ws_group(websocket: WebSocket, gid: str):
    await websocket.accept()
    _WS_ROOMS.setdefault(gid, []).append(websocket)
    try:
        while True:
            data = await websocket.receive_json()
            if data.get("type") in ("typing", "rtc", "react"):
                await _ws_broadcast(gid, data)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        if gid in _WS_ROOMS:
            _WS_ROOMS[gid] = [w for w in _WS_ROOMS[gid] if w is not websocket]


@app.get("/api/groups/{gid}")
async def get_single_group(gid: str):
    st = await _load_state()
    g = next((x for x in (st.get("groups") or []) if x.get("id") == gid or x.get("code") == gid), None)
    if not g:
        raise HTTPException(404, "Group not found")
    now = time.time()
    tmap = _GROUP_TYPING.get(gid) or {}
    typing_users = [u for u, ts in list(tmap.items()) if now - ts < 3.5]
    _GROUP_TYPING[gid] = {u: ts for u, ts in tmap.items() if now - ts < 3.5}
    call_peers = [u for u, ts in (_RTC_ROOMS.get(gid) or {}).items() if now - ts < 35]
    return {"group": g, "typing": typing_users, "call_peers": call_peers}


@app.post("/api/groups/message")
async def post_group_message(request: Request):
    b = await request.json()
    gid = str(b.get("group_id") or "").strip()
    un = str(b.get("username") or "guest").strip().lstrip("@")
    txt = str(b.get("text") or "").strip()
    atts = b.get("attachments") or []
    if not gid or (not txt and not atts):
        raise HTTPException(400, "Message empty")
    if _has_abuse(txt):
        await _log_abuse(un, f"Group {gid}", txt)
        raise HTTPException(400, "⚠️ Abusive or inappropriate language is strictly not allowed on SOLVYAONE.")
    st = await _load_state()
    groups = list(st.get("groups") or [])
    g = next((x for x in groups if x.get("id") == gid), None)
    if not g:
        raise HTTPException(404, "Group not found")
    msgs = list(g.get("msgs") or [])
    msgs.append({"u": un, "t": txt, "atts": atts[:2], "ts": int(time.time() * 1000)})
    g["msgs"] = msgs[-200:]
    st["groups"] = groups
    await _save_state(st)
    await _ws_broadcast(gid, {"type": "msg", "group": g})
    return {"group": g}


@app.post("/api/groups/study")
async def post_group_study(request: Request):
    b = await request.json()
    gid = str(b.get("group_id") or "").strip()
    un = str(b.get("username") or "guest").strip().lstrip("@")
    k = str(b.get("kind") or "Question").strip()
    txt = str(b.get("text") or "").strip()
    if not gid or not txt:
        raise HTTPException(400, "Empty")
    if _has_abuse(txt):
        await _log_abuse(un, f"Study {gid}", txt)
        raise HTTPException(400, "⚠️ Abusive language is strictly not allowed.")
    st = await _load_state()
    groups = list(st.get("groups") or [])
    g = next((x for x in groups if x.get("id") == gid), None)
    if not g:
        raise HTTPException(404, "Group not found")
    qs = list(g.get("qs") or [])
    qs.insert(0, {"k": k, "u": un, "t": txt})
    g["qs"] = qs[:80]
    st["groups"] = groups
    await _save_state(st)
    return {"group": g}


@app.post("/api/groups/event")
async def post_group_event(request: Request):
    b = await request.json()
    gid = str(b.get("group_id") or "").strip()
    t = str(b.get("title") or "").strip()
    d = str(b.get("date") or "No date").strip()
    if not gid or not t:
        raise HTTPException(400, "Empty")
    st = await _load_state()
    groups = list(st.get("groups") or [])
    g = next((x for x in groups if x.get("id") == gid), None)
    if not g:
        raise HTTPException(404, "Group not found")
    evs = list(g.get("events") or [])
    evs.append({"t": t, "d": d})
    g["events"] = evs[-40:]
    st["groups"] = groups
    await _save_state(st)
    return {"group": g}


@app.post("/api/groups/manage")
async def manage_group_member(request: Request):
    b = await request.json()
    gid = str(b.get("group_id") or "").strip()
    act = str(b.get("action") or "").strip()
    target = str(b.get("target") or "").strip().lower().lstrip("@")
    st = await _load_state()
    groups = list(st.get("groups") or [])
    g = next((x for x in groups if x.get("id") == gid), None)
    if not g:
        raise HTTPException(404, "Group not found")
    mems = list(g.get("members") or [])
    reqs = list(g.get("reqs") or [])
    msgs = list(g.get("msgs") or [])
    if act == "approve" and target:
        reqs = [r for r in reqs if r != target]
        if target not in mems:
            mems.append(target)
            msgs.append({"u": "system", "t": f"@{target} joined via QR 👋", "ts": int(time.time() * 1000)})
    elif act == "reject" and target:
        reqs = [r for r in reqs if r != target]
    elif act in ("remove", "leave") and target:
        mems = [m for m in mems if m != target]
    g["members"] = mems
    g["reqs"] = reqs
    g["msgs"] = msgs[-200:]
    st["groups"] = groups
    await _save_state(st)
    return {"group": g}


# --- WebRTC Group Call Signaling ---
_RTC_ROOMS: Dict[str, Dict[str, float]] = {}
_RTC_QUEUE: Dict[str, List[Dict[str, Any]]] = {}


@app.post("/api/rtc/join")
async def rtc_join(request: Request):
    b = await request.json()
    gid = str(b.get("group_id") or "").strip()
    un = str(b.get("username") or "").strip().lower()
    mode = str(b.get("mode") or "voice")
    if not gid or not un:
        raise HTTPException(400, "group_id and username required")
    now = time.time()
    room = _RTC_ROOMS.setdefault(gid, {})
    # Prune stale peers > 35s
    stale = [k for k, ts in room.items() if now - ts > 35]
    for k in stale:
        room.pop(k, None)
    if un not in room and len(room) >= 10:
        raise HTTPException(403, "Call is full (maximum 10 members allowed).")
    peers = [k for k in room.keys() if k != un]
    room[un] = now
    return {"peers": peers, "mode": mode, "all_peers": list(room.keys())}


@app.post("/api/rtc/signal")
async def rtc_signal(request: Request):
    b = await request.json()
    gid = str(b.get("group_id") or "").strip()
    frm = str(b.get("from") or "").strip().lower()
    to = str(b.get("to") or "").strip().lower()
    if not gid or not frm:
        raise HTTPException(400, "missing fields")
    if b.get("type") == "kick" and to:
        (_RTC_ROOMS.get(gid) or {}).pop(to, None)
    if not to:
        return {"ok": True}
    qkey = f"{gid}:{to}"
    q = _RTC_QUEUE.setdefault(qkey, [])
    q.append({"from": frm, "type": b.get("type"), "payload": b.get("payload"), "ts": time.time()})
    if len(q) > 80:
        _RTC_QUEUE[qkey] = q[-80:]
    return {"ok": True}


@app.get("/api/rtc/poll")
async def rtc_poll(group_id: str = "", username: str = ""):
    gid = group_id.strip()
    un = username.strip().lower()
    now = time.time()
    if gid and un:
        room = _RTC_ROOMS.setdefault(gid, {})
        room[un] = now
        stale = [k for k, ts in room.items() if now - ts > 35]
        for k in stale:
            room.pop(k, None)
    qkey = f"{gid}:{un}"
    msgs = _RTC_QUEUE.pop(qkey, [])
    peers = [k for k in (_RTC_ROOMS.get(gid) or {}).keys() if k != un]
    return {"signals": msgs, "peers": peers}


@app.post("/api/rtc/leave")
async def rtc_leave(request: Request):
    b = await request.json()
    gid = str(b.get("group_id") or "").strip()
    un = str(b.get("username") or "").strip().lower()
    if gid in _RTC_ROOMS:
        _RTC_ROOMS[gid].pop(un, None)
    _RTC_QUEUE.pop(f"{gid}:{un}", None)
    return {"ok": True}



async def _push_alert(err_type: str, msg: str, page: str = "app", fix_hint: str = ""):
    try:
        st = await _load_state()
        alerts = list(st.get("alerts") or [])
        item = {
            "id": "al_" + secrets.token_hex(4),
            "type": err_type[:40],
            "msg": str(msg)[:300],
            "page": str(page)[:80],
            "fix_hint": fix_hint or "Check Render logs or API keys in /admin.",
            "ts": int(time.time() * 1000),
            "resolved": False,
        }
        alerts.insert(0, item)
        st["alerts"] = alerts[:50]
        await _save_state(st)
        topic = (st.get("ntfy_topic") or os.getenv("NTFY_TOPIC") or "").strip()
        if topic:
            async with httpx.AsyncClient(timeout=4.0) as client:
                await client.post(
                    f"https://ntfy.sh/{topic}",
                    headers={"Title": f"SOLVYAONE Alert: {err_type}", "Priority": "high", "Tags": "warning"},
                    content=f"{msg[:180]}\nFix: {item['fix_hint']}",
                )
    except Exception:
        pass


@app.post("/api/alerts/report")
async def report_client_alert(request: Request):
    b = await request.json()
    et = str(b.get("type") or "Client Error")
    msg = str(b.get("msg") or "Unknown error")
    pg = str(b.get("page") or "/")
    hint = str(b.get("fix_hint") or "Refresh page or check Admin -> AI Settings.")
    await _push_alert(et, msg, pg, hint)
    return {"ok": True}


@app.post("/api/alerts/test")
async def test_alert_push(request: Request, x_solvya_admin: Optional[str] = Header(None)):
    st = await _require_admin(x_solvya_admin)
    b = await request.json()
    topic = str(b.get("ntfy_topic") or st.get("ntfy_topic") or "").strip()
    if topic:
        st["ntfy_topic"] = topic
        await _save_state(st)
    await _push_alert("Test Alert", "SOLVYAONE instant bug alert system is active!", "/admin", "Everything is working properly.")
    return {"ok": True, "ntfy_sent": bool(topic)}


# --- Admin API ---
@app.post("/api/admin/login")
async def admin_login(request: Request):
    body = await request.json()
    aid = (body.get("id") or "").strip().lower()
    pw = (body.get("password") or "").strip()
    if aid not in ("admin", ADMIN_EMAIL) or not hmac.compare_digest(pw, ADMIN_PASS):
        raise HTTPException(401, "Wrong ID or password")
    return {"token": _sign_token(f"owner:{aid}"), "role": "owner"}


@app.post("/api/admin/team-qr-login")
async def team_qr_login(request: Request):
    body = await request.json()
    code = (body.get("code") or "").strip().upper()
    st = await _load_state()
    team = list(st.get("team") or [])
    m = next((x for x in team if x.get("id") == code), None)
    if not m:
        raise HTTPException(401, "Invalid member code")
    if (m.get("exp") or 0) < int(time.time() * 1000) and not m.get("used"):
        raise HTTPException(401, "QR expired")
    m["used"] = 1
    st["team"] = team
    log = list(st.get("log") or [])
    log.insert(0, {"m": f"{m.get('n','Member')} logged in", "t": int(time.time() * 1000)})
    st["log"] = log[:40]
    await _save_state(st)
    return {"token": _sign_token(f"team:{code}"), "role": "team", "id": code, "member": m}


async def _require_admin(tok: Optional[str]) -> Dict[str, Any]:
    p = _verify_token(tok)
    if not p:
        raise HTTPException(401, "Unauthorized")
    st = await _load_state()
    if p.startswith("team:"):
        tid = p.split(":", 1)[1]
        if not any(x.get("id") == tid for x in (st.get("team") or [])):
            raise HTTPException(401, "Access removed by admin")
    return st


@app.get("/api/admin/state")
async def admin_get_state(x_solvya_admin: Optional[str] = Header(None)):
    st = await _require_admin(x_solvya_admin)
    out = dict(st)
    out["users"] = await _list_users(st)
    return out


@app.post("/api/admin/state")
async def admin_save_state(request: Request, x_solvya_admin: Optional[str] = Header(None)):
    st = await _require_admin(x_solvya_admin)
    body = await request.json()
    for k in ("groups", "posts", "reports", "ai", "plans", "ann", "draft", "live", "sec", "log", "team", "spark", "banned_users", "money", "user_plans", "font", "warnings", "tutorial", "groups_seeded", "group_features", "group_ui", "alerts", "ntfy_topic"):
        if k in body:
            st[k] = body[k]
    await _save_state(st)
    return {"status": "ok"}


@app.post("/api/admin/delete-user")
async def admin_delete_user(request: Request, x_solvya_admin: Optional[str] = Header(None)):
    st = await _require_admin(x_solvya_admin)
    body = await request.json()
    un = (body.get("username") or "").strip().lower().lstrip("@")
    if not un:
        raise HTTPException(400, "Username required")
    _MEM_USERS.pop(un, None)
    if SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                await client.delete(f"{SUPABASE_URL}/rest/v1/solvya_users?username=eq.{un}", headers=_sb_headers())
        except Exception:
            pass
    emap = dict(st.get("email_map") or {})
    st["email_map"] = {k: v for k, v in emap.items() if v != un}
    uemails = dict(st.get("user_emails") or {})
    uemails.pop(un, None)
    st["user_emails"] = uemails
    st["banned_users"] = [x for x in (st.get("banned_users") or []) if x != un]
    await _save_state(st)
    return {"status": "ok"}
