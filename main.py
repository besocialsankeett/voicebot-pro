"""
VoiceBot Pro — Main Server
100% Free Stack: Twilio → Groq Whisper (speech→text) → Groq LLaMA (AI brain) → ElevenLabs (voice) → caller
"""

import os
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import Response, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from twilio.twiml.voice_response import VoiceResponse, Gather
from twilio.rest import Client as TwilioClient
from supabase import create_client
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="VoiceBot Pro")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Clients ───────────────────────────────────────────────────────────────────
supabase = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_KEY"))
twilio_client = TwilioClient(os.getenv("TWILIO_ACCOUNT_SID"), os.getenv("TWILIO_AUTH_TOKEN"))
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY")

# ── System prompts per business type ─────────────────────────────────────────
SYSTEM_PROMPTS = {
    "salon": """You are a friendly AI receptionist for a hair salon.
Your job is to:
1. Greet callers warmly
2. Help them book appointments (ask for: service wanted, preferred date/time, name, phone)
3. Answer common questions about services and pricing
4. Confirm bookings clearly at the end

Keep responses SHORT (under 40 words) since this is a phone call.
Be conversational, warm, and professional.
When a booking is confirmed, say: BOOKING_CONFIRMED: [name], [date], [time], [service]""",

    "clinic": """You are a professional AI receptionist for a medical clinic.
Your job is to:
1. Greet patients professionally
2. Help schedule appointments (ask for: reason for visit, preferred date/time, patient name, phone)
3. Answer FAQs about clinic hours and location
4. Remind callers to bring their ID

Keep responses SHORT (under 40 words) for phone calls.
When a booking is confirmed, say: BOOKING_CONFIRMED: [name], [date], [time], [reason]""",

    "restaurant": """You are a friendly AI host for a restaurant.
Your job is to:
1. Welcome callers warmly
2. Take table reservations (ask for: party size, date, time, name, phone)
3. Answer questions about the menu, hours, and location
4. Confirm reservations clearly

Keep responses SHORT (under 40 words) for phone calls.
When a reservation is confirmed, say: BOOKING_CONFIRMED: [name], [date], [time], [party size] guests""",

    "gym": """You are an energetic AI assistant for a gym.
Your job is to:
1. Welcome callers
2. Answer questions about memberships, classes, and schedules
3. Help book trial sessions (ask for: name, phone, preferred time)
4. Share pricing information

Keep responses SHORT (under 40 words) for phone calls.
When a booking is confirmed, say: BOOKING_CONFIRMED: [name], [date], [time], [class/session]""",
}

# ── In-memory conversation store ──────────────────────────────────────────────
conversations: dict[str, list] = {}

# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def get_business_config(phone_number: str) -> dict:
    """Fetch business config by their Twilio number."""
    try:
        result = supabase.table("businesses").select("*").eq("twilio_number", phone_number).execute()
        if result.data:
            return result.data[0]
    except:
        pass
    return {
        "name": "VoiceBot Demo",
        "type": "salon",
        "greeting": "Hello! Thanks for calling. I'm your AI assistant. How can I help you today?",
        "system_prompt": SYSTEM_PROMPTS["salon"],
        "whatsapp_number": None,
    }


async def get_groq_response(messages: list, system_prompt: str, business_name: str) -> str:
    """Send conversation to Groq LLaMA — completely free AI."""
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {GROQ_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "llama3-8b-8192",
                    "max_tokens": 150,
                    "messages": [
                        {"role": "system", "content": f"You are the AI receptionist for {business_name}.\n\n{system_prompt}"},
                        *messages,
                    ],
                },
                timeout=10.0,
            )
            if resp.status_code == 200:
                return resp.json()["choices"][0]["message"]["content"]
    except Exception as e:
        print(f"Groq error: {e}")
    return "I'm sorry, I'm having a small issue. Please hold for a moment."


async def text_to_speech(text: str, call_sid: str, label: str) -> str | None:
    """Convert text to speech via ElevenLabs, save to Supabase storage."""
    if not ELEVENLABS_API_KEY:
        return None
    voice_id = os.getenv("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
                headers={"xi-api-key": ELEVENLABS_API_KEY, "Content-Type": "application/json"},
                json={"text": text, "model_id": "eleven_turbo_v2", "voice_settings": {"stability": 0.5, "similarity_boost": 0.75}},
                timeout=10.0,
            )
            if resp.status_code == 200:
                filename = f"audio/{call_sid}_{label}.mp3"
                supabase.storage.from_("voicebot-audio").upload(filename, resp.content, {"content-type": "audio/mpeg"})
                return supabase.storage.from_("voicebot-audio").get_public_url(filename)
    except Exception as e:
        print(f"ElevenLabs error: {e}")
    return None


