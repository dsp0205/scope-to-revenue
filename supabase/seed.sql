-- Scope-to-Revenue — demo seed data (Step 1)
-- Safe to run repeatedly: every insert upserts on its natural key.
-- Demo client: Northstar Coffee (all emails use the reserved .example TLD).

-- ---------------------------------------------------------------------------
-- Rate card (global add-on price list)
-- ---------------------------------------------------------------------------
insert into public.rate_card_items (sku, name, description, unit, unit_price_cents, currency, rush_eligible, active)
values
  ('LANDING-PAGE', 'Landing Page',
   'Single campaign landing page: design, build, and launch.',
   'page', 35000, 'USD', true, true),
  ('MAILCHIMP-SETUP', 'Mailchimp Setup',
   'One-time Mailchimp audience, template, and automation setup.',
   'setup', 45000, 'USD', true, true)
on conflict (sku) do update set
  name = excluded.name,
  description = excluded.description,
  unit = excluded.unit,
  unit_price_cents = excluded.unit_price_cents,
  currency = excluded.currency,
  rush_eligible = excluded.rush_eligible,
  active = excluded.active;

-- ---------------------------------------------------------------------------
-- Demo client
-- ---------------------------------------------------------------------------
insert into public.clients (id, slug, name, primary_contact_name, primary_contact_email, billing_email, is_demo)
values (
  '00000000-0000-4000-8000-000000000101',
  'northstar-coffee',
  'Northstar Coffee',
  'Maya Lindqvist',
  'maya@northstarcoffee.example',
  'billing@northstarcoffee.example',
  true
)
on conflict (slug) do update set
  name = excluded.name,
  primary_contact_name = excluded.primary_contact_name,
  primary_contact_email = excluded.primary_contact_email,
  billing_email = excluded.billing_email,
  is_demo = excluded.is_demo;

-- ---------------------------------------------------------------------------
-- Contract (rush policy: +25% under 48 business hours, Mon-Fri 09:00-17:00 ET)
-- ---------------------------------------------------------------------------
insert into public.contracts (
  id, client_id, title, status, signed_on, signatory_name, signatory_email,
  timezone, business_hours_start, business_hours_end, rush_threshold_business_hours, rush_fee_bps
)
select
  '00000000-0000-4000-8000-000000000201',
  c.id,
  'Northstar Coffee - Monthly Brand & Web Retainer',
  'active',
  date '2026-01-15',
  'Maya Lindqvist',
  'maya@northstarcoffee.example',
  'America/New_York',
  time '09:00',
  time '17:00',
  48,
  2500
from public.clients c
where c.slug = 'northstar-coffee'
on conflict (id) do update set
  client_id = excluded.client_id,
  title = excluded.title,
  status = excluded.status,
  signed_on = excluded.signed_on,
  signatory_name = excluded.signatory_name,
  signatory_email = excluded.signatory_email,
  timezone = excluded.timezone,
  business_hours_start = excluded.business_hours_start,
  business_hours_end = excluded.business_hours_end,
  rush_threshold_business_hours = excluded.rush_threshold_business_hours,
  rush_fee_bps = excluded.rush_fee_bps;

-- ---------------------------------------------------------------------------
-- Contract clauses (the source of truth for scope decisions and citations)
-- ---------------------------------------------------------------------------
insert into public.contract_clauses (id, contract_id, ref, heading, body, category, sort_order)
values
  (
    '00000000-0000-4000-8000-000000000301',
    '00000000-0000-4000-8000-000000000201',
    '1.1',
    'Services Included',
    $clause$The monthly retainer includes: brand strategy and creative direction; twelve (12) social media posts per month; two (2) email newsletter copywriting and editing passes per month; and up to two (2) hours per month of website maintenance. Work expressly listed in this section is covered by the monthly retainer at no additional charge.$clause$,
    'in_scope',
    10
  ),
  (
    '00000000-0000-4000-8000-000000000302',
    '00000000-0000-4000-8000-000000000201',
    '2.1',
    'Out-of-Scope Work',
    $clause$Any request that is not expressly listed in Section 1.1 is out of scope. Out-of-scope work, including new landing pages, marketing automation setup, and campaign production, requires a separate written quote approved by both parties before work begins.$clause$,
    'out_of_scope',
    20
  ),
  (
    '00000000-0000-4000-8000-000000000303',
    '00000000-0000-4000-8000-000000000201',
    '2.2',
    'Add-On Rate Card and Rush Fee',
    $clause$Out-of-scope add-ons are billed at the current add-on rate card: USD 350 per landing page and USD 450 per Mailchimp setup. Eligible add-ons requested for delivery less than 48 business hours after the request is received incur a 25% rush fee. Business hours are Monday through Friday, 09:00-17:00 America/New_York, excluding statutory holidays.$clause$,
    'out_of_scope',
    30
  ),
  (
    '00000000-0000-4000-8000-000000000304',
    '00000000-0000-4000-8000-000000000201',
    '2.3',
    'Explicitly Not Included',
    $clause$The retainer does not include: design or development of new landing pages; Mailchimp or other marketing automation setup; paid advertising management or ad spend; photography, video, or illustration production; and third-party software, stock, or mailing-platform fees.$clause$,
    'not_included',
    40
  ),
  (
    '00000000-0000-4000-8000-000000000305',
    '00000000-0000-4000-8000-000000000201',
    '5.1',
    'Authorized Contact',
    $clause$Only Maya Lindqvist (maya@northstarcoffee.example) may request changes or approve quotes on behalf of Northstar Coffee. Requests from any other sender or email address must be confirmed with the authorized contact before work is scheduled or billed.$clause$,
    'process',
    50
  )
on conflict (contract_id, ref) do update set
  heading = excluded.heading,
  body = excluded.body,
  category = excluded.category,
  sort_order = excluded.sort_order;
