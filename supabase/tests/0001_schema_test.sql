-- Scope-to-Revenue — schema contract tests (Step 1)
-- Run after 0001_init.sql + seed.sql against a fresh database.
-- Everything happens inside one transaction that is rolled back at the end.
\set ON_ERROR_STOP on

begin;

create function pg_temp.assert_eq(actual bigint, expected bigint, label text)
returns void
language plpgsql
as $$
begin
  if actual is distinct from expected then
    raise exception 'ASSERT FAILED [%]: expected %, got %', label, expected, actual;
  end if;
end;
$$;

-- ===========================================================================
-- 1. Seed data
-- ===========================================================================
do $$
declare
  v_price integer;
  v_client uuid;
  v_contract record;
begin
  select unit_price_cents into v_price from public.rate_card_items where sku = 'LANDING-PAGE';
  perform pg_temp.assert_eq(v_price, 35000, 'seed LANDING-PAGE price');

  select unit_price_cents into v_price from public.rate_card_items where sku = 'MAILCHIMP-SETUP';
  perform pg_temp.assert_eq(v_price, 45000, 'seed MAILCHIMP-SETUP price');

  select id into v_client from public.clients where slug = 'northstar-coffee';
  if v_client is null then
    raise exception 'ASSERT FAILED [seed demo client]: northstar-coffee missing';
  end if;

  select timezone, business_hours_start, business_hours_end, rush_threshold_business_hours, rush_fee_bps
    into v_contract
  from public.contracts
  where client_id = v_client;

  perform pg_temp.assert_eq(v_contract.rush_threshold_business_hours, 48, 'seed rush threshold');
  perform pg_temp.assert_eq(v_contract.rush_fee_bps, 2500, 'seed rush fee bps');
  if v_contract.timezone is distinct from 'America/New_York'
     or v_contract.business_hours_start is distinct from time '09:00'
     or v_contract.business_hours_end is distinct from time '17:00' then
    raise exception 'ASSERT FAILED [seed business hours]: got % % %', v_contract.timezone, v_contract.business_hours_start, v_contract.business_hours_end;
  end if;

  perform pg_temp.assert_eq(
    (select count(*) from public.contract_clauses where contract_id = (select id from public.contracts where client_id = v_client)),
    5,
    'seed clause count'
  );
end $$;

-- ===========================================================================
-- 2. RLS: enabled on all domain tables, deny-by-default (no policies)
-- ===========================================================================
do $$
declare
  missing text;
  policy_count integer;
begin
  select string_agg(t.name, ', ') into missing
  from (values
    ('clients'), ('contracts'), ('contract_clauses'), ('rate_card_items'),
    ('inbound_emails'), ('scope_requests'), ('scope_request_items'), ('revenue_log'),
    ('llm_spend_log')
  ) as t(name)
  join pg_class c on c.relname = t.name and c.relnamespace = 'public'::regnamespace
  where not c.relrowsecurity;

  if missing is not null then
    raise exception 'ASSERT FAILED [RLS]: row level security is off on %', missing;
  end if;

  select count(*) into policy_count
  from pg_policies
  where schemaname = 'public'
    and tablename in ('clients', 'contracts', 'contract_clauses', 'rate_card_items',
                      'inbound_emails', 'scope_requests', 'scope_request_items', 'revenue_log',
                      'llm_spend_log');

  perform pg_temp.assert_eq(policy_count, 0, 'no permissive RLS policies');
end $$;

-- ===========================================================================
-- 3. Idempotency guard: duplicate RFC Message-ID is ignored before AI runs
-- ===========================================================================
insert into public.inbound_emails (id, provider, rfc_message_id, from_email, to_email, subject, body_text, filter_status, received_at)
values (
  '10000000-0000-4000-8000-000000000001', 'console', '<dup-test@northstarcoffee.example>',
  'maya@northstarcoffee.example', 'studio@scope-to-revenue.example', 'Duplicate guard', 'body',
  'accepted', '2026-09-14T14:05:00Z'
);

