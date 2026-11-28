-- JARVIS core schema: memory, knowledge graph, audit trail, provider metrics.
-- Every table is protected by row level security. The backend talks to PostgREST
-- with the service role key (which bypasses RLS); phones talk to the edge worker,
-- which uses the same service key server-side, never in the app.

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- shared helpers
-- ---------------------------------------------------------------------------
create or replace function public.jarvis_touch_updated_at()
returns trigger
language plpgsql
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

-- ---------------------------------------------------------------------------
-- jarvis_memory: compressed context, tags, optional embeddings, phi weights
-- ---------------------------------------------------------------------------
create table if not exists public.jarvis_memory (
    id               uuid primary key default gen_random_uuid(),
    namespace        text not null default 'default',
    owner            uuid default auth.uid() references auth.users (id) on delete cascade,
    kind             text not null default 'episodic'
                     check (kind in ('episodic', 'semantic', 'preference', 'fact', 'note', 'procedural')),
    checksum         text not null,
    content          text not null,
    content_encoding text not null default 'zlib+base64'
                     check (content_encoding in ('zlib+base64', 'gzip+base64', 'plain')),
    preview          text,
    tags             text[] not null default '{}',
    embedding        double precision[],
    importance       real not null default 0.5 check (importance >= 0 and importance <= 1),
    phi_weight       real not null default 1.0 check (phi_weight >= 0),
    hits             integer not null default 0 check (hits >= 0),
    source           text not null default 'jarvis',
    created_at       timestamptz not null default now(),
    last_used_at     timestamptz not null default now(),
    updated_at       timestamptz not null default now(),
    constraint jarvis_memory_namespace_checksum_key unique (namespace, checksum)
);

create index if not exists jarvis_memory_namespace_created_idx
    on public.jarvis_memory (namespace, created_at desc);
create index if not exists jarvis_memory_namespace_weight_idx
    on public.jarvis_memory (namespace, phi_weight desc);
create index if not exists jarvis_memory_tags_idx
    on public.jarvis_memory using gin (tags);
create index if not exists jarvis_memory_owner_idx
    on public.jarvis_memory (owner);

drop trigger if exists jarvis_memory_touch on public.jarvis_memory;
create trigger jarvis_memory_touch
    before update on public.jarvis_memory
    for each row execute function public.jarvis_touch_updated_at();

-- ---------------------------------------------------------------------------
-- jarvis_graph_nodes / jarvis_graph_edges: the topology from core/graph.py
-- ---------------------------------------------------------------------------
create table if not exists public.jarvis_graph_nodes (
    id         uuid primary key default gen_random_uuid(),
    namespace  text not null default 'default',
    owner      uuid default auth.uid() references auth.users (id) on delete cascade,
    node_id    text not null,
    kind       text not null default 'concept',
    label      text not null default '',
    weight     real not null default 1.0 check (weight > 0),
    meta       jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint jarvis_graph_nodes_namespace_node_key unique (namespace, node_id)
);

create index if not exists jarvis_graph_nodes_kind_idx
    on public.jarvis_graph_nodes (namespace, kind);
create index if not exists jarvis_graph_nodes_meta_idx
    on public.jarvis_graph_nodes using gin (meta);

drop trigger if exists jarvis_graph_nodes_touch on public.jarvis_graph_nodes;
create trigger jarvis_graph_nodes_touch
    before update on public.jarvis_graph_nodes
    for each row execute function public.jarvis_touch_updated_at();

create table if not exists public.jarvis_graph_edges (
    id         uuid primary key default gen_random_uuid(),
    namespace  text not null default 'default',
    owner      uuid default auth.uid() references auth.users (id) on delete cascade,
    source_id  text not null,
    target_id  text not null,
    kind       text not null default 'related',
    weight     real not null default 1.0 check (weight > 0),
    created_at timestamptz not null default now(),
    constraint jarvis_graph_edges_unique_edge unique (namespace, source_id, target_id, kind),
    constraint jarvis_graph_edges_source_fk
        foreign key (namespace, source_id)
        references public.jarvis_graph_nodes (namespace, node_id) on delete cascade,
    constraint jarvis_graph_edges_target_fk
        foreign key (namespace, target_id)
        references public.jarvis_graph_nodes (namespace, node_id) on delete cascade
);

create index if not exists jarvis_graph_edges_source_idx
    on public.jarvis_graph_edges (namespace, source_id);
create index if not exists jarvis_graph_edges_target_idx
    on public.jarvis_graph_edges (namespace, target_id);

-- ---------------------------------------------------------------------------
-- jarvis_audit_logs: one row per tool execution, credentials already redacted
-- ---------------------------------------------------------------------------
create table if not exists public.jarvis_audit_logs (
    id          bigserial primary key,
    namespace   text not null default 'default',
    owner       uuid default auth.uid() references auth.users (id) on delete cascade,
    actor       text not null default 'jarvis',
    tool        text not null,
    provider    text,
    argv        text[] not null default '{}',
    redacted    boolean not null default true,
    ok          boolean,
    exit_code   integer,
    duration_ms integer check (duration_ms is null or duration_ms >= 0),
    error       text,
    request_id  text,
    created_at  timestamptz not null default now()
);

