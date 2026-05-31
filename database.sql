-- Run this in your Supabase SQL Editor (supabase.com → SQL Editor → New Query)

-- Table 1: Business clients
create table businesses (
  id uuid primary key default gen_random_uuid(),
  created_at timestamptz default now(),
  name text not null,
  type text not null default 'salon',     -- salon | clinic | restaurant | gym
  twilio_number text unique not null,     -- the Twilio phone number assigned to this business
  whatsapp_number text,                   -- business owner's WhatsApp for booking alerts
  greeting text not null default 'Hello! Thanks for calling. How can I help you today?',
  system_prompt text,                     -- optional custom instructions
  active boolean default true
);

-- Table 2: Bookings made by the bot
create table bookings (
  id uuid primary key default gen_random_uuid(),
  created_at timestamptz default now(),
  call_sid text,
  business_number text,
  business_name text,
  customer_name text,
  date text,
  time text,
  service text,
  status text default 'confirmed'         -- confirmed | cancelled | no-show
);

-- Table 3: Call logs (optional but useful for analytics)
create table call_logs (
  id uuid primary key default gen_random_uuid(),
  created_at timestamptz default now(),
  call_sid text unique,
  business_number text,
  duration_seconds integer,
  booking_made boolean default false,
  transcript jsonb
);

-- Enable public read for audio storage bucket
insert into storage.buckets (id, name, public)
values ('voicebot-audio', 'voicebot-audio', true)
on conflict do nothing;

-- Row Level Security (basic — tighten for production)
alter table businesses enable row level security;
alter table bookings enable row level security;
create policy "Allow all" on businesses for all using (true);
create policy "Allow all" on bookings for all using (true);

-- Sample business row to test with
insert into businesses (name, type, twilio_number, greeting)
values (
  'Demo Salon KL',
  'salon',
  '+60XXXXXXXXXX',   -- replace with your Twilio number
  'Hi there! Welcome to Demo Salon. I can help you book an appointment. What service are you looking for today?'
);
