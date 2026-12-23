-- Scope-to-Revenue — initial schema (Step 1)
--
-- Conventions
--   * Money is stored as integer cents in columns named *_cents. Never floats.
--   * Primary keys are uuid (gen_random_uuid()).
--   * RLS is enabled on every table with NO permissive policies (deny-by-default).
--     The Next.js server and Python backend use the Supabase service-role key
--     server-side only. Visitors never query tables directly; the public playground
--     goes through a server route that forces the demo client and rate limits.
--   * updated_at columns are maintained by the set_updated_at() trigger.

create domain public.email_address as text
  constraint email_address_format
  check (value ~* '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$');

create or replace function public.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

-- ---------------------------------------------------------------------------
-- clients
-- ---------------------------------------------------------------------------
create table public.clients (
  id uuid primary key default gen_random_uuid(),
  slug text not null,
  name text not null,
  primary_contact_name text not null,
  primary_contact_email public.email_address not null,
  billing_email public.email_address,
  is_demo boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint clients_slug_key unique (slug),
  constraint clients_slug_format check (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$')
);

-- ---------------------------------------------------------------------------
-- contracts — scoped retainer agreement plus its pricing / rush policy
-- ---------------------------------------------------------------------------
create table public.contracts (
  id uuid primary key default gen_random_uuid(),
  client_id uuid not null references public.clients (id) on delete cascade,
  title text not null,
  status text not null default 'active',
  signed_on date not null,
  signatory_name text not null,
  signatory_email public.email_address not null,
  document_path text,
  timezone text not null default 'America/New_York',
  business_hours_start time not null default '09:00',
  business_hours_end time not null default '17:00',
  rush_threshold_business_hours integer not null default 48,
  rush_fee_bps integer not null default 2500,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint contracts_status_check check (status in ('draft', 'active', 'expired', 'terminated')),
  constraint contracts_business_hours_check check (business_hours_end > business_hours_start),
  constraint contracts_rush_threshold_check check (rush_threshold_business_hours > 0),
  constraint contracts_rush_fee_check check (rush_fee_bps between 0 and 10000),
  constraint contracts_id_client_key unique (id, client_id)
);

create index contracts_client_id_idx on public.contracts (client_id);

-- ---------------------------------------------------------------------------
-- contract_clauses — exact clause text the audit cites for each request
-- ---------------------------------------------------------------------------
create table public.contract_clauses (
  id uuid primary key default gen_random_uuid(),
  contract_id uuid not null references public.contracts (id) on delete cascade,
  ref text not null,
  heading text not null,
  body text not null,
  category text not null,
  sort_order integer not null default 0,
  created_at timestamptz not null default now(),
  constraint contract_clauses_contract_ref_key unique (contract_id, ref),
  constraint contract_clauses_category_check
    check (category in ('in_scope', 'out_of_scope', 'not_included', 'process'))
);

create index contract_clauses_contract_id_idx on public.contract_clauses (contract_id);

-- ---------------------------------------------------------------------------
-- rate_card_items — global add-on price list; SKUs are the only source of price
-- ---------------------------------------------------------------------------
create table public.rate_card_items (
  id uuid primary key default gen_random_uuid(),
  sku text not null,
  name text not null,
  description text,
  unit text not null default 'each',
  unit_price_cents integer not null,
  currency text not null default 'USD',
  rush_eligible boolean not null default true,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint rate_card_items_sku_key unique (sku),
  constraint rate_card_items_sku_format check (sku ~ '^[A-Z0-9][A-Z0-9_/-]*$'),
  constraint rate_card_items_price_check check (unit_price_cents >= 0),
  constraint rate_card_items_currency_check check (currency ~ '^[A-Z]{3}$')
);

-- ---------------------------------------------------------------------------
-- inbound_emails — raw ingress log + idempotency guard (unique RFC Message-ID)
-- ---------------------------------------------------------------------------
create table public.inbound_emails (
  id uuid primary key default gen_random_uuid(),
  provider text not null default 'console',
  provider_message_id text,
  rfc_message_id text not null,
  from_email public.email_address not null,
  from_name text,
  to_email public.email_address not null,
  subject text not null default '',
  body_text text not null,
  received_at timestamptz not null default now(),
  filter_status text not null default 'pending',
  filter_reason text,
  raw_payload jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  constraint inbound_emails_rfc_message_id_key unique (rfc_message_id),
  constraint inbound_emails_rfc_message_id_not_blank check (length(btrim(rfc_message_id)) > 0),
  constraint inbound_emails_provider_check check (provider in ('console', 'agentmail', 'resend')),
  constraint inbound_emails_filter_status_check
    check (filter_status in ('pending', 'accepted', 'ignored', 'error'))
);

create unique index inbound_emails_provider_message_key
  on public.inbound_emails (provider, provider_message_id)
  where provider_message_id is not null;
create index inbound_emails_received_at_idx on public.inbound_emails (received_at desc);
create index inbound_emails_filter_status_idx on public.inbound_emails (filter_status);

-- ---------------------------------------------------------------------------
-- scope_requests — one audited request per accepted inbound email
-- ---------------------------------------------------------------------------
create table public.scope_requests (
  id uuid primary key default gen_random_uuid(),
  client_id uuid not null references public.clients (id) on delete cascade,
  contract_id uuid not null,
  inbound_email_id uuid not null references public.inbound_emails (id),
  status text not null default 'pending_analysis',
  requested_deadline timestamptz,
  sender_mismatch boolean not null default false,
  sender_mismatch_detail text,
  extraction jsonb,
  has_manual_items boolean not null default false,
  subtotal_cents integer not null default 0,
  rush_fee_cents integer not null default 0,
  total_cents integer not null default 0,
  currency text not null default 'USD',
  decision text,
  decided_by text,
  decided_at timestamptz,
  draft_body text,
  draft_provider_id text,
  draft_staged_at timestamptz,
  reminder_due_at timestamptz,
  reminder_sent_at timestamptz,
  workflow_id text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint scope_requests_inbound_email_id_key unique (inbound_email_id),
  constraint scope_requests_contract_client_fkey
    foreign key (contract_id, client_id)
    references public.contracts (id, client_id) on delete restrict,
  constraint scope_requests_status_check
    check (status in (
      'pending_analysis', 'pending_decision', 'draft_staged', 'awaiting_client',
      'client_approved', 'client_declined', 'closed'
    )),
  constraint scope_requests_decision_check
    check (decision is null or decision in ('quote', 'absorb', 'park')),
  constraint scope_requests_money_nonnegative
    check (subtotal_cents >= 0 and rush_fee_cents >= 0 and total_cents >= 0),
  constraint scope_requests_total_is_sum
    check (total_cents = subtotal_cents + rush_fee_cents),
  constraint scope_requests_sender_mismatch_detail
    check (sender_mismatch = false or nullif(btrim(coalesce(sender_mismatch_detail, '')), '') is not null),
  constraint scope_requests_decided_pair
    check ((decision is null) = (decided_at is null)),
  constraint scope_requests_currency_check check (currency ~ '^[A-Z]{3}$')
);

create index scope_requests_client_id_idx on public.scope_requests (client_id);
create index scope_requests_contract_id_idx on public.scope_requests (contract_id);
create index scope_requests_status_idx on public.scope_requests (status);
create index scope_requests_created_at_idx on public.scope_requests (created_at desc);
create index scope_requests_reminder_due_idx on public.scope_requests (reminder_due_at)
  where reminder_due_at is not null and reminder_sent_at is null;

-- ---------------------------------------------------------------------------
-- scope_request_items — itemized requests. Pricing is computed by Python, then
-- persisted here as a consistency-checked snapshot.
-- ---------------------------------------------------------------------------
create table public.scope_request_items (
  id uuid primary key default gen_random_uuid(),
  scope_request_id uuid not null references public.scope_requests (id) on delete cascade,
  line_no integer not null,
  sku text,
  description text not null,
  quantity integer not null default 1,
  unit_price_cents integer,
  line_total_cents integer,
  pricing_status text not null,
  in_scope boolean not null default false,
  clause_ref text,
  created_at timestamptz not null default now(),
  constraint scope_request_items_line_key unique (scope_request_id, line_no),
  constraint scope_request_items_sku_fkey
    foreign key (sku) references public.rate_card_items (sku) on update cascade,
  constraint scope_request_items_quantity_check check (quantity > 0),
  constraint scope_request_items_pricing_status_check
    check (pricing_status in ('included', 'priced', 'manual_pricing_required')),
  constraint scope_request_items_consistency check (
    (pricing_status = 'included'
      and in_scope = true
      and sku is null
      and unit_price_cents is null
      and line_total_cents is null)
    or
    (pricing_status = 'priced'
      and in_scope = false
      and sku is not null
      and unit_price_cents is not null
      and unit_price_cents >= 0
      and line_total_cents is not null
      and line_total_cents = quantity * unit_price_cents)
    or
    (pricing_status = 'manual_pricing_required'
      and in_scope = false
      and sku is null
      and unit_price_cents is null
      and line_total_cents is null)
  )
);

create index scope_request_items_request_idx on public.scope_request_items (scope_request_id);

-- ---------------------------------------------------------------------------
-- revenue_log — append-only ledger. A decision always records the full list
-- value, including Goodwill and Park. Dashboard totals come from
-- revenue_summary (latest value-bearing event per request, no double counting).
-- ---------------------------------------------------------------------------
create table public.revenue_log (
  id uuid primary key default gen_random_uuid(),
  entry_no bigint generated always as identity,
  client_id uuid not null references public.clients (id) on delete restrict,
  scope_request_id uuid not null references public.scope_requests (id) on delete restrict,
  event_type text not null,
  category text,
  list_value_cents integer not null default 0,
  quoted_cents integer not null default 0,
  rush_fee_cents integer not null default 0,
  currency text not null default 'USD',
  actor text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  constraint revenue_log_entry_no_key unique (entry_no),
  constraint revenue_log_event_type_check
    check (event_type in (
      'request_audited', 'draft_staged', 'decision_quote', 'decision_absorb',
      'decision_park', 'client_approved', 'client_declined', 'reminder_sent'
    )),
  constraint revenue_log_category_check
    check (category is null or category in (
      'revenue_at_risk', 'quoted', 'approved', 'absorbed_goodwill', 'parked', 'declined'
    )),
  constraint revenue_log_amounts_nonnegative
    check (list_value_cents >= 0 and quoted_cents >= 0 and rush_fee_cents >= 0),
  constraint revenue_log_currency_check check (currency ~ '^[A-Z]{3}$')
);

create index revenue_log_client_id_idx on public.revenue_log (client_id);
create index revenue_log_request_idx on public.revenue_log (scope_request_id, entry_no desc);
create index revenue_log_category_idx on public.revenue_log (category) where category is not null;

-- ---------------------------------------------------------------------------
-- revenue_summary — per-currency tracker totals from each request's latest
-- value-bearing ledger event. security_invoker keeps underlying RLS in force.
-- ---------------------------------------------------------------------------
create view public.revenue_summary
with (security_invoker = true) as
with latest_value_event as (
  select distinct on (scope_request_id)
    scope_request_id,
    category,
    list_value_cents,
    quoted_cents,
    rush_fee_cents,
    currency
  from public.revenue_log
  where category is not null
  order by scope_request_id, entry_no desc
)
select
  currency,
  coalesce(sum(list_value_cents) filter (where category in ('quoted', 'approved', 'absorbed_goodwill', 'parked')), 0)::bigint
    as revenue_protected_cents,
  coalesce(sum(list_value_cents) filter (where category = 'quoted'), 0)::bigint
    as quoted_cents,
  coalesce(sum(list_value_cents) filter (where category = 'approved'), 0)::bigint
    as approved_cents,
  coalesce(sum(list_value_cents) filter (where category = 'absorbed_goodwill'), 0)::bigint
    as absorbed_goodwill_cents,
  coalesce(sum(list_value_cents) filter (where category = 'parked'), 0)::bigint
    as parked_cents,
  coalesce(sum(list_value_cents) filter (where category = 'declined'), 0)::bigint
    as declined_cents,
  count(*) filter (where category in ('quoted', 'approved', 'absorbed_goodwill', 'parked'))::bigint
    as protected_request_count
from latest_value_event
group by currency;

-- ---------------------------------------------------------------------------
-- updated_at triggers
-- ---------------------------------------------------------------------------
create trigger clients_set_updated_at
  before update on public.clients
  for each row execute function public.set_updated_at();

create trigger contracts_set_updated_at
  before update on public.contracts
  for each row execute function public.set_updated_at();

create trigger rate_card_items_set_updated_at
  before update on public.rate_card_items
  for each row execute function public.set_updated_at();

create trigger scope_requests_set_updated_at
  before update on public.scope_requests
  for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------------
-- Row Level Security: deny-by-default on every table. Server code uses the
-- service-role key; no anon/authenticated policies are created on purpose.
-- ---------------------------------------------------------------------------
alter table public.clients enable row level security;
alter table public.contracts enable row level security;
alter table public.contract_clauses enable row level security;
alter table public.rate_card_items enable row level security;
alter table public.inbound_emails enable row level security;
alter table public.scope_requests enable row level security;
alter table public.scope_request_items enable row level security;
alter table public.revenue_log enable row level security;

-- ---------------------------------------------------------------------------
-- Documentation
-- ---------------------------------------------------------------------------
comment on table public.clients is 'Agency clients. is_demo marks the single public-playground client.';
comment on table public.contracts is 'Signed agreements. Rush settings are per contract and drive deterministic pricing.';
comment on table public.contract_clauses is 'Exact contract clause text cited by audits; category is in_scope, out_of_scope, not_included, or process.';
comment on table public.rate_card_items is 'Global add-on price list in integer cents. SKUs absent from this table must be flagged manual_pricing_required.';
comment on table public.inbound_emails is 'Raw email ingress log. rfc_message_id is UNIQUE: deduplicate with ON CONFLICT DO NOTHING before any AI call.';
comment on column public.inbound_emails.filter_status is 'pending, accepted, ignored (newsletter/receipt/automated), or error.';
comment on table public.scope_requests is 'One audited scope request per accepted inbound email, with decision, draft, and reminder state.';
comment on column public.scope_requests.extraction is 'Typed LLM extraction (items, clauses, deadlines). Never contains computed prices.';
comment on table public.scope_request_items is 'Itemized snapshot: included (contract-covered), priced (rate card), or manual_pricing_required (unlisted SKU).';
comment on table public.revenue_log is 'Append-only revenue events. Full list value is logged for Quote, Goodwill, and Park decisions. entry_no gives a deterministic write order for "latest event" queries.';
comment on column public.revenue_log.list_value_cents is 'Full list-price value of the request, even when absorbed as goodwill or parked.';
comment on view public.revenue_summary is 'Revenue tracker totals from each request''s latest value-bearing event. Excludes revenue_at_risk once a decision is logged.';