create index if not exists jarvis_audit_logs_created_idx
    on public.jarvis_audit_logs (namespace, created_at desc);
create index if not exists jarvis_audit_logs_tool_idx
    on public.jarvis_audit_logs (tool, created_at desc);

-- ---------------------------------------------------------------------------
-- provider_metrics: free-tier usage per provider per day
-- ---------------------------------------------------------------------------
create table if not exists public.provider_metrics (
    id               uuid primary key default gen_random_uuid(),
    namespace        text not null default 'default',
    owner            uuid default auth.uid() references auth.users (id) on delete cascade,
    provider         text not null,
    provider_kind    text not null default 'model'
                     check (provider_kind in ('model', 'api', 'tts', 'asr', 'tool')),
    day              date not null default current_date,
    calls            bigint not null default 0 check (calls >= 0),
    successes        bigint not null default 0 check (successes >= 0),
    failures         bigint not null default 0 check (failures >= 0),
    total_tokens     bigint not null default 0 check (total_tokens >= 0),
    total_latency_ms bigint not null default 0 check (total_latency_ms >= 0),
    cost_tier        text not null default 'free'
                     check (cost_tier in ('free', 'free_quota', 'paid')),
    last_error       text,
    updated_at       timestamptz not null default now(),
    constraint provider_metrics_unique_day unique (namespace, provider, provider_kind, day)
);

create index if not exists provider_metrics_day_idx
    on public.provider_metrics (namespace, day desc);

drop trigger if exists provider_metrics_touch on public.provider_metrics;
create trigger provider_metrics_touch
    before update on public.provider_metrics
    for each row execute function public.jarvis_touch_updated_at();

-- Atomic counter used by the backend and the edge worker. Keeping it in SQL
-- avoids read-modify-write races between two devices on the same day.
create or replace function public.jarvis_record_provider_call(
    p_provider     text,
    p_kind         text default 'model',
    p_ok           boolean default true,
    p_latency_ms   integer default 0,
    p_tokens       integer default 0,
    p_cost_tier    text default 'free',
    p_error        text default null,
    p_namespace    text default 'default'
)
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
    insert into public.provider_metrics (namespace, provider, provider_kind, day, cost_tier)
    values (p_namespace, p_provider, p_kind, current_date, coalesce(p_cost_tier, 'free'))
    on conflict (namespace, provider, provider_kind, day) do nothing;

    update public.provider_metrics
       set calls            = calls + 1,
           successes        = successes + case when p_ok then 1 else 0 end,
           failures         = failures + case when p_ok then 0 else 1 end,
           total_tokens     = total_tokens + greatest(coalesce(p_tokens, 0), 0),
           total_latency_ms = total_latency_ms + greatest(coalesce(p_latency_ms, 0), 0),
           cost_tier        = coalesce(p_cost_tier, cost_tier),
           last_error       = case when p_ok then last_error else p_error end,
           updated_at       = now()
     where namespace = p_namespace
       and provider = p_provider
       and provider_kind = p_kind
       and day = current_date;
end;
$$;

revoke all on function public.jarvis_record_provider_call(text, text, boolean, integer, integer, text, text, text) from public;
grant execute on function public.jarvis_record_provider_call(text, text, boolean, integer, integer, text, text, text) to service_role;

-- Drops memories that decayed below a usable weight, for low-storage devices.
create or replace function public.jarvis_prune_memory(
    p_namespace   text default 'default',
    p_min_weight  real default 0.05,
    p_max_age_days integer default 180
)
returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
    removed integer;
begin
    with gone as (
        delete from public.jarvis_memory
         where namespace = p_namespace
           and phi_weight < p_min_weight
           and created_at < now() - make_interval(days => greatest(p_max_age_days, 1))
        returning 1
    )
    select count(*) into removed from gone;
    return coalesce(removed, 0);
end;
$$;

revoke all on function public.jarvis_prune_memory(text, real, integer) from public;
grant execute on function public.jarvis_prune_memory(text, real, integer) to service_role;

-- ---------------------------------------------------------------------------
-- row level security
-- ---------------------------------------------------------------------------
alter table public.jarvis_memory       enable row level security;
alter table public.jarvis_graph_nodes  enable row level security;
alter table public.jarvis_graph_edges  enable row level security;
alter table public.jarvis_audit_logs   enable row level security;
alter table public.provider_metrics    enable row level security;

-- jarvis_memory
drop policy if exists jarvis_memory_select_own on public.jarvis_memory;
create policy jarvis_memory_select_own on public.jarvis_memory
    for select to authenticated using (owner = auth.uid());

drop policy if exists jarvis_memory_insert_own on public.jarvis_memory;
create policy jarvis_memory_insert_own on public.jarvis_memory
    for insert to authenticated with check (owner = auth.uid());

