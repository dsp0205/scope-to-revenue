-- Scope-to-Revenue — 0003: LLM spend guard ledger (Step 3)
--
-- Every LLM extraction records its token usage and an integer micro-USD cost
-- (1 USD = 1,000,000 micros; no floats). Before any model call the extractor
-- sums today's (UTC) cost and refuses to call when the daily cap is reached.

create table public.llm_spend_log (
  id uuid primary key default gen_random_uuid(),
  entry_no bigint generated always as identity,
  model text not null,
  input_tokens integer not null default 0,
  output_tokens integer not null default 0,
  cost_micros bigint not null default 0,
  created_at timestamptz not null default now(),
  constraint llm_spend_log_entry_no_key unique (entry_no),
  constraint llm_spend_log_tokens_nonnegative
    check (input_tokens >= 0 and output_tokens >= 0),
  constraint llm_spend_log_cost_nonnegative check (cost_micros >= 0)
);

create index llm_spend_log_created_at_idx on public.llm_spend_log (created_at desc);

alter table public.llm_spend_log enable row level security;

comment on table public.llm_spend_log is
  'Append-only LLM usage ledger. Daily UTC sum is compared to LLM_DAILY_SPEND_CAP_USD before any model call.';