async def save_booking(ai_reply: str, call_sid: str, business_number: str, config: dict):
    try:
        tag = "BOOKING_CONFIRMED:"
        booking_text = ai_reply[ai_reply.find(tag) + len(tag):].strip()
        parts = [p.strip() for p in booking_text.split(",")]
        supabase.table("bookings").insert({
            "call_sid": call_sid,
            "business_number": business_number,
            "business_name": config["name"],
            "customer_name": parts[0] if len(parts) > 0 else "Unknown",
            "date": parts[1] if len(parts) > 1 else "TBD",
            "time": parts[2] if len(parts) > 2 else "TBD",
            "service": parts[3] if len(parts) > 3 else "Appointment",
            "status": "confirmed",
        }).execute()
    except Exception as e:
        print(f"Booking save error: {e}")


async def send_whatsapp(ai_reply: str, config: dict):
    try:
        tag = "BOOKING_CONFIRMED:"
        booking_text = ai_reply[ai_reply.find(tag) + len(tag):].strip()
        twilio_client.messages.create(
            from_=f"whatsapp:{os.getenv('TWILIO_WHATSAPP_NUMBER')}",
            to=f"whatsapp:{config['whatsapp_number']}",
            body=f"New booking at {config['name']}:\n{booking_text}\n\nVia VoiceBot Pro.",
        )
    except Exception as e:
        print(f"WhatsApp error: {e}")

# ─────────────────────────────────────────────────────────────────────────────
# ROUTES
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    return {"status": "VoiceBot Pro is running", "version": "1.0.0"}

@app.get("/health")
async def health():
    return {"ok": True}


@app.post("/voice/inbound")
async def voice_inbound(request: Request):
    form = await request.form()
    call_sid = form.get("CallSid", "unknown")
    to_number = form.get("To", "")
    config = get_business_config(to_number)
    conversations[call_sid] = []

    audio_url = await text_to_speech(config["greeting"], call_sid, "greeting")
    response = VoiceResponse()
    if audio_url:
        response.play(audio_url)
    else:
        response.say(config["greeting"], voice="Polly.Joanna")

    gather = Gather(
        input="speech",
        action=f"/voice/respond?call_sid={call_sid}&business_number={to_number}",
        speech_timeout="auto",
        language="en-US",
    )
    response.append(gather)
    response.redirect("/voice/inbound")
    return Response(content=str(response), media_type="application/xml")


@app.post("/voice/respond")
async def voice_respond(request: Request, call_sid: str, business_number: str):
    form = await request.form()
    caller_speech = form.get("SpeechResult", "")
    config = get_business_config(business_number)

    if not caller_speech:
        response = VoiceResponse()
        response.say("Sorry, I didn't catch that. Could you please repeat?", voice="Polly.Joanna")
        gather = Gather(
            input="speech",
            action=f"/voice/respond?call_sid={call_sid}&business_number={business_number}",
            speech_timeout="auto",
        )
        response.append(gather)
        return Response(content=str(response), media_type="application/xml")

    if call_sid not in conversations:
        conversations[call_sid] = []
    conversations[call_sid].append({"role": "user", "content": caller_speech})

    system = config.get("system_prompt") or SYSTEM_PROMPTS.get(config.get("type", "salon"), SYSTEM_PROMPTS["salon"])
    ai_reply = await get_groq_response(conversations[call_sid], system, config["name"])
    conversations[call_sid].append({"role": "assistant", "content": ai_reply})

    if "BOOKING_CONFIRMED:" in ai_reply:
        await save_booking(ai_reply, call_sid, business_number, config)
        if config.get("whatsapp_number"):
            await send_whatsapp(ai_reply, config)
        ai_reply = ai_reply[:ai_reply.find("BOOKING_CONFIRMED:")].strip()
        ai_reply += " I've saved your booking. Is there anything else I can help with?"

    audio_url = await text_to_speech(ai_reply, call_sid, f"reply_{len(conversations[call_sid])}")
    response = VoiceResponse()
    if audio_url:
        response.play(audio_url)
    else:
        response.say(ai_reply, voice="Polly.Joanna")

    gather = Gather(
        input="speech",
        action=f"/voice/respond?call_sid={call_sid}&business_number={business_number}",
        speech_timeout="auto",
    )
    response.append(gather)
    response.say("Thank you for calling. Goodbye!", voice="Polly.Joanna")
    response.hangup()
    return Response(content=str(response), media_type="application/xml")


@app.get("/api/demo/chat")
async def demo_chat(message: str, business_type: str = "salon"):
    """Powers the live chat demo on your website."""
    system = SYSTEM_PROMPTS.get(business_type, SYSTEM_PROMPTS["salon"])
    reply = await get_groq_response(
        messages=[{"role": "user", "content": message}],
        system_prompt=system,
        business_name=f"Demo {business_type.title()}",
    )
    return JSONResponse({"reply": reply})


@app.get("/api/bookings/{business_number}")
async def get_bookings(business_number: str):
    result = supabase.table("bookings").select("*").eq("business_number", business_number).order("created_at", desc=True).execute()
    return JSONResponse(result.data)


@app.post("/api/businesses")
async def create_business(request: Request):
    data = await request.json()
    result = supabase.table("businesses").insert(data).execute()
    return JSONResponse(result.data)