drop policy if exists jarvis_memory_update_own on public.jarvis_memory;
create policy jarvis_memory_update_own on public.jarvis_memory
    for update to authenticated using (owner = auth.uid()) with check (owner = auth.uid());

drop policy if exists jarvis_memory_delete_own on public.jarvis_memory;
create policy jarvis_memory_delete_own on public.jarvis_memory
    for delete to authenticated using (owner = auth.uid());

-- jarvis_graph_nodes
drop policy if exists jarvis_graph_nodes_select_own on public.jarvis_graph_nodes;
create policy jarvis_graph_nodes_select_own on public.jarvis_graph_nodes
    for select to authenticated using (owner = auth.uid());

drop policy if exists jarvis_graph_nodes_write_own on public.jarvis_graph_nodes;
create policy jarvis_graph_nodes_write_own on public.jarvis_graph_nodes
    for insert to authenticated with check (owner = auth.uid());

drop policy if exists jarvis_graph_nodes_update_own on public.jarvis_graph_nodes;
create policy jarvis_graph_nodes_update_own on public.jarvis_graph_nodes
    for update to authenticated using (owner = auth.uid()) with check (owner = auth.uid());

drop policy if exists jarvis_graph_nodes_delete_own on public.jarvis_graph_nodes;
create policy jarvis_graph_nodes_delete_own on public.jarvis_graph_nodes
    for delete to authenticated using (owner = auth.uid());

-- jarvis_graph_edges
drop policy if exists jarvis_graph_edges_select_own on public.jarvis_graph_edges;
create policy jarvis_graph_edges_select_own on public.jarvis_graph_edges
    for select to authenticated using (owner = auth.uid());

drop policy if exists jarvis_graph_edges_write_own on public.jarvis_graph_edges;
create policy jarvis_graph_edges_write_own on public.jarvis_graph_edges
    for insert to authenticated with check (owner = auth.uid());

drop policy if exists jarvis_graph_edges_update_own on public.jarvis_graph_edges;
create policy jarvis_graph_edges_update_own on public.jarvis_graph_edges
    for update to authenticated using (owner = auth.uid()) with check (owner = auth.uid());

drop policy if exists jarvis_graph_edges_delete_own on public.jarvis_graph_edges;
create policy jarvis_graph_edges_delete_own on public.jarvis_graph_edges
    for delete to authenticated using (owner = auth.uid());

-- jarvis_audit_logs: append-only for the owner, no update or delete policy at all
drop policy if exists jarvis_audit_logs_select_own on public.jarvis_audit_logs;
create policy jarvis_audit_logs_select_own on public.jarvis_audit_logs
    for select to authenticated using (owner = auth.uid());

drop policy if exists jarvis_audit_logs_insert_own on public.jarvis_audit_logs;
create policy jarvis_audit_logs_insert_own on public.jarvis_audit_logs
    for insert to authenticated with check (owner = auth.uid());

-- provider_metrics
drop policy if exists provider_metrics_select_own on public.provider_metrics;
create policy provider_metrics_select_own on public.provider_metrics
    for select to authenticated using (owner = auth.uid());

drop policy if exists provider_metrics_insert_own on public.provider_metrics;
create policy provider_metrics_insert_own on public.provider_metrics
    for insert to authenticated with check (owner = auth.uid());

drop policy if exists provider_metrics_update_own on public.provider_metrics;
create policy provider_metrics_update_own on public.provider_metrics
    for update to authenticated using (owner = auth.uid()) with check (owner = auth.uid());

-- ---------------------------------------------------------------------------
-- privileges
-- Supabase grants these by default through ALTER DEFAULT PRIVILEGES; stating
-- them keeps the migration portable to a plain PostgreSQL instance and makes
-- the intended trust boundary readable. anon gets nothing: the edge worker
-- holds the service key server-side, the app never does.
-- ---------------------------------------------------------------------------
grant usage on schema public to authenticated, service_role;

grant select, insert, update, delete on public.jarvis_memory to authenticated;
grant select, insert, update, delete on public.jarvis_graph_nodes to authenticated;
grant select, insert, update, delete on public.jarvis_graph_edges to authenticated;
grant select, insert on public.jarvis_audit_logs to authenticated;
grant select, insert, update on public.provider_metrics to authenticated;

grant all on public.jarvis_memory to service_role;
grant all on public.jarvis_graph_nodes to service_role;
grant all on public.jarvis_graph_edges to service_role;
grant all on public.jarvis_audit_logs to service_role;
grant all on public.provider_metrics to service_role;

grant usage, select on sequence public.jarvis_audit_logs_id_seq to authenticated, service_role;

-- ---------------------------------------------------------------------------
-- scheduled housekeeping (needs pg_cron; skipped when the extension is absent)
-- ---------------------------------------------------------------------------
do $$
begin
    if exists (select 1 from pg_extension where extname = 'pg_cron') then
        perform cron.schedule(
            'jarvis_prune_memory_daily',
            '17 3 * * *',
            $cron$ select public.jarvis_prune_memory('default', 0.05, 180); $cron$
        );
    end if;
end;
$$;