insert into public.inbound_emails (id, provider, rfc_message_id, from_email, to_email, subject, body_text, filter_status, received_at)
values (
  '10000000-0000-4000-8000-000000000002', 'console', '<dup-test@northstarcoffee.example>',
  'maya@northstarcoffee.example', 'studio@scope-to-revenue.example', 'Duplicate guard', 'body',
  'accepted', '2026-09-14T14:05:00Z'
)
on conflict (rfc_message_id) do nothing;

do $$
begin
  perform pg_temp.assert_eq(
    (select count(*) from public.inbound_emails where rfc_message_id = '<dup-test@northstarcoffee.example>'),
    1,
    'duplicate rfc_message_id ignored'
  );
end $$;

-- Additional inbound rows for request tests.
insert into public.inbound_emails (id, provider, rfc_message_id, from_email, to_email, subject, body_text, filter_status, received_at)
values
  ('10000000-0000-4000-8000-000000000003', 'console', '<second-test@northstarcoffee.example>',
   'maya@northstarcoffee.example', 'studio@scope-to-revenue.example', 'Second', 'body', 'accepted', '2026-09-15T15:00:00Z'),
  ('10000000-0000-4000-8000-000000000004', 'console', '<invalid-test@northstarcoffee.example>',
   'maya@northstarcoffee.example', 'studio@scope-to-revenue.example', 'Invalid cases', 'body', 'accepted', '2026-09-15T16:00:00Z');

-- ===========================================================================
-- 4. Valid request + item snapshot (priced, included, manual)
-- ===========================================================================
insert into public.scope_requests (
  id, client_id, contract_id, inbound_email_id, status, requested_deadline,
  sender_mismatch, has_manual_items, subtotal_cents, rush_fee_cents, total_cents
) values (
  '10000000-0000-4000-8000-000000000101',
  '00000000-0000-4000-8000-000000000101',
  '00000000-0000-4000-8000-000000000201',
  '10000000-0000-4000-8000-000000000001',
  'pending_decision',
  '2026-09-17T13:00:00Z',
  false, true, 35000, 8750, 43750
);

insert into public.scope_request_items (
  scope_request_id, line_no, sku, description, quantity, unit_price_cents, line_total_cents, pricing_status, in_scope, clause_ref
) values
  ('10000000-0000-4000-8000-000000000101', 1, 'LANDING-PAGE', 'Fall roast landing page', 1, 35000, 35000, 'priced', false, '2.2'),
  ('10000000-0000-4000-8000-000000000101', 2, null, 'Two social media posts', 2, null, null, 'included', true, '1.1'),
  ('10000000-0000-4000-8000-000000000101', 3, null, 'Podcast episode edit', 1, null, null, 'manual_pricing_required', false, '2.1');

