-- Scope-to-Revenue — 0002: manual pricing state + decision metadata (Step 2/3)
--
-- * manual_priced: an unlisted item that a human priced. It has no rate-card SKU,
--   but carries unit_price_cents and line_total_cents = quantity * unit_price_cents.
--   This lets a request with manual_pricing_required items move to a final decision
--   while still logging the full list value.
-- * rush_applied: snapshot of whether the rush fee applied at audit time.
-- * draft_subject: subject line of the staged reply draft.

alter table public.scope_requests
  add column rush_applied boolean not null default false,
  add column draft_subject text;

alter table public.scope_request_items
  drop constraint scope_request_items_pricing_status_check,
  drop constraint scope_request_items_consistency;

alter table public.scope_request_items
  add constraint scope_request_items_pricing_status_check
    check (pricing_status in ('included', 'priced', 'manual_priced', 'manual_pricing_required')),
  add constraint scope_request_items_consistency check (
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
    (pricing_status = 'manual_priced'
      and in_scope = false
      and sku is null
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
  );

comment on column public.scope_request_items.pricing_status is
  'included (contract-covered), priced (rate card SKU), manual_priced (human-set price on unlisted item), or manual_pricing_required (unlisted, awaiting human price).';
comment on column public.scope_requests.rush_applied is
  'True when the requested deadline was under the contract rush threshold in business hours at audit time.';
comment on column public.scope_requests.draft_subject is
  'Subject line of the staged (never auto-sent) reply draft.';