-- ===========================================================================
-- 5. Constraint violations are rejected
-- ===========================================================================
do $$
begin
  -- Request math: total must equal subtotal + rush fee.
  begin
    insert into public.scope_requests (client_id, contract_id, inbound_email_id, subtotal_cents, rush_fee_cents, total_cents)
    values ('00000000-0000-4000-8000-000000000101', '00000000-0000-4000-8000-000000000201',
            '10000000-0000-4000-8000-000000000004', 35000, 8750, 43749);
    raise exception 'expected check_violation for total mismatch';
  exception when check_violation then null;
  end;

  -- Sender mismatch requires an explanation.
  begin
    insert into public.scope_requests (client_id, contract_id, inbound_email_id, sender_mismatch, sender_mismatch_detail)
    values ('00000000-0000-4000-8000-000000000101', '00000000-0000-4000-8000-000000000201',
            '10000000-0000-4000-8000-000000000004', true, null);
    raise exception 'expected check_violation for sender mismatch without detail';
  exception when check_violation then null;
  end;

  -- A decision and its timestamp must be recorded together.
  begin
    insert into public.scope_requests (client_id, contract_id, inbound_email_id, decision)
    values ('00000000-0000-4000-8000-000000000101', '00000000-0000-4000-8000-000000000201',
            '10000000-0000-4000-8000-000000000004', 'quote');
    raise exception 'expected check_violation for decision without decided_at';
  exception when check_violation then null;
  end;

  -- Priced line: line_total must equal quantity * unit_price.
  begin
    insert into public.scope_request_items (scope_request_id, line_no, sku, description, quantity, unit_price_cents, line_total_cents, pricing_status)
    values ('10000000-0000-4000-8000-000000000101', 9, 'LANDING-PAGE', 'Bad math', 2, 35000, 35000, 'priced');
    raise exception 'expected check_violation for line total mismatch';
  exception when check_violation then null;
  end;

  -- Priced line requires a listed SKU.
  begin
    insert into public.scope_request_items (scope_request_id, line_no, description, quantity, unit_price_cents, line_total_cents, pricing_status)
    values ('10000000-0000-4000-8000-000000000101', 9, 'Unlisted priced', 1, 100, 100, 'priced');
    raise exception 'expected check_violation for priced item without sku';
  exception when check_violation then null;
  end;

  -- Manual-pricing items must not carry a price.
  begin
    insert into public.scope_request_items (scope_request_id, line_no, description, quantity, unit_price_cents, pricing_status)
    values ('10000000-0000-4000-8000-000000000101', 9, 'Manual with price', 1, 100, 'manual_pricing_required');
    raise exception 'expected check_violation for manual item with a price';
  exception when check_violation then null;
  end;

  -- Included items must not carry a price or SKU.
  begin
    insert into public.scope_request_items (scope_request_id, line_no, sku, description, quantity, pricing_status, in_scope)
    values ('10000000-0000-4000-8000-000000000101', 9, 'LANDING-PAGE', 'Included with sku', 1, 'included', true);
    raise exception 'expected check_violation for included item with sku';
  exception when check_violation then null;
  end;

  -- Quantity must be positive.
  begin
    insert into public.scope_request_items (scope_request_id, line_no, sku, description, quantity, unit_price_cents, line_total_cents, pricing_status)
    values ('10000000-0000-4000-8000-000000000101', 9, 'LANDING-PAGE', 'Zero qty', 0, 35000, 0, 'priced');
    raise exception 'expected check_violation for zero quantity';
  exception when check_violation then null;
  end;

  -- Manual-priced (unlisted, human-priced) items need a consistent total.
  begin
    insert into public.scope_request_items (scope_request_id, line_no, description, quantity, unit_price_cents, line_total_cents, pricing_status)
    values ('10000000-0000-4000-8000-000000000101', 9, 'Manual priced, bad math', 2, 20000, 20000, 'manual_priced');
    raise exception 'expected check_violation for manual_priced total mismatch';
  exception when check_violation then null;
  end;

  -- Manual-priced items must not carry a rate-card SKU.
  begin
    insert into public.scope_request_items (scope_request_id, line_no, sku, description, quantity, unit_price_cents, line_total_cents, pricing_status)
    values ('10000000-0000-4000-8000-000000000101', 9, 'LANDING-PAGE', 'Manual priced with sku', 1, 20000, 20000, 'manual_priced');
    raise exception 'expected check_violation for manual_priced item with sku';
  exception when check_violation then null;
  end;

  -- Invalid email format.
  begin
    insert into public.inbound_emails (provider, rfc_message_id, from_email, to_email, subject, body_text)
    values ('console', '<bad-email@test>', 'not-an-email', 'studio@scope-to-revenue.example', 'Bad', 'body');
    raise exception 'expected check_violation for invalid email';
  exception when check_violation then null;
  end;
end $$;

-- A valid manual_priced item is accepted (human priced an unlisted item).
insert into public.scope_request_items (
  scope_request_id, line_no, sku, description, quantity, unit_price_cents, line_total_cents, pricing_status, in_scope, clause_ref
) values (
  '10000000-0000-4000-8000-000000000101', 4, null, 'Podcast episode edit (human quote)', 2, 20000, 40000, 'manual_priced', false, '2.1'
);
do $$
begin
  perform pg_temp.assert_eq(
    (select line_total_cents from public.scope_request_items where scope_request_id = '10000000-0000-4000-8000-000000000101' and line_no = 4),
    40000,
    'valid manual_priced line total'
  );
end $$;
delete from public.scope_request_items
where scope_request_id = '10000000-0000-4000-8000-000000000101' and line_no = 4;

-- ===========================================================================
-- 6. Second request: sender mismatch + decision recorded (Goodwill)
-- ===========================================================================
insert into public.scope_requests (
  id, client_id, contract_id, inbound_email_id, status, sender_mismatch, sender_mismatch_detail,
  has_manual_items, subtotal_cents, rush_fee_cents, total_cents, decision, decided_by, decided_at
) values (
  '10000000-0000-4000-8000-000000000102',
  '00000000-0000-4000-8000-000000000101',
  '00000000-0000-4000-8000-000000000201',
  '10000000-0000-4000-8000-000000000003',
  'draft_staged', true, 'From address does not match contract signatory',
  false, 35000, 8750, 43750, 'absorb', 'owner@scope-to-revenue.example', now()
);

-- ===========================================================================
-- 7. Revenue ledger + revenue_summary view
--    * Goodwill and Park still log the full list price.
--    * Only the latest value-bearing event per request counts (no double count
--      when a quote becomes approved).
-- ===========================================================================
insert into public.revenue_log (client_id, scope_request_id, event_type, category, list_value_cents, quoted_cents, rush_fee_cents)
values
  ('00000000-0000-4000-8000-000000000101', '10000000-0000-4000-8000-000000000101', 'request_audited', 'revenue_at_risk', 43750, 0, 8750),
  ('00000000-0000-4000-8000-000000000101', '10000000-0000-4000-8000-000000000101', 'decision_quote', 'quoted', 43750, 43750, 8750),
  ('00000000-0000-4000-8000-000000000101', '10000000-0000-4000-8000-000000000102', 'decision_absorb', 'absorbed_goodwill', 43750, 0, 8750);

do $$
declare
  s record;
begin
  select * into s from public.revenue_summary where currency = 'USD';
  perform pg_temp.assert_eq(s.revenue_protected_cents, 87500, 'protected = quoted + goodwill, full list value');
  perform pg_temp.assert_eq(s.quoted_cents, 43750, 'quoted total');
  perform pg_temp.assert_eq(s.approved_cents, 0, 'approved total before approval');
  perform pg_temp.assert_eq(s.absorbed_goodwill_cents, 43750, 'goodwill logs full list value');
  perform pg_temp.assert_eq(s.parked_cents, 0, 'parked total');
  perform pg_temp.assert_eq(s.declined_cents, 0, 'declined total');
  perform pg_temp.assert_eq(s.protected_request_count, 2, 'protected request count');
end $$;

insert into public.revenue_log (client_id, scope_request_id, event_type, category, list_value_cents, quoted_cents, rush_fee_cents)
values
  ('00000000-0000-4000-8000-000000000101', '10000000-0000-4000-8000-000000000101', 'client_approved', 'approved', 43750, 43750, 8750);

do $$
declare
  s record;
begin
  select * into s from public.revenue_summary where currency = 'USD';
  perform pg_temp.assert_eq(s.revenue_protected_cents, 87500, 'protected unchanged after approval');
  perform pg_temp.assert_eq(s.quoted_cents, 0, 'moved out of quoted');
  perform pg_temp.assert_eq(s.approved_cents, 43750, 'moved into approved');
  perform pg_temp.assert_eq(s.absorbed_goodwill_cents, 43750, 'goodwill unchanged');
  perform pg_temp.assert_eq(s.protected_request_count, 2, 'count unchanged after approval');
end $$;

-- ===========================================================================
-- 8. Ledger is protected from request deletion
-- ===========================================================================
do $$
begin
  begin
    delete from public.scope_requests where id = '10000000-0000-4000-8000-000000000101';
    raise exception 'expected foreign_key_violation deleting a request with ledger rows';
  exception when foreign_key_violation then null;
  end;
end $$;

rollback;
