--
-- PostgreSQL database dump
--


-- Dumped from database version 16.15 (Debian 16.15-1.pgdg12+2)
-- Dumped by pg_dump version 16.15 (Debian 16.15-1.pgdg12+2)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: pg_trgm; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;


--
-- Name: EXTENSION pg_trgm; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pg_trgm IS 'text similarity measurement and index searching based on trigrams';


--
-- Name: vector; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;


--
-- Name: EXTENSION vector; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION vector IS 'vector data type and ivfflat and hnsw access methods';


--
-- Name: source_revision_guard(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.source_revision_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF NEW.content IS DISTINCT FROM OLD.content
       OR NEW.revision_hash IS DISTINCT FROM OLD.revision_hash
       OR NEW.source_object_id IS DISTINCT FROM OLD.source_object_id
       OR NEW.metadata IS DISTINCT FROM OLD.metadata
       OR NEW.recorded_at IS DISTINCT FROM OLD.recorded_at
       OR (OLD.lineage_parent_revision_id IS NOT NULL
           AND NEW.lineage_parent_revision_id IS DISTINCT FROM OLD.lineage_parent_revision_id) THEN
        RAISE EXCEPTION 'source_revision % is immutable except lifecycle', OLD.id;
    END IF;
    RETURN NEW;
END $$;


--
-- Name: source_revision_no_delete(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.source_revision_no_delete() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF current_setting('nmos.delete_conversation', true) IS NOT NULL
       AND current_setting('nmos.delete_conversation', true) <> ''
       AND EXISTS (SELECT 1 FROM source_object so WHERE so.id = OLD.source_object_id
                     AND so.conversation_id = current_setting('nmos.delete_conversation', true)::uuid) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'source_revision rows are never deleted';
END $$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: active_membership; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.active_membership (
    commit_id uuid NOT NULL,
    "position" integer NOT NULL,
    source_revision_id uuid NOT NULL,
    window_hash text,
    turn integer,
    turn_hash text
);


--
-- Name: app_config; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.app_config (
    key text NOT NULL,
    value jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: assertion; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.assertion (
    id bigint NOT NULL,
    extraction_id uuid NOT NULL,
    source_revision_id uuid NOT NULL,
    subject text NOT NULL,
    subject_type text,
    predicate text NOT NULL,
    object text,
    object_type text,
    value text,
    epistemic text DEFAULT 'stated'::text NOT NULL,
    confidence real,
    evidence text,
    status text NOT NULL,
    reason text,
    known_by text[],
    hidden_from text[],
    knowledge text DEFAULT 'unknown'::text NOT NULL,
    polarity text DEFAULT 'positive'::text NOT NULL,
    modality text DEFAULT 'actual'::text NOT NULL,
    source text,
    asserted_by text,
    salience text,
    participants jsonb,
    outcome text,
    because text,
    feeling jsonb,
    when_happened text,
    address_condition jsonb,
    condition jsonb,
    guise text,
    item_kind text,
    knowledge_scope text,
    CONSTRAINT assertion_address_condition_check CHECK (((address_condition IS NULL) OR ((jsonb_typeof(address_condition) = 'object'::text) AND COALESCE(((address_condition ->> 'scope'::text) = ANY (ARRAY['public'::text, 'private'::text, 'situational'::text, 'all'::text])), false) AND (((address_condition ->> 'scope'::text) <> 'situational'::text) OR COALESCE(((jsonb_typeof((address_condition -> 'when'::text)) = 'string'::text) AND ((char_length(btrim((address_condition ->> 'when'::text))) >= 1) AND (char_length(btrim((address_condition ->> 'when'::text))) <= 60))), false)) AND (((address_condition ->> 'scope'::text) <> 'all'::text) OR ((address_condition -> 'when'::text) IS NULL) OR (jsonb_typeof((address_condition -> 'when'::text)) = 'null'::text)) AND (((address_condition -> 'when'::text) IS NULL) OR (jsonb_typeof((address_condition -> 'when'::text)) = 'null'::text) OR COALESCE(((jsonb_typeof((address_condition -> 'when'::text)) = 'string'::text) AND ((char_length(btrim((address_condition ->> 'when'::text))) >= 1) AND (char_length(btrim((address_condition ->> 'when'::text))) <= 60))), false))))),
    CONSTRAINT assertion_condition_check CHECK (((condition IS NULL) OR ((jsonb_typeof(condition) = 'object'::text) AND COALESCE(((condition ->> 'scope'::text) = ANY (ARRAY['public'::text, 'private'::text, 'situational'::text, 'all'::text])), false) AND (((condition ->> 'scope'::text) <> 'situational'::text) OR COALESCE(((jsonb_typeof((condition -> 'when'::text)) = 'string'::text) AND ((char_length(btrim((condition ->> 'when'::text))) >= 1) AND (char_length(btrim((condition ->> 'when'::text))) <= 60))), false)) AND (((condition ->> 'scope'::text) <> 'all'::text) OR ((condition -> 'when'::text) IS NULL) OR (jsonb_typeof((condition -> 'when'::text)) = 'null'::text)) AND (((condition -> 'when'::text) IS NULL) OR (jsonb_typeof((condition -> 'when'::text)) = 'null'::text) OR COALESCE(((jsonb_typeof((condition -> 'when'::text)) = 'string'::text) AND ((char_length(btrim((condition ->> 'when'::text))) >= 1) AND (char_length(btrim((condition ->> 'when'::text))) <= 60))), false)) AND (octet_length((condition)::text) <= 1024)))),
    CONSTRAINT assertion_feeling_check CHECK (((feeling IS NULL) OR (jsonb_typeof(feeling) = 'object'::text))),
    CONSTRAINT assertion_guise_check CHECK (((guise IS NULL) OR ((char_length(guise) >= 1) AND (char_length(guise) <= 80)))),
    CONSTRAINT assertion_item_kind_check CHECK (((item_kind IS NULL) OR (item_kind = ANY (ARRAY['unique'::text, 'fungible'::text])))),
    CONSTRAINT assertion_knowledge_check CHECK ((knowledge = ANY (ARRAY['public'::text, 'limited'::text, 'unknown'::text]))),
    CONSTRAINT assertion_knowledge_scope_check CHECK (((knowledge_scope IS NULL) OR (knowledge_scope = ANY (ARRAY['public'::text, 'public_except'::text, 'limited'::text, 'unknown'::text])))),
    CONSTRAINT assertion_modality_check CHECK ((modality = ANY (ARRAY['actual'::text, 'hypothetical'::text, 'dreamed'::text, 'unknown'::text]))),
    CONSTRAINT assertion_participants_check CHECK (((participants IS NULL) OR (jsonb_typeof(participants) = 'array'::text))),
    CONSTRAINT assertion_polarity_check CHECK ((polarity = ANY (ARRAY['positive'::text, 'negative'::text]))),
    CONSTRAINT assertion_salience_check CHECK ((salience = ANY (ARRAY['major'::text, 'minor'::text, 'scene'::text, 'arc'::text, 'lasting'::text]))),
    CONSTRAINT assertion_source_check CHECK ((source = ANY (ARRAY['narration'::text, 'character_claim'::text]))),
    CONSTRAINT assertion_status_check CHECK ((status = ANY (ARRAY['valid'::text, 'pending'::text]))),
    CONSTRAINT assertion_when_happened_check CHECK (((when_happened IS NULL) OR ((char_length(when_happened) >= 1) AND (char_length(when_happened) <= 80))))
);


--
-- Name: assertion_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.assertion ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.assertion_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: canon_applied; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.canon_applied (
    conversation_id uuid NOT NULL,
    manifest_id text NOT NULL,
    applied_at timestamp with time zone DEFAULT now() NOT NULL,
    observed_at timestamp with time zone
);


--
-- Name: canon_manifest; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.canon_manifest (
    conversation_id uuid NOT NULL,
    id text NOT NULL,
    entries jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: conversation; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.conversation (
    id uuid NOT NULL,
    host text NOT NULL,
    host_character_ref text,
    host_chat_ref text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    branched_from_conversation_id uuid,
    branched_from_host_chat_ref text,
    branched_from_message_ref text,
    head_commit_id uuid,
    head_manifest_hash text,
    host_character_name text,
    host_chat_name text,
    host_persona_name text,
    memory_strict boolean DEFAULT false NOT NULL,
    memory_narrator text,
    canon_manifest_id text,
    canon_observed_at timestamp with time zone,
    replies_only boolean DEFAULT false NOT NULL,
    branch_inherit jsonb,
    CONSTRAINT conversation_branch_inherit_check CHECK (((branch_inherit IS NULL) OR (jsonb_typeof(branch_inherit) = 'object'::text))),
    CONSTRAINT conversation_memory_narrator_check CHECK (((memory_narrator IS NULL) OR ((length(memory_narrator) >= 1) AND (length(memory_narrator) <= 60))))
);


--
-- Name: conversation_carry; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.conversation_carry (
    id uuid NOT NULL,
    target_conversation_id uuid NOT NULL,
    source_conversation_id uuid NOT NULL,
    mode text NOT NULL,
    entity_names jsonb DEFAULT '[]'::jsonb NOT NULL,
    cutoff_commit_id uuid NOT NULL,
    cutoff_position integer NOT NULL,
    cutoff_turn integer,
    generations jsonb,
    snapshot jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    removed_at timestamp with time zone,
    inherited_from uuid,
    CONSTRAINT conversation_carry_check CHECK ((target_conversation_id <> source_conversation_id)),
    CONSTRAINT conversation_carry_entity_names_check CHECK ((jsonb_typeof(entity_names) = 'array'::text)),
    CONSTRAINT conversation_carry_mode_check CHECK ((mode = ANY (ARRAY['continue'::text, 'regression'::text]))),
    CONSTRAINT conversation_carry_snapshot_check CHECK ((jsonb_typeof(snapshot) = 'object'::text))
);


--
-- Name: entity_link; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.entity_link (
    id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    entity_type text NOT NULL,
    name text NOT NULL,
    same_as text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    removed_at timestamp with time zone,
    inherited_from uuid,
    CONSTRAINT entity_link_entity_type_check CHECK ((entity_type = ANY (ARRAY['character'::text, 'place'::text, 'item'::text, 'group'::text, 'concept'::text])))
);


--
-- Name: extraction; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.extraction (
    id uuid NOT NULL,
    source_revision_id uuid NOT NULL,
    window_hash text NOT NULL,
    compiler_version text NOT NULL,
    model text NOT NULL,
    raw jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    extractor_key text,
    coverage jsonb,
    members uuid[],
    discarded_at timestamp with time zone,
    hints jsonb,
    usage jsonb,
    speakers jsonb,
    story_clock text
);


--
-- Name: host_observation; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.host_observation (
    id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    kind text NOT NULL,
    manifest_hash text,
    idempotency_key text NOT NULL,
    observed_at timestamp with time zone DEFAULT now() NOT NULL,
    raw_manifest jsonb NOT NULL,
    CONSTRAINT host_observation_kind_check CHECK ((kind = ANY (ARRAY['manifest'::text, 'output'::text])))
);


--
-- Name: job; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.job (
    id bigint NOT NULL,
    kind text NOT NULL,
    dedupe_key text NOT NULL,
    conversation_id uuid NOT NULL,
    payload jsonb NOT NULL,
    priority integer DEFAULT 100 NOT NULL,
    status text DEFAULT 'queued'::text NOT NULL,
    attempts integer DEFAULT 0 NOT NULL,
    run_after timestamp with time zone DEFAULT now() NOT NULL,
    locked_at timestamp with time zone,
    last_error text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT job_status_check CHECK ((status = ANY (ARRAY['queued'::text, 'running'::text, 'done'::text, 'obsolete'::text, 'dead'::text])))
);


--
-- Name: job_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.job ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.job_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: model_call; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.model_call (
    id uuid NOT NULL,
    at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    kind text NOT NULL,
    conversation_id uuid,
    job_id bigint,
    generation text,
    model text NOT NULL,
    endpoint text NOT NULL,
    outcome text NOT NULL,
    http_status integer,
    ms integer NOT NULL,
    usage jsonb,
    error text,
    CONSTRAINT model_call_error_check CHECK (((error IS NULL) OR (char_length(error) <= 300))),
    CONSTRAINT model_call_kind_check CHECK ((kind = ANY (ARRAY['extract'::text, 'reveal'::text, 'summarize'::text, 'canon'::text, 'embed'::text, 'note'::text, 'test'::text]))),
    CONSTRAINT model_call_outcome_check CHECK ((outcome = ANY (ARRAY['ok'::text, 'http'::text, 'timeout'::text, 'transport'::text, 'bad_reply'::text])))
);


--
-- Name: observation_base; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.observation_base (
    observation_id uuid NOT NULL,
    conversation_id uuid NOT NULL
);


--
-- Name: owner_repair; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.owner_repair (
    id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    kind text NOT NULL,
    target jsonb NOT NULL,
    value jsonb DEFAULT '{}'::jsonb NOT NULL,
    note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    removed_at timestamp with time zone,
    batch_id uuid,
    inherited_from uuid,
    anchor jsonb,
    anchored_at timestamp with time zone,
    CONSTRAINT owner_repair_kind_check CHECK ((kind = ANY (ARRAY['thread_close'::text, 'thread_reopen'::text, 'secret_found_out'::text, 'secret_keep'::text, 'fact_retract'::text, 'fact_correct'::text, 'name_split'::text, 'fact_lock'::text, 'fact_restore'::text, 'state_dismiss'::text, 'entity_exclude'::text, 'entity_pin'::text, 'fact_add'::text, 'told_retract'::text, 'fact_hidden'::text, 'attention_dismiss'::text, 'entity_note'::text])))
);


--
-- Name: projection_generation; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.projection_generation (
    key text NOT NULL,
    kind text NOT NULL,
    model text NOT NULL,
    endpoint text NOT NULL,
    spec jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    activated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT projection_generation_kind_check CHECK ((kind = ANY (ARRAY['extract'::text, 'embed'::text, 'summarize'::text, 'canon'::text, 'reveal'::text])))
);


--
-- Name: retrieval_trace; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.retrieval_trace (
    id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    commit_id uuid,
    query text NOT NULL,
    candidates jsonb NOT NULL,
    selected jsonb NOT NULL,
    excluded_in_context jsonb NOT NULL,
    token_estimate integer NOT NULL,
    latency_ms jsonb NOT NULL,
    freshness text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    policy text,
    budget_tokens integer,
    upto_position integer,
    previous_ai text,
    in_context jsonb,
    extractor_key text,
    embed_projection text,
    rules_version text,
    recall_options jsonb,
    lines jsonb,
    canon_manifest_id text,
    canon_held jsonb DEFAULT '[]'::jsonb NOT NULL
);


--
-- Name: revision_embedding; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.revision_embedding (
    source_revision_id uuid NOT NULL,
    model text NOT NULL,
    chunk integer NOT NULL,
    dim integer NOT NULL,
    text_start integer NOT NULL,
    text_end integer NOT NULL,
    embedding public.vector NOT NULL,
    projection text NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    usage jsonb
);


--
-- Name: revision_text; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.revision_text (
    source_revision_id uuid NOT NULL,
    normalizer text NOT NULL,
    clean_content text NOT NULL,
    original_chars integer NOT NULL,
    clean_chars integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: schema_migrations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.schema_migrations (
    version text NOT NULL,
    checksum text NOT NULL,
    applied_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: source_object; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.source_object (
    id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    host_logical_id text NOT NULL,
    source_kind text DEFAULT 'message'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: source_revision; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.source_revision (
    id uuid NOT NULL,
    source_object_id uuid NOT NULL,
    revision_hash text NOT NULL,
    content text NOT NULL,
    metadata jsonb NOT NULL,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    lifecycle text NOT NULL,
    lineage_parent_revision_id uuid,
    persona_name text,
    CONSTRAINT source_revision_lifecycle_check CHECK ((lifecycle = ANY (ARRAY['provisional'::text, 'accepted'::text, 'retracted'::text, 'superseded'::text])))
);


--
-- Name: state_observation; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.state_observation (
    id bigint NOT NULL,
    conversation_id uuid NOT NULL,
    source_revision_id uuid NOT NULL,
    rules_version text NOT NULL,
    rule_id text NOT NULL,
    key text NOT NULL,
    value text NOT NULL
);


--
-- Name: state_observation_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.state_observation ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.state_observation_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: summary; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.summary (
    id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    generation text NOT NULL,
    level text NOT NULL,
    window_key text NOT NULL,
    members uuid[] NOT NULL,
    first_turn integer,
    last_turn integer,
    text text NOT NULL,
    raw jsonb NOT NULL,
    coverage jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    discarded_at timestamp with time zone,
    usage jsonb,
    CONSTRAINT summary_level_check CHECK ((level = ANY (ARRAY['scene'::text, 'story'::text])))
);


--
-- Name: worldline_append; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.worldline_append (
    seq bigint NOT NULL,
    commit_id uuid NOT NULL,
    ops jsonb NOT NULL,
    changes jsonb NOT NULL,
    host_observation_id uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: worldline_append_seq_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.worldline_append_seq_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: worldline_append_seq_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.worldline_append_seq_seq OWNED BY public.worldline_append.seq;


--
-- Name: worldline_commit; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.worldline_commit (
    id uuid NOT NULL,
    seq bigint NOT NULL,
    conversation_id uuid NOT NULL,
    parent_commit_ids uuid[] NOT NULL,
    reason text NOT NULL,
    manifest_hash text NOT NULL,
    delta jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    host_observation_id uuid,
    CONSTRAINT worldline_commit_reason_check CHECK ((reason = ANY (ARRAY['import'::text, 'branch'::text, 'edit'::text, 'delete'::text, 'swipe'::text, 'reroll'::text, 'disable'::text, 'reconciliation'::text, 'manual'::text])))
);


--
-- Name: worldline_commit_seq_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.worldline_commit ALTER COLUMN seq ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.worldline_commit_seq_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: worldline_append seq; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worldline_append ALTER COLUMN seq SET DEFAULT nextval('public.worldline_append_seq_seq'::regclass);


--
-- Data for Name: active_membership; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 0, '01a26442-b93f-77d9-b114-72cfcd0be246', NULL, 0, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 1, '01a26442-b941-7b56-a3aa-e8d18389e593', NULL, 0, '1ffd19e5506418952919571dccae356d');
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 2, '01a26442-b942-7f10-9057-2f7097fbf5b6', NULL, 1, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 3, '01a26442-bfd7-7727-b7d0-e0fb0cf96325', NULL, 1, '4d316aaeca44e95af5311931463cec63');
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 4, '01a26442-b972-7edf-a8c1-b06dc31049e8', NULL, 2, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 5, '01a26442-b973-7580-8d65-4c6c3aebb75f', NULL, 2, '3a7dbd4ca4f8e7e8b36c38c90734c7fc');
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 6, '01a26442-b975-7f55-8630-2c4661c78069', NULL, 3, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 7, '01a26442-b975-7cef-aaa7-a857e1005f65', NULL, 3, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 8, '01a26442-c023-7737-be56-1f834429d841', NULL, NULL, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 9, '01a26442-b99f-7b39-9d28-55d431bb1da7', NULL, 3, '01df29224f51441f4c7c74845b1fc287');
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 10, '01a26442-b9a0-7222-87e0-90b4a8575fa4', NULL, 4, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 11, '01a26442-b9a1-76b9-bac4-443687ed7ca7', NULL, 4, 'acd03ad1844da205ebcc042d0421a3b2');
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 12, '01a26442-b9c6-7d55-8c57-6f26f912f176', NULL, 5, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 13, '01a26442-bfd8-7bd7-9d4a-88ddf17b41b4', NULL, 5, '5b33f7defc8d3a6de3c9b65a0888f95a');
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 14, '01a26442-bfd9-724a-8b6b-72d52e8d88f4', NULL, 6, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 15, '01a26442-c024-788e-9235-b0441346e776', NULL, 6, 'd823a67883b36029c27ea3cb9743fcf6');
INSERT INTO public.active_membership VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 16, '01a26442-c025-7a86-9302-be4798605684', NULL, 7, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c638-75b3-9ed8-754c7a5a264c', 0, '01a26442-c62e-711f-9373-2f3225d50bec', NULL, 0, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c638-75b3-9ed8-754c7a5a264c', 1, '01a26442-c62f-750d-b156-be4746feb64f', NULL, 0, 'dc2bb7ddeeba3b9f4ac4320ca7354f3c');
INSERT INTO public.active_membership VALUES ('01a26442-c638-75b3-9ed8-754c7a5a264c', 2, '01a26442-c630-73ed-9093-af2262e36aaa', NULL, 1, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c638-75b3-9ed8-754c7a5a264c', 3, '01a26442-c630-7f08-a982-04aa84a7e4a0', NULL, 1, 'b44878358a8c06db8705d6df8d9f9b64');
INSERT INTO public.active_membership VALUES ('01a26442-c638-75b3-9ed8-754c7a5a264c', 4, '01a26442-c631-7840-a72b-cba3b8169682', NULL, 2, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c638-75b3-9ed8-754c7a5a264c', 5, '01a26442-c632-7473-bbb7-5fbc8ed6fdc4', NULL, 2, '0ff30bd5d0fb35b9f3ff3488dba9d3d8');
INSERT INTO public.active_membership VALUES ('01a26442-c638-75b3-9ed8-754c7a5a264c', 6, '01a26442-c634-71b5-9331-3fffabd6cdf2', NULL, NULL, NULL);
INSERT INTO public.active_membership VALUES ('01a26442-c638-75b3-9ed8-754c7a5a264c', 7, '01a26442-c635-7d4f-908d-2f23ddb28f8a', NULL, 3, NULL);


--
-- Data for Name: app_config; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: assertion; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (1, '01a26442-bf29-79d5-9b29-5b83b3a9f744', '01a26442-b941-7b56-a3aa-e8d18389e593', 'Mina', 'character', 'located_in', 'old chapel', 'place', NULL, 'stated', 0.9, 'Mina is in the old chapel.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (2, '01a26442-bf29-79d5-9b29-5b83b3a9f744', '01a26442-b941-7b56-a3aa-e8d18389e593', 'Mina', 'character', 'possesses', 'brass key', 'item', NULL, 'stated', 0.9, 'Mina has the brass key.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (3, '01a26442-bf4c-7d47-af48-e4cc26838eae', '01a26442-b943-7d29-9090-1101bb0c0155', 'Rin', 'character', 'located_in', 'harbor', 'place', NULL, 'stated', 0.9, 'Rin went to the harbor.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (4, '01a26442-bf4c-7d47-af48-e4cc26838eae', '01a26442-b943-7d29-9090-1101bb0c0155', 'Rin', 'character', 'relationship', 'Mina', 'character', 'sister', 'stated', 0.9, 'Rin is Mina''s sister.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (5, '01a26442-bf68-71ad-91a3-82552c8b0879', '01a26442-b973-7580-8d65-4c6c3aebb75f', 'Mina', 'character', 'promised', 'Takumi', 'character', 'return before the bell rings', 'stated', 0.9, 'Mina promised Takumi to return before the bell rings.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (6, '01a26442-bf9a-76c9-8abc-831fc00a7880', '01a26442-b99f-7b39-9d28-55d431bb1da7', 'Rin', 'character', 'possesses', 'silver compass', 'item', NULL, 'stated', 0.9, 'Rin has the silver compass.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (7, '01a26442-bfb6-7c78-b8e1-f1d59cfe70dd', '01a26442-b9a1-76b9-bac4-443687ed7ca7', 'Mina', 'character', 'located_in', 'bell tower', 'place', NULL, 'stated', 0.9, 'Mina moved to the bell tower.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (8, '01a26442-c41c-7736-b74a-e2802d041fb6', '01a26442-bfd7-7727-b7d0-e0fb0cf96325', 'Rin', 'character', 'located_in', 'lighthouse', 'place', NULL, 'stated', 0.9, 'Rin went to the lighthouse.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (9, '01a26442-c41c-7736-b74a-e2802d041fb6', '01a26442-bfd7-7727-b7d0-e0fb0cf96325', 'Rin', 'character', 'relationship', 'Mina', 'character', 'rival', 'stated', 0.9, 'Rin is Mina''s rival.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (10, '01a26442-c436-7b15-b5fe-14d411cea120', '01a26442-b973-7580-8d65-4c6c3aebb75f', 'Mina', 'character', 'promised', 'Takumi', 'character', 'return before the bell rings', 'stated', 0.9, 'Mina promised Takumi to return before the bell rings.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (11, '01a26442-c45c-777f-b3f7-3c157b7730ad', '01a26442-b99f-7b39-9d28-55d431bb1da7', 'Rin', 'character', 'possesses', 'silver compass', 'item', NULL, 'stated', 0.9, 'Rin has the silver compass.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (12, '01a26442-c473-7ee1-a1d2-68d4c80dbaaa', '01a26442-b9a1-76b9-bac4-443687ed7ca7', 'Mina', 'character', 'located_in', 'bell tower', 'place', NULL, 'stated', 0.9, 'Mina moved to the bell tower.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (13, '01a26442-c4a5-72ae-9d50-c0e23f05625a', '01a26442-c024-788e-9235-b0441346e776', 'Rin', 'character', 'possesses', 'silver compass', 'item', NULL, 'stated', 0.9, 'Rin has the silver compass.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (14, '01a26442-c63d-77ab-9c94-ae79bc4c2a6a', '01a26442-c62f-750d-b156-be4746feb64f', 'Mina', 'character', 'located_in', 'old chapel', 'place', NULL, 'stated', 0.9, 'Mina is in the old chapel.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (15, '01a26442-c63d-77ab-9c94-ae79bc4c2a6a', '01a26442-c62f-750d-b156-be4746feb64f', 'Mina', 'character', 'possesses', 'brass key', 'item', NULL, 'stated', 0.9, 'Mina has the brass key.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (16, '01a26442-c63d-73fb-880d-5a1ff3993f9b', '01a26442-c630-7f08-a982-04aa84a7e4a0', 'Rin', 'character', 'located_in', 'lighthouse', 'place', NULL, 'stated', 0.9, 'Rin went to the lighthouse.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (17, '01a26442-c63d-73fb-880d-5a1ff3993f9b', '01a26442-c630-7f08-a982-04aa84a7e4a0', 'Rin', 'character', 'relationship', 'Mina', 'character', 'rival', 'stated', 0.9, 'Rin is Mina''s rival.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
INSERT INTO public.assertion OVERRIDING SYSTEM VALUE VALUES (18, '01a26442-c63d-7958-85be-a526b4c427e2', '01a26442-c632-7473-bbb7-5fbc8ed6fdc4', 'Mina', 'character', 'promised', 'Takumi', 'character', 'return before the bell rings', 'stated', 0.9, 'Mina promised Takumi to return before the bell rings.', 'valid', NULL, NULL, NULL, 'unknown', 'positive', 'actual', 'narration', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);


--
-- Data for Name: canon_applied; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: canon_manifest; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: conversation; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.conversation VALUES ('01a26442-b936-7121-bb4a-9d83ec98d72b', 'pocketrisu', NULL, 'b3dc5761-7a25-44ec-8f40-4021220d545f', '2026-12-11 08:40:24.116911+00', NULL, NULL, NULL, '01a26442-c028-7168-b309-e926bfd51e41', 'f11eeb0c15e539f6756caedf098cfd361282e6d61c623fc25e1430f40b4365ae', 'Mina', 'Upgrade fixture', 'Takumi', false, NULL, NULL, NULL, false, NULL);
INSERT INTO public.conversation VALUES ('01a26442-c628-7d66-a778-731fcfaff93f', 'pocketrisu', NULL, 'ee941407-9652-430d-86d6-3589cefeba84', '2026-12-11 08:40:27.432026+00', '01a26442-b936-7121-bb4a-9d83ec98d72b', 'b3dc5761-7a25-44ec-8f40-4021220d545f', '91516a8b-00c4-4525-8386-33069849e722', '01a26442-c638-75b3-9ed8-754c7a5a264c', '863c13fffed26d4815d5303c6931aa65a09914c935ba0fbc063bdaa5c813a1d1', 'Mina', 'Upgrade fixture', 'Takumi', false, NULL, NULL, NULL, false, '{"at": "2026-12-11T08:40:27.467536+00:00", "by": "first_sync", "ms": 17.3, "turns": 3, "copied": {"assertions": 5, "extractions": 3, "embedding_chunks": 6}, "origin": "01a26442-b936-7121-bb4a-9d83ec98d72b", "prefix": 6, "status": "done", "last_turn": 2, "origin_head": "01a26442-c028-7168-b309-e926bfd51e41"}');


--
-- Data for Name: conversation_carry; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: entity_link; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: extraction; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.extraction VALUES ('01a26442-bf29-79d5-9b29-5b83b3a9f744', '01a26442-b941-7b56-a3aa-e8d18389e593', '1ffd19e5506418952919571dccae356d', 'extract-v16', 'stub', '{"reply": "{\"assertions\": [{\"subject\": \"Mina\", \"subject_type\": \"character\", \"predicate\": \"located_in\", \"object\": \"old chapel\", \"object_type\": \"place\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Mina is in the old chapel.\", \"modality\": \"actual\"}, {\"subject\": \"Mina\", \"subject_type\": \"character\", \"predicate\": \"possesses\", \"object\": \"brass key\", \"object_type\": \"item\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Mina has the brass key.\", \"modality\": \"actual\"}]}"}', '2026-12-11 08:40:25.641208+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"target_used": 80, "target_chars": 80, "target_messages": 2, "context_messages": 0, "context_truncated": 0}', '{01a26442-b93f-77d9-b114-72cfcd0be246,01a26442-b941-7b56-a3aa-e8d18389e593}', NULL, '{"secrets": [], "threads": [], "entities": [], "promises": []}', '{"ms": 5, "calls": 1}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-bf4c-7d47-af48-e4cc26838eae', '01a26442-b943-7d29-9090-1101bb0c0155', '57991b62e8015210061d3bfc7dd6222b', 'extract-v16', 'stub', '{"reply": "{\"assertions\": [{\"subject\": \"Rin\", \"subject_type\": \"character\", \"predicate\": \"located_in\", \"object\": \"harbor\", \"object_type\": \"place\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Rin went to the harbor.\", \"modality\": \"actual\"}, {\"subject\": \"Rin\", \"subject_type\": \"character\", \"predicate\": \"relationship\", \"object\": \"Mina\", \"object_type\": \"character\", \"value\": \"sister\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Rin is Mina''s sister.\", \"modality\": \"actual\"}]}"}', '2026-12-11 08:40:25.676395+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"target_used": 61, "target_chars": 61, "target_messages": 2, "context_messages": 2, "context_truncated": 0}', '{01a26442-b942-7f10-9057-2f7097fbf5b6,01a26442-b943-7d29-9090-1101bb0c0155}', NULL, '{"secrets": [], "threads": [], "entities": [{"name": "brass key", "type": "item"}, {"name": "Mina", "type": "character"}, {"name": "old chapel", "type": "place"}], "promises": []}', '{"ms": 6, "calls": 1}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-bf68-71ad-91a3-82552c8b0879', '01a26442-b973-7580-8d65-4c6c3aebb75f', '08dbc23f7f0fb00fea194f8477f4f4b0', 'extract-v16', 'stub', '{"reply": "{\"assertions\": [{\"subject\": \"Mina\", \"subject_type\": \"character\", \"predicate\": \"promised\", \"object\": \"Takumi\", \"object_type\": \"character\", \"value\": \"return before the bell rings\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Mina promised Takumi to return before the bell rings.\", \"modality\": \"actual\"}]}"}', '2026-12-11 08:40:25.703972+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"target_used": 87, "target_chars": 87, "target_messages": 2, "context_messages": 4, "context_truncated": 0}', '{01a26442-b972-7edf-a8c1-b06dc31049e8,01a26442-b973-7580-8d65-4c6c3aebb75f}', NULL, '{"secrets": [], "threads": [], "entities": [{"name": "Mina", "type": "character"}, {"name": "Rin", "type": "character"}, {"name": "harbor", "type": "place"}, {"name": "brass key", "type": "item"}, {"name": "old chapel", "type": "place"}], "promises": []}', '{"ms": 6, "calls": 1}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-bf82-75d6-86ea-5be105357519', '01a26442-b975-7cef-aaa7-a857e1005f65', '68421221ab5fbe280744209a06bf45f0', 'extract-v16', 'stub', '{"reply": "{\"assertions\": []}"}', '2026-12-11 08:40:25.729904+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"target_used": 58, "target_chars": 58, "target_messages": 2, "context_messages": 6, "context_truncated": 0}', '{01a26442-b975-7f55-8630-2c4661c78069,01a26442-b975-7cef-aaa7-a857e1005f65}', NULL, '{"secrets": [], "threads": [], "entities": [{"name": "Mina", "type": "character"}, {"name": "Rin", "type": "character"}, {"name": "harbor", "type": "place"}, {"name": "brass key", "type": "item"}, {"name": "old chapel", "type": "place"}], "promises": [{"by": "Mina", "to": "Takumi", "text": "return before the bell rings", "turn": 2}]}', '{"ms": 5, "calls": 1}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-bf9a-76c9-8abc-831fc00a7880', '01a26442-b99f-7b39-9d28-55d431bb1da7', 'd679b84dcca55d911389bc491a4d3eb8', 'extract-v16', 'stub', '{"reply": "{\"assertions\": [{\"subject\": \"Rin\", \"subject_type\": \"character\", \"predicate\": \"possesses\", \"object\": \"silver compass\", \"object_type\": \"item\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Rin has the silver compass.\", \"modality\": \"actual\"}]}"}', '2026-12-11 08:40:25.754256+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"target_used": 78, "target_chars": 78, "target_messages": 2, "context_messages": 6, "context_truncated": 0}', '{01a26442-b99e-764b-8c99-4bbe2b7f873d,01a26442-b99f-7b39-9d28-55d431bb1da7}', NULL, '{"secrets": [], "threads": [], "entities": [{"name": "Mina", "type": "character"}, {"name": "Rin", "type": "character"}, {"name": "harbor", "type": "place"}, {"name": "brass key", "type": "item"}, {"name": "old chapel", "type": "place"}], "promises": [{"by": "Mina", "to": "Takumi", "text": "return before the bell rings", "turn": 2}]}', '{"ms": 5, "calls": 1}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-bfb6-7c78-b8e1-f1d59cfe70dd', '01a26442-b9a1-76b9-bac4-443687ed7ca7', '676891cd4386b10d3fc26827ef0edda9', 'extract-v16', 'stub', '{"reply": "{\"assertions\": [{\"subject\": \"Mina\", \"subject_type\": \"character\", \"predicate\": \"located_in\", \"object\": \"bell tower\", \"object_type\": \"place\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Mina moved to the bell tower.\", \"modality\": \"actual\"}]}"}', '2026-12-11 08:40:25.781603+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"target_used": 54, "target_chars": 54, "target_messages": 2, "context_messages": 6, "context_truncated": 0}', '{01a26442-b9a0-7222-87e0-90b4a8575fa4,01a26442-b9a1-76b9-bac4-443687ed7ca7}', NULL, '{"secrets": [], "threads": [], "entities": [{"name": "silver compass", "type": "item"}, {"name": "Rin", "type": "character"}, {"name": "Mina", "type": "character"}, {"name": "harbor", "type": "place"}, {"name": "brass key", "type": "item"}, {"name": "old chapel", "type": "place"}], "promises": [{"by": "Mina", "to": "Takumi", "text": "return before the bell rings", "turn": 2}]}', '{"ms": 7, "calls": 1}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-c41c-7736-b74a-e2802d041fb6', '01a26442-bfd7-7727-b7d0-e0fb0cf96325', '4d316aaeca44e95af5311931463cec63', 'extract-v16', 'stub', '{"reply": "{\"assertions\": [{\"subject\": \"Rin\", \"subject_type\": \"character\", \"predicate\": \"located_in\", \"object\": \"lighthouse\", \"object_type\": \"place\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Rin went to the lighthouse.\", \"modality\": \"actual\"}, {\"subject\": \"Rin\", \"subject_type\": \"character\", \"predicate\": \"relationship\", \"object\": \"Mina\", \"object_type\": \"character\", \"value\": \"rival\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Rin is Mina''s rival.\", \"modality\": \"actual\"}]}"}', '2026-12-11 08:40:26.908554+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"target_used": 64, "target_chars": 64, "target_messages": 2, "context_messages": 2, "context_truncated": 0}', '{01a26442-b942-7f10-9057-2f7097fbf5b6,01a26442-bfd7-7727-b7d0-e0fb0cf96325}', NULL, '{"secrets": [], "threads": [], "entities": [{"name": "brass key", "type": "item"}, {"name": "Mina", "type": "character"}, {"name": "old chapel", "type": "place"}], "promises": []}', '{"ms": 6, "calls": 1}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-c436-7b15-b5fe-14d411cea120', '01a26442-b973-7580-8d65-4c6c3aebb75f', '3a7dbd4ca4f8e7e8b36c38c90734c7fc', 'extract-v16', 'stub', '{"reply": "{\"assertions\": [{\"subject\": \"Mina\", \"subject_type\": \"character\", \"predicate\": \"promised\", \"object\": \"Takumi\", \"object_type\": \"character\", \"value\": \"return before the bell rings\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Mina promised Takumi to return before the bell rings.\", \"modality\": \"actual\"}]}"}', '2026-12-11 08:40:26.934681+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"target_used": 87, "target_chars": 87, "target_messages": 2, "context_messages": 4, "context_truncated": 0}', '{01a26442-b972-7edf-a8c1-b06dc31049e8,01a26442-b973-7580-8d65-4c6c3aebb75f}', NULL, '{"secrets": [], "threads": [], "entities": [{"name": "Mina", "type": "character"}, {"name": "Rin", "type": "character"}, {"name": "lighthouse", "type": "place"}, {"name": "brass key", "type": "item"}, {"name": "old chapel", "type": "place"}], "promises": []}', '{"ms": 6, "calls": 1}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-c45c-777f-b3f7-3c157b7730ad', '01a26442-b99f-7b39-9d28-55d431bb1da7', '01df29224f51441f4c7c74845b1fc287', 'extract-v16', 'stub', '{"reply": "{\"assertions\": [{\"subject\": \"Rin\", \"subject_type\": \"character\", \"predicate\": \"possesses\", \"object\": \"silver compass\", \"object_type\": \"item\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Rin has the silver compass.\", \"modality\": \"actual\"}]}"}', '2026-12-11 08:40:26.971807+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"target_used": 111, "target_chars": 111, "target_messages": 3, "context_messages": 6, "context_truncated": 0}', '{01a26442-b975-7f55-8630-2c4661c78069,01a26442-b975-7cef-aaa7-a857e1005f65,01a26442-b99f-7b39-9d28-55d431bb1da7}', NULL, '{"secrets": [], "threads": [], "entities": [{"name": "Mina", "type": "character"}, {"name": "Rin", "type": "character"}, {"name": "lighthouse", "type": "place"}, {"name": "brass key", "type": "item"}, {"name": "old chapel", "type": "place"}], "promises": [{"by": "Mina", "to": "Takumi", "text": "return before the bell rings", "turn": 2}]}', '{"ms": 5, "calls": 1}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-c473-7ee1-a1d2-68d4c80dbaaa', '01a26442-b9a1-76b9-bac4-443687ed7ca7', 'acd03ad1844da205ebcc042d0421a3b2', 'extract-v16', 'stub', '{"reply": "{\"assertions\": [{\"subject\": \"Mina\", \"subject_type\": \"character\", \"predicate\": \"located_in\", \"object\": \"bell tower\", \"object_type\": \"place\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Mina moved to the bell tower.\", \"modality\": \"actual\"}]}"}', '2026-12-11 08:40:26.99532+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"target_used": 54, "target_chars": 54, "target_messages": 2, "context_messages": 7, "context_truncated": 0}', '{01a26442-b9a0-7222-87e0-90b4a8575fa4,01a26442-b9a1-76b9-bac4-443687ed7ca7}', NULL, '{"secrets": [], "threads": [], "entities": [{"name": "silver compass", "type": "item"}, {"name": "Rin", "type": "character"}, {"name": "Mina", "type": "character"}, {"name": "lighthouse", "type": "place"}, {"name": "brass key", "type": "item"}, {"name": "old chapel", "type": "place"}], "promises": [{"by": "Mina", "to": "Takumi", "text": "return before the bell rings", "turn": 2}]}', '{"ms": 5, "calls": 1}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-c48c-7878-9e3d-6f709e3f3ca7', '01a26442-bfd8-7bd7-9d4a-88ddf17b41b4', '5b33f7defc8d3a6de3c9b65a0888f95a', 'extract-v16', 'stub', '{"reply": "{\"assertions\": []}"}', '2026-12-11 08:40:27.020092+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"target_used": 49, "target_chars": 49, "target_messages": 2, "context_messages": 7, "context_truncated": 0}', '{01a26442-b9c6-7d55-8c57-6f26f912f176,01a26442-bfd8-7bd7-9d4a-88ddf17b41b4}', NULL, '{"secrets": [], "threads": [], "entities": [{"name": "bell tower", "type": "place"}, {"name": "Mina", "type": "character"}, {"name": "silver compass", "type": "item"}, {"name": "Rin", "type": "character"}, {"name": "lighthouse", "type": "place"}, {"name": "brass key", "type": "item"}, {"name": "old chapel", "type": "place"}], "promises": [{"by": "Mina", "to": "Takumi", "text": "return before the bell rings", "turn": 2}]}', '{"ms": 5, "calls": 1}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-c4a5-72ae-9d50-c0e23f05625a', '01a26442-c024-788e-9235-b0441346e776', 'd823a67883b36029c27ea3cb9743fcf6', 'extract-v16', 'stub', '{"reply": "{\"assertions\": [{\"subject\": \"Rin\", \"subject_type\": \"character\", \"predicate\": \"possesses\", \"object\": \"silver compass\", \"object_type\": \"item\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Rin has the silver compass.\", \"modality\": \"actual\"}]}"}', '2026-12-11 08:40:27.045175+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"target_used": 43, "target_chars": 43, "target_messages": 2, "context_messages": 7, "context_truncated": 0}', '{01a26442-bfd9-724a-8b6b-72d52e8d88f4,01a26442-c024-788e-9235-b0441346e776}', NULL, '{"secrets": [], "threads": [], "entities": [{"name": "bell tower", "type": "place"}, {"name": "Mina", "type": "character"}, {"name": "silver compass", "type": "item"}, {"name": "Rin", "type": "character"}, {"name": "lighthouse", "type": "place"}, {"name": "brass key", "type": "item"}, {"name": "old chapel", "type": "place"}], "promises": [{"by": "Mina", "to": "Takumi", "text": "return before the bell rings", "turn": 2}]}', '{"ms": 6, "calls": 1}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-c63d-77ab-9c94-ae79bc4c2a6a', '01a26442-c62f-750d-b156-be4746feb64f', 'dc2bb7ddeeba3b9f4ac4320ca7354f3c', 'extract-v16', 'stub', '{"reply": "{\"assertions\": [{\"subject\": \"Mina\", \"subject_type\": \"character\", \"predicate\": \"located_in\", \"object\": \"old chapel\", \"object_type\": \"place\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Mina is in the old chapel.\", \"modality\": \"actual\"}, {\"subject\": \"Mina\", \"subject_type\": \"character\", \"predicate\": \"possesses\", \"object\": \"brass key\", \"object_type\": \"item\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Mina has the brass key.\", \"modality\": \"actual\"}]}"}', '2026-12-11 08:40:25.641208+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"reused_from": "01a26442-bf29-79d5-9b29-5b83b3a9f744", "target_used": 80, "target_chars": 80, "inherited_from": "01a26442-b936-7121-bb4a-9d83ec98d72b", "target_messages": 2, "context_messages": 0, "context_truncated": 0}', '{01a26442-c62e-711f-9373-2f3225d50bec,01a26442-c62f-750d-b156-be4746feb64f}', NULL, '{"secrets": [], "threads": [], "entities": [], "promises": []}', '{"calls": 0, "inherited_from": "01a26442-bf29-79d5-9b29-5b83b3a9f744"}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-c63d-73fb-880d-5a1ff3993f9b', '01a26442-c630-7f08-a982-04aa84a7e4a0', 'b44878358a8c06db8705d6df8d9f9b64', 'extract-v16', 'stub', '{"reply": "{\"assertions\": [{\"subject\": \"Rin\", \"subject_type\": \"character\", \"predicate\": \"located_in\", \"object\": \"lighthouse\", \"object_type\": \"place\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Rin went to the lighthouse.\", \"modality\": \"actual\"}, {\"subject\": \"Rin\", \"subject_type\": \"character\", \"predicate\": \"relationship\", \"object\": \"Mina\", \"object_type\": \"character\", \"value\": \"rival\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Rin is Mina''s rival.\", \"modality\": \"actual\"}]}"}', '2026-12-11 08:40:26.908554+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"reused_from": "01a26442-c41c-7736-b74a-e2802d041fb6", "target_used": 64, "target_chars": 64, "inherited_from": "01a26442-b936-7121-bb4a-9d83ec98d72b", "target_messages": 2, "context_messages": 2, "context_truncated": 0}', '{01a26442-c630-73ed-9093-af2262e36aaa,01a26442-c630-7f08-a982-04aa84a7e4a0}', NULL, '{"secrets": [], "threads": [], "entities": [{"name": "brass key", "type": "item"}, {"name": "Mina", "type": "character"}, {"name": "old chapel", "type": "place"}], "promises": []}', '{"calls": 0, "inherited_from": "01a26442-c41c-7736-b74a-e2802d041fb6"}', NULL, NULL);
INSERT INTO public.extraction VALUES ('01a26442-c63d-7958-85be-a526b4c427e2', '01a26442-c632-7473-bbb7-5fbc8ed6fdc4', '0ff30bd5d0fb35b9f3ff3488dba9d3d8', 'extract-v16', 'stub', '{"reply": "{\"assertions\": [{\"subject\": \"Mina\", \"subject_type\": \"character\", \"predicate\": \"promised\", \"object\": \"Takumi\", \"object_type\": \"character\", \"value\": \"return before the bell rings\", \"epistemic\": \"stated\", \"confidence\": 0.9, \"evidence\": \"Mina promised Takumi to return before the bell rings.\", \"modality\": \"actual\"}]}"}', '2026-12-11 08:40:26.934681+00', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', '{"reused_from": "01a26442-c436-7b15-b5fe-14d411cea120", "target_used": 87, "target_chars": 87, "inherited_from": "01a26442-b936-7121-bb4a-9d83ec98d72b", "target_messages": 2, "context_messages": 4, "context_truncated": 0}', '{01a26442-c631-7840-a72b-cba3b8169682,01a26442-c632-7473-bbb7-5fbc8ed6fdc4}', NULL, '{"secrets": [], "threads": [], "entities": [{"name": "Mina", "type": "character"}, {"name": "Rin", "type": "character"}, {"name": "lighthouse", "type": "place"}, {"name": "brass key", "type": "item"}, {"name": "old chapel", "type": "place"}], "promises": []}', '{"calls": 0, "inherited_from": "01a26442-c436-7b15-b5fe-14d411cea120"}', NULL, NULL);


--
-- Data for Name: host_observation; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.host_observation VALUES ('01a26442-b945-7567-876b-31ebb54a5f8f', '01a26442-b936-7121-bb4a-9d83ec98d72b', 'manifest', 'fef4f39ce62c2bede6c52d4cc7941b41802b8cbbfd7e6c57b0952be58395b6f4', '01a26442-b936-7121-bb4a-9d83ec98d72b:fef4f39ce62c2bede6c52d4cc7941b41802b8cbbfd7e6c57b0952be58395b6f4:manifest', '2026-12-11 08:40:24.12557+00', '{"chat_id": "b3dc5761-7a25-44ec-8f40-4021220d545f", "columns": ["host_logical_id", "revision_hash", "role", "disabled", "is_comment", "swipe_id", "swipe_count", "generation_id", "special_comments"], "entries": [["ac520466-7011-4e4f-b6db-eea510dd6c8a", "9fea97d455265c136513c14a2969a81b93a2f4046f07a1bd0494dcbac81e039e", "user", null, null, null, 0, null, null], ["430ed745-118e-4150-85ca-b738c45d0938", "07cd4f3a95acfbacd7cfc8235a78b8da8076aaac04b591e15bb54c8cdc9aecfb", "char", null, null, null, 0, "430ed745-118e-4150-85ca-b738c45d0938", null], ["5023eec9-422a-495e-a0d3-82b9bbbb203c", "35cfe2ed24a36b65af3f9bdd9ab36ebdb7614722de46d4981c0987237dcd1120", "user", null, null, null, 0, null, null], ["f80ebfc7-118c-4299-8169-3ad5aaf4b679", "39c1325b0206ab982167c791c731b5d46681fb3444911f64deddc839eb322168", "char", null, null, null, 0, "f80ebfc7-118c-4299-8169-3ad5aaf4b679", null]]}');
INSERT INTO public.host_observation VALUES ('01a26442-b97a-7631-87e2-0b531a01ac65', '01a26442-b936-7121-bb4a-9d83ec98d72b', 'manifest', '3eadac854b349ff8ae8d06d49080180ac05ddf630617309cc1496f33698709c1', '01a26442-b936-7121-bb4a-9d83ec98d72b:3eadac854b349ff8ae8d06d49080180ac05ddf630617309cc1496f33698709c1:manifest', '2026-12-11 08:40:24.177358+00', '{"chat_id": "b3dc5761-7a25-44ec-8f40-4021220d545f", "columns": ["host_logical_id", "revision_hash", "role", "disabled", "is_comment", "swipe_id", "swipe_count", "generation_id", "special_comments"], "appended": [["26bcfe8e-931b-453a-b99b-8a51b97f41f2", "ae40f376098288a08f67145d87c7136a8591b5b8fcbb8d909aabf3ef29de903d", "user", null, null, null, 0, null, null], ["91516a8b-00c4-4525-8386-33069849e722", "7967068cb159e7ac3a7848dac8100d84352f3f657582c529310808ad48e4c10b", "char", null, null, null, 0, "91516a8b-00c4-4525-8386-33069849e722", null], ["cb5c592a-f2d6-4abd-8d89-6b00b8d3caf4", "da03aa1745b16a86af677e4c00c8519e39b8b21e07a660cab72d7bcb5b73e924", "user", null, null, null, 0, null, null], ["17b45220-a097-43bb-90b5-c5ad7fb74858", "0c77b3287db0d7fbf220ceba3b3c64a4d6fe2880fd199163571029c0ee547b0b", "char", null, null, null, 0, "17b45220-a097-43bb-90b5-c5ad7fb74858", null]], "base_manifest_hash": "fef4f39ce62c2bede6c52d4cc7941b41802b8cbbfd7e6c57b0952be58395b6f4"}');
INSERT INTO public.host_observation VALUES ('01a26442-b9a5-79c0-9f0c-0928ebcf53fc', '01a26442-b936-7121-bb4a-9d83ec98d72b', 'manifest', '6646fb492879e73a5553a2d784b74a5d0bafc75cc950ee48ddf6c6ba3d50887b', '01a26442-b936-7121-bb4a-9d83ec98d72b:6646fb492879e73a5553a2d784b74a5d0bafc75cc950ee48ddf6c6ba3d50887b:manifest', '2026-12-11 08:40:24.221884+00', '{"chat_id": "b3dc5761-7a25-44ec-8f40-4021220d545f", "columns": ["host_logical_id", "revision_hash", "role", "disabled", "is_comment", "swipe_id", "swipe_count", "generation_id", "special_comments"], "appended": [["96046819-0070-4daa-85bc-fd3125cf8ce4", "0769accb35c38f4109ff36dbff90abcea05e885f21824966de90aff059797ef1", "user", null, null, null, 0, null, null], ["78dfaa34-ebe3-4de8-80c2-4aa3a77667ca", "54afce84e86cf80c93fcab809a00cc210dac76a27b3005b79e4fb6b3615ca045", "char", null, null, null, 0, "78dfaa34-ebe3-4de8-80c2-4aa3a77667ca", null], ["8bc8d1cd-e869-49a8-9f80-d5c9040de75a", "f7b68449de23f009414f707304de134158cc51823f6913c3575a3ba52f2e7b41", "user", null, null, null, 0, null, null], ["19318c96-3943-4187-bcd3-eb4376dbcd3c", "77c72722419eb309827394d216f89b84b8293d14c0d75accee91d4c4014c820b", "char", null, null, null, 0, "19318c96-3943-4187-bcd3-eb4376dbcd3c", null]], "base_manifest_hash": "3eadac854b349ff8ae8d06d49080180ac05ddf630617309cc1496f33698709c1"}');
INSERT INTO public.host_observation VALUES ('01a26442-b9cb-705e-b475-a0d8745929d4', '01a26442-b936-7121-bb4a-9d83ec98d72b', 'manifest', 'a2f569aaae6ec0fe04dd72c80b08b41aab57d0809bd799777cf98fdc4d2a67a7', '01a26442-b936-7121-bb4a-9d83ec98d72b:a2f569aaae6ec0fe04dd72c80b08b41aab57d0809bd799777cf98fdc4d2a67a7:manifest', '2026-12-11 08:40:24.261298+00', '{"chat_id": "b3dc5761-7a25-44ec-8f40-4021220d545f", "columns": ["host_logical_id", "revision_hash", "role", "disabled", "is_comment", "swipe_id", "swipe_count", "generation_id", "special_comments"], "appended": [["17c2e067-24e4-4a42-bfb1-bd93e5257a37", "8e8e39a497c83996d3c467418a79a563c131333bceea20c77f3e64b56ff38366", "user", null, null, null, 0, null, null]], "base_manifest_hash": "6646fb492879e73a5553a2d784b74a5d0bafc75cc950ee48ddf6c6ba3d50887b"}');
INSERT INTO public.host_observation VALUES ('01a26442-bfdc-7177-b56e-7ce0414d197c', '01a26442-b936-7121-bb4a-9d83ec98d72b', 'manifest', 'e653eea701a0ca75887fd3d485358587d8501b72008acff4e1d9cf25468cb994', '01a26442-b936-7121-bb4a-9d83ec98d72b:e653eea701a0ca75887fd3d485358587d8501b72008acff4e1d9cf25468cb994:manifest', '2026-12-11 08:40:25.814885+00', '{"chat_id": "b3dc5761-7a25-44ec-8f40-4021220d545f", "columns": ["host_logical_id", "revision_hash", "role", "disabled", "is_comment", "swipe_id", "swipe_count", "generation_id", "special_comments"], "entries": [["ac520466-7011-4e4f-b6db-eea510dd6c8a", "9fea97d455265c136513c14a2969a81b93a2f4046f07a1bd0494dcbac81e039e", "user", null, null, null, 0, null, null], ["430ed745-118e-4150-85ca-b738c45d0938", "07cd4f3a95acfbacd7cfc8235a78b8da8076aaac04b591e15bb54c8cdc9aecfb", "char", null, null, null, 0, "430ed745-118e-4150-85ca-b738c45d0938", null], ["5023eec9-422a-495e-a0d3-82b9bbbb203c", "35cfe2ed24a36b65af3f9bdd9ab36ebdb7614722de46d4981c0987237dcd1120", "user", null, null, null, 0, null, null], ["f80ebfc7-118c-4299-8169-3ad5aaf4b679", "62bc3a71f7ed1d9c37b59f3e6b24b986772d25e3922190959196895a4ec44595", "char", null, null, null, 0, "f80ebfc7-118c-4299-8169-3ad5aaf4b679", null], ["26bcfe8e-931b-453a-b99b-8a51b97f41f2", "ae40f376098288a08f67145d87c7136a8591b5b8fcbb8d909aabf3ef29de903d", "user", null, null, null, 0, null, null], ["91516a8b-00c4-4525-8386-33069849e722", "7967068cb159e7ac3a7848dac8100d84352f3f657582c529310808ad48e4c10b", "char", null, null, null, 0, "91516a8b-00c4-4525-8386-33069849e722", null], ["cb5c592a-f2d6-4abd-8d89-6b00b8d3caf4", "da03aa1745b16a86af677e4c00c8519e39b8b21e07a660cab72d7bcb5b73e924", "user", null, null, null, 0, null, null], ["17b45220-a097-43bb-90b5-c5ad7fb74858", "0c77b3287db0d7fbf220ceba3b3c64a4d6fe2880fd199163571029c0ee547b0b", "char", null, null, null, 0, "17b45220-a097-43bb-90b5-c5ad7fb74858", null], ["96046819-0070-4daa-85bc-fd3125cf8ce4", "0769accb35c38f4109ff36dbff90abcea05e885f21824966de90aff059797ef1", "user", null, null, null, 0, null, null], ["78dfaa34-ebe3-4de8-80c2-4aa3a77667ca", "54afce84e86cf80c93fcab809a00cc210dac76a27b3005b79e4fb6b3615ca045", "char", null, null, null, 0, "78dfaa34-ebe3-4de8-80c2-4aa3a77667ca", null], ["8bc8d1cd-e869-49a8-9f80-d5c9040de75a", "f7b68449de23f009414f707304de134158cc51823f6913c3575a3ba52f2e7b41", "user", null, null, null, 0, null, null], ["19318c96-3943-4187-bcd3-eb4376dbcd3c", "77c72722419eb309827394d216f89b84b8293d14c0d75accee91d4c4014c820b", "char", null, null, null, 0, "19318c96-3943-4187-bcd3-eb4376dbcd3c", null], ["17c2e067-24e4-4a42-bfb1-bd93e5257a37", "8e8e39a497c83996d3c467418a79a563c131333bceea20c77f3e64b56ff38366", "user", null, null, null, 0, null, null], ["65e96ca9-e680-4200-9acd-ca3f27ef5207", "ff32c1bf851734ad88ecdb0882cd5fc1a804686afa248bfcf91a728b9fce706e", "char", null, null, null, 0, "65e96ca9-e680-4200-9acd-ca3f27ef5207", null], ["43db6731-46ca-4fbc-9a86-2e682115abf2", "15e5731fa7b73aeef903fc98fd86dec1da53f4b542f9c88ec4b34263d9045d61", "user", null, null, null, 0, null, null]]}');
INSERT INTO public.host_observation VALUES ('01a26442-c002-7cfe-b55c-16c59ab1050e', '01a26442-b936-7121-bb4a-9d83ec98d72b', 'manifest', 'cff80d76ca86a58a370546912abecdcae2d6d8d51e8146166ce65777de89ea06', '01a26442-b936-7121-bb4a-9d83ec98d72b:cff80d76ca86a58a370546912abecdcae2d6d8d51e8146166ce65777de89ea06:manifest', '2026-12-11 08:40:25.85462+00', '{"chat_id": "b3dc5761-7a25-44ec-8f40-4021220d545f", "columns": ["host_logical_id", "revision_hash", "role", "disabled", "is_comment", "swipe_id", "swipe_count", "generation_id", "special_comments"], "appended": [["4538d494-58c4-4cee-b870-2f64562d3ce5", "1bb51e90a03170acb85a8f4ec6ea31e87343806cb34f8617442f4cd03a5bc6a4", "char", null, null, 1, 2, "4538d494-58c4-4cee-b870-2f64562d3ce5", null]], "base_manifest_hash": "e653eea701a0ca75887fd3d485358587d8501b72008acff4e1d9cf25468cb994"}');
INSERT INTO public.host_observation VALUES ('01a26442-c027-7b02-91d8-5e13488a36c2', '01a26442-b936-7121-bb4a-9d83ec98d72b', 'manifest', 'f11eeb0c15e539f6756caedf098cfd361282e6d61c623fc25e1430f40b4365ae', '01a26442-b936-7121-bb4a-9d83ec98d72b:f11eeb0c15e539f6756caedf098cfd361282e6d61c623fc25e1430f40b4365ae:manifest', '2026-12-11 08:40:25.889991+00', '{"chat_id": "b3dc5761-7a25-44ec-8f40-4021220d545f", "columns": ["host_logical_id", "revision_hash", "role", "disabled", "is_comment", "swipe_id", "swipe_count", "generation_id", "special_comments"], "entries": [["ac520466-7011-4e4f-b6db-eea510dd6c8a", "9fea97d455265c136513c14a2969a81b93a2f4046f07a1bd0494dcbac81e039e", "user", null, null, null, 0, null, null], ["430ed745-118e-4150-85ca-b738c45d0938", "07cd4f3a95acfbacd7cfc8235a78b8da8076aaac04b591e15bb54c8cdc9aecfb", "char", null, null, null, 0, "430ed745-118e-4150-85ca-b738c45d0938", null], ["5023eec9-422a-495e-a0d3-82b9bbbb203c", "35cfe2ed24a36b65af3f9bdd9ab36ebdb7614722de46d4981c0987237dcd1120", "user", null, null, null, 0, null, null], ["f80ebfc7-118c-4299-8169-3ad5aaf4b679", "62bc3a71f7ed1d9c37b59f3e6b24b986772d25e3922190959196895a4ec44595", "char", null, null, null, 0, "f80ebfc7-118c-4299-8169-3ad5aaf4b679", null], ["26bcfe8e-931b-453a-b99b-8a51b97f41f2", "ae40f376098288a08f67145d87c7136a8591b5b8fcbb8d909aabf3ef29de903d", "user", null, null, null, 0, null, null], ["91516a8b-00c4-4525-8386-33069849e722", "7967068cb159e7ac3a7848dac8100d84352f3f657582c529310808ad48e4c10b", "char", null, null, null, 0, "91516a8b-00c4-4525-8386-33069849e722", null], ["cb5c592a-f2d6-4abd-8d89-6b00b8d3caf4", "da03aa1745b16a86af677e4c00c8519e39b8b21e07a660cab72d7bcb5b73e924", "user", null, null, null, 0, null, null], ["17b45220-a097-43bb-90b5-c5ad7fb74858", "0c77b3287db0d7fbf220ceba3b3c64a4d6fe2880fd199163571029c0ee547b0b", "char", null, null, null, 0, "17b45220-a097-43bb-90b5-c5ad7fb74858", null], ["96046819-0070-4daa-85bc-fd3125cf8ce4", "03248216f5fc36e1d3945848a4b6429270d5f47c543bafcdb6eed62dc8a01246", "user", true, null, null, 0, null, null], ["78dfaa34-ebe3-4de8-80c2-4aa3a77667ca", "54afce84e86cf80c93fcab809a00cc210dac76a27b3005b79e4fb6b3615ca045", "char", null, null, null, 0, "78dfaa34-ebe3-4de8-80c2-4aa3a77667ca", null], ["8bc8d1cd-e869-49a8-9f80-d5c9040de75a", "f7b68449de23f009414f707304de134158cc51823f6913c3575a3ba52f2e7b41", "user", null, null, null, 0, null, null], ["19318c96-3943-4187-bcd3-eb4376dbcd3c", "77c72722419eb309827394d216f89b84b8293d14c0d75accee91d4c4014c820b", "char", null, null, null, 0, "19318c96-3943-4187-bcd3-eb4376dbcd3c", null], ["17c2e067-24e4-4a42-bfb1-bd93e5257a37", "8e8e39a497c83996d3c467418a79a563c131333bceea20c77f3e64b56ff38366", "user", null, null, null, 0, null, null], ["65e96ca9-e680-4200-9acd-ca3f27ef5207", "ff32c1bf851734ad88ecdb0882cd5fc1a804686afa248bfcf91a728b9fce706e", "char", null, null, null, 0, "65e96ca9-e680-4200-9acd-ca3f27ef5207", null], ["43db6731-46ca-4fbc-9a86-2e682115abf2", "15e5731fa7b73aeef903fc98fd86dec1da53f4b542f9c88ec4b34263d9045d61", "user", null, null, null, 0, null, null], ["4538d494-58c4-4cee-b870-2f64562d3ce5", "0371c5a052acdf33c3018904c74bb868ffa15065a07ca296dcb1bcbcade91cb5", "char", null, null, 0, 2, "4538d494-58c4-4cee-b870-2f64562d3ce5", null], ["a286bbba-1105-4a53-ad79-bc634369034a", "213777cc6ffcc1b9871664764b22b6ca6ebf3758e57917185c7a9722ce0c5c52", "user", null, null, null, 0, null, null]]}');
INSERT INTO public.host_observation VALUES ('01a26442-c637-73b7-907e-32c169203d7d', '01a26442-c628-7d66-a778-731fcfaff93f', 'manifest', '863c13fffed26d4815d5303c6931aa65a09914c935ba0fbc063bdaa5c813a1d1', '01a26442-c628-7d66-a778-731fcfaff93f:863c13fffed26d4815d5303c6931aa65a09914c935ba0fbc063bdaa5c813a1d1:manifest', '2026-12-11 08:40:27.437874+00', '{"chat_id": "ee941407-9652-430d-86d6-3589cefeba84", "columns": ["host_logical_id", "revision_hash", "role", "disabled", "is_comment", "swipe_id", "swipe_count", "generation_id", "special_comments"], "entries": [["e73bb835-e142-4745-a06a-00f8c5841ba9", "4126183a4a5eda3d0596ac38289e198b68355ea95c9d30b048c37621cdc82ea5", "user", null, null, null, 0, null, null], ["63f27054-4d08-47e2-b33b-bb716ea5d01a", "c6e6e000bca2f8e0f360bf4fe58e86af574db90a43f8de6c4b98bfeba68d2b32", "char", null, null, null, 0, "430ed745-118e-4150-85ca-b738c45d0938", null], ["98560675-d079-4c1a-93a8-b0a535d4c019", "b4f4745ef0dded6ede0f07445f6878fe11d360a5496a471954c9aecbbd26e165", "user", null, null, null, 0, null, null], ["1999f6de-9b09-4609-bd20-b2e596ecd89e", "8e76ae8bbda85a847a49960d09e8c5ea9eae8ed1b1cf880e8d4e42baa7e5c686", "char", null, null, null, 0, "f80ebfc7-118c-4299-8169-3ad5aaf4b679", null], ["fc1de969-6287-4a69-9983-99c46ccc60f5", "585ea748332e39bf1b429035951dc632b4b42b0b8dcdc2268e3bad037d4123a4", "user", null, null, null, 0, null, null], ["9f2e317a-f981-44df-8de1-82290abeb0dc", "51d6afd4234968ef0b3155229b28f3cc995eab795b9fb33f233c6a38e2de2728", "char", null, null, null, 0, "91516a8b-00c4-4525-8386-33069849e722", null], ["f8d2f5dc-7ae5-40ba-bf91-aa4da5281ab3", "a4823aedd888ac2e35f0a627c3c366e0261d01b134face4a0484d18705daffca", "char", true, true, null, 0, null, ["{{specialcomment::branchedfrom::b3dc5761-7a25-44ec-8f40-4021220d545f::Harbor route::91516a8b-00c4-4525-8386-33069849e722::}}"]], ["785adf7e-d5e2-4059-bca7-2d2e10e6b607", "c3da0333fce7587eec3483d751576d66a926e4f21a593f78e70b551cd6fdff5b", "user", null, null, null, 0, null, null]]}');


--
-- Data for Name: job; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (19, 'embed', 'embed:01a26442-b9c6-7d55-8c57-6f26f912f176:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-b9c6-7d55-8c57-6f26f912f176"}', 50, 'done', 1, '2026-12-11 08:40:24.261298+00', NULL, NULL, '2026-12-11 08:40:24.261298+00', '2026-12-11 08:40:25.376582+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (18, 'embed', 'embed:01a26442-b9a1-76b9-bac4-443687ed7ca7:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-b9a1-76b9-bac4-443687ed7ca7"}', 50, 'done', 1, '2026-12-11 08:40:24.261298+00', NULL, NULL, '2026-12-11 08:40:24.261298+00', '2026-12-11 08:40:25.397276+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (16, 'embed', 'embed:01a26442-b9a0-7222-87e0-90b4a8575fa4:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-b9a0-7222-87e0-90b4a8575fa4"}', 50, 'done', 1, '2026-12-11 08:40:24.221884+00', NULL, NULL, '2026-12-11 08:40:24.221884+00', '2026-12-11 08:40:25.417664+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (15, 'embed', 'embed:01a26442-b99f-7b39-9d28-55d431bb1da7:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-b99f-7b39-9d28-55d431bb1da7"}', 50, 'done', 1, '2026-12-11 08:40:24.221884+00', NULL, NULL, '2026-12-11 08:40:24.221884+00', '2026-12-11 08:40:25.436447+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (14, 'embed', 'embed:01a26442-b99e-764b-8c99-4bbe2b7f873d:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-b99e-764b-8c99-4bbe2b7f873d"}', 50, 'done', 1, '2026-12-11 08:40:24.221884+00', NULL, NULL, '2026-12-11 08:40:24.221884+00', '2026-12-11 08:40:25.45842+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (13, 'embed', 'embed:01a26442-b975-7cef-aaa7-a857e1005f65:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-b975-7cef-aaa7-a857e1005f65"}', 50, 'done', 1, '2026-12-11 08:40:24.221884+00', NULL, NULL, '2026-12-11 08:40:24.221884+00', '2026-12-11 08:40:25.479737+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (10, 'embed', 'embed:01a26442-b975-7f55-8630-2c4661c78069:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-b975-7f55-8630-2c4661c78069"}', 50, 'done', 1, '2026-12-11 08:40:24.177358+00', NULL, NULL, '2026-12-11 08:40:24.177358+00', '2026-12-11 08:40:25.498854+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (9, 'embed', 'embed:01a26442-b973-7580-8d65-4c6c3aebb75f:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-b973-7580-8d65-4c6c3aebb75f"}', 50, 'done', 1, '2026-12-11 08:40:24.177358+00', NULL, NULL, '2026-12-11 08:40:24.177358+00', '2026-12-11 08:40:25.517383+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (8, 'embed', 'embed:01a26442-b972-7edf-a8c1-b06dc31049e8:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-b972-7edf-a8c1-b06dc31049e8"}', 50, 'done', 1, '2026-12-11 08:40:24.177358+00', NULL, NULL, '2026-12-11 08:40:24.177358+00', '2026-12-11 08:40:25.53693+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (7, 'embed', 'embed:01a26442-b943-7d29-9090-1101bb0c0155:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-b943-7d29-9090-1101bb0c0155"}', 50, 'done', 1, '2026-12-11 08:40:24.177358+00', NULL, NULL, '2026-12-11 08:40:24.177358+00', '2026-12-11 08:40:25.557552+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (4, 'embed', 'embed:01a26442-b942-7f10-9057-2f7097fbf5b6:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-b942-7f10-9057-2f7097fbf5b6"}', 150, 'done', 1, '2026-12-11 08:40:24.12557+00', NULL, NULL, '2026-12-11 08:40:24.12557+00', '2026-12-11 08:40:25.57972+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (3, 'embed', 'embed:01a26442-b941-7b56-a3aa-e8d18389e593:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-b941-7b56-a3aa-e8d18389e593"}', 150, 'done', 1, '2026-12-11 08:40:24.12557+00', NULL, NULL, '2026-12-11 08:40:24.12557+00', '2026-12-11 08:40:25.598654+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (2, 'embed', 'embed:01a26442-b93f-77d9-b114-72cfcd0be246:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-b93f-77d9-b114-72cfcd0be246"}', 150, 'done', 1, '2026-12-11 08:40:24.12557+00', NULL, NULL, '2026-12-11 08:40:24.12557+00', '2026-12-11 08:40:25.616144+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (1, 'extract', 'extract:01a26442-b941-7b56-a3aa-e8d18389e593:1ffd19e5506418952919571dccae356d:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-b941-7b56-a3aa-e8d18389e593", "window_hash": "1ffd19e5506418952919571dccae356d"}', 210, 'done', 1, '2026-12-11 08:40:24.12557+00', NULL, NULL, '2026-12-11 08:40:24.12557+00', '2026-12-11 08:40:25.649019+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (5, 'extract', 'extract:01a26442-b943-7d29-9090-1101bb0c0155:57991b62e8015210061d3bfc7dd6222b:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-b943-7d29-9090-1101bb0c0155", "window_hash": "57991b62e8015210061d3bfc7dd6222b"}', 210, 'done', 1, '2026-12-11 08:40:24.177358+00', NULL, NULL, '2026-12-11 08:40:24.177358+00', '2026-12-11 08:40:25.682918+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (6, 'extract', 'extract:01a26442-b973-7580-8d65-4c6c3aebb75f:08dbc23f7f0fb00fea194f8477f4f4b0:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-b973-7580-8d65-4c6c3aebb75f", "window_hash": "08dbc23f7f0fb00fea194f8477f4f4b0"}', 210, 'done', 1, '2026-12-11 08:40:24.177358+00', NULL, NULL, '2026-12-11 08:40:24.177358+00', '2026-12-11 08:40:25.709909+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (11, 'extract', 'extract:01a26442-b975-7cef-aaa7-a857e1005f65:68421221ab5fbe280744209a06bf45f0:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-b975-7cef-aaa7-a857e1005f65", "window_hash": "68421221ab5fbe280744209a06bf45f0"}', 210, 'done', 1, '2026-12-11 08:40:24.221884+00', NULL, NULL, '2026-12-11 08:40:24.221884+00', '2026-12-11 08:40:25.734338+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (12, 'extract', 'extract:01a26442-b99f-7b39-9d28-55d431bb1da7:d679b84dcca55d911389bc491a4d3eb8:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-b99f-7b39-9d28-55d431bb1da7", "window_hash": "d679b84dcca55d911389bc491a4d3eb8"}', 210, 'done', 1, '2026-12-11 08:40:24.221884+00', NULL, NULL, '2026-12-11 08:40:24.221884+00', '2026-12-11 08:40:25.759389+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (17, 'extract', 'extract:01a26442-b9a1-76b9-bac4-443687ed7ca7:676891cd4386b10d3fc26827ef0edda9:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-b9a1-76b9-bac4-443687ed7ca7", "window_hash": "676891cd4386b10d3fc26827ef0edda9"}', 210, 'done', 1, '2026-12-11 08:40:24.261298+00', NULL, NULL, '2026-12-11 08:40:24.261298+00', '2026-12-11 08:40:25.786533+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (20, 'extract', 'extract:01a26442-bfd7-7727-b7d0-e0fb0cf96325:4d316aaeca44e95af5311931463cec63:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-bfd7-7727-b7d0-e0fb0cf96325", "window_hash": "4d316aaeca44e95af5311931463cec63"}', 100, 'done', 1, '2026-12-11 08:40:25.814885+00', NULL, NULL, '2026-12-11 08:40:25.814885+00', '2026-12-11 08:40:26.913231+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (21, 'extract', 'extract:01a26442-b973-7580-8d65-4c6c3aebb75f:3a7dbd4ca4f8e7e8b36c38c90734c7fc:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-b973-7580-8d65-4c6c3aebb75f", "window_hash": "3a7dbd4ca4f8e7e8b36c38c90734c7fc"}', 100, 'done', 1, '2026-12-11 08:40:25.814885+00', NULL, NULL, '2026-12-11 08:40:25.814885+00', '2026-12-11 08:40:26.939963+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (33, 'embed', 'embed:01a26442-c025-7a86-9302-be4798605684:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-c025-7a86-9302-be4798605684"}', 50, 'done', 1, '2026-12-11 08:40:25.889991+00', NULL, NULL, '2026-12-11 08:40:25.889991+00', '2026-12-11 08:40:26.808219+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (32, 'embed', 'embed:01a26442-c024-788e-9235-b0441346e776:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-c024-788e-9235-b0441346e776"}', 50, 'done', 1, '2026-12-11 08:40:25.889991+00', NULL, NULL, '2026-12-11 08:40:25.889991+00', '2026-12-11 08:40:26.826065+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (27, 'embed', 'embed:01a26442-bfd9-724a-8b6b-72d52e8d88f4:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-bfd9-724a-8b6b-72d52e8d88f4"}', 50, 'done', 1, '2026-12-11 08:40:25.814885+00', NULL, NULL, '2026-12-11 08:40:25.814885+00', '2026-12-11 08:40:26.84372+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (26, 'embed', 'embed:01a26442-bfd8-7bd7-9d4a-88ddf17b41b4:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-bfd8-7bd7-9d4a-88ddf17b41b4"}', 50, 'done', 1, '2026-12-11 08:40:25.814885+00', NULL, NULL, '2026-12-11 08:40:25.814885+00', '2026-12-11 08:40:26.860855+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (25, 'embed', 'embed:01a26442-bfd7-7727-b7d0-e0fb0cf96325:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-bfd7-7727-b7d0-e0fb0cf96325"}', 50, 'done', 1, '2026-12-11 08:40:25.814885+00', NULL, NULL, '2026-12-11 08:40:25.814885+00', '2026-12-11 08:40:26.884958+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (22, 'extract', 'extract:01a26442-b975-7cef-aaa7-a857e1005f65:f5c6af8694d91040856f32325e021698:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-b975-7cef-aaa7-a857e1005f65", "window_hash": "f5c6af8694d91040856f32325e021698"}', 100, 'obsolete', 1, '2026-12-11 08:40:25.814885+00', NULL, NULL, '2026-12-11 08:40:25.814885+00', '2026-12-11 08:40:26.94365+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (23, 'extract', 'extract:01a26442-b99f-7b39-9d28-55d431bb1da7:02e8ece4a84dc845977ba45c6301eaf2:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-b99f-7b39-9d28-55d431bb1da7", "window_hash": "02e8ece4a84dc845977ba45c6301eaf2"}', 100, 'obsolete', 1, '2026-12-11 08:40:25.814885+00', NULL, NULL, '2026-12-11 08:40:25.814885+00', '2026-12-11 08:40:26.947131+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (24, 'extract', 'extract:01a26442-bfd8-7bd7-9d4a-88ddf17b41b4:06133adb025efc65cfcb8c7871753712:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-bfd8-7bd7-9d4a-88ddf17b41b4", "window_hash": "06133adb025efc65cfcb8c7871753712"}', 100, 'obsolete', 1, '2026-12-11 08:40:25.814885+00', NULL, NULL, '2026-12-11 08:40:25.814885+00', '2026-12-11 08:40:26.950856+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (28, 'extract', 'extract:01a26442-b99f-7b39-9d28-55d431bb1da7:01df29224f51441f4c7c74845b1fc287:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-b99f-7b39-9d28-55d431bb1da7", "window_hash": "01df29224f51441f4c7c74845b1fc287"}', 100, 'done', 1, '2026-12-11 08:40:25.889991+00', NULL, NULL, '2026-12-11 08:40:25.889991+00', '2026-12-11 08:40:26.976417+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (29, 'extract', 'extract:01a26442-b9a1-76b9-bac4-443687ed7ca7:acd03ad1844da205ebcc042d0421a3b2:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-b9a1-76b9-bac4-443687ed7ca7", "window_hash": "acd03ad1844da205ebcc042d0421a3b2"}', 100, 'done', 1, '2026-12-11 08:40:25.889991+00', NULL, NULL, '2026-12-11 08:40:25.889991+00', '2026-12-11 08:40:27.000079+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (30, 'extract', 'extract:01a26442-bfd8-7bd7-9d4a-88ddf17b41b4:5b33f7defc8d3a6de3c9b65a0888f95a:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-bfd8-7bd7-9d4a-88ddf17b41b4", "window_hash": "5b33f7defc8d3a6de3c9b65a0888f95a"}', 100, 'done', 1, '2026-12-11 08:40:25.889991+00', NULL, NULL, '2026-12-11 08:40:25.889991+00', '2026-12-11 08:40:27.024345+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (31, 'extract', 'extract:01a26442-c024-788e-9235-b0441346e776:d823a67883b36029c27ea3cb9743fcf6:extract-d8a9fd422fba85bd396c2ac05fc61b75', '01a26442-b936-7121-bb4a-9d83ec98d72b', '{"generation": "extract-d8a9fd422fba85bd396c2ac05fc61b75", "revision_id": "01a26442-c024-788e-9235-b0441346e776", "window_hash": "d823a67883b36029c27ea3cb9743fcf6"}', 100, 'done', 1, '2026-12-11 08:40:25.889991+00', NULL, NULL, '2026-12-11 08:40:25.889991+00', '2026-12-11 08:40:27.049178+00');
INSERT INTO public.job OVERRIDING SYSTEM VALUE VALUES (43, 'embed', 'embed:01a26442-c635-7d4f-908d-2f23ddb28f8a:embed-8d25a27c3f95013c421fdd12864e7a23', '01a26442-c628-7d66-a778-731fcfaff93f', '{"generation": "embed-8d25a27c3f95013c421fdd12864e7a23", "revision_id": "01a26442-c635-7d4f-908d-2f23ddb28f8a"}', 150, 'done', 1, '2026-12-11 08:40:27.437874+00', NULL, NULL, '2026-12-11 08:40:27.437874+00', '2026-12-11 08:40:28.072447+00');


--
-- Data for Name: model_call; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.model_call VALUES ('01a26442-be15-7c25-811c-164cff7cb23b', '2026-12-11 08:40:25.371628+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 19, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 22, '{"ms": 22, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-be2b-7b50-8a27-9ad82fe5e3f7', '2026-12-11 08:40:25.393648+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 18, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 6, '{"ms": 6, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-be3f-78a5-b267-44ff5daf9729', '2026-12-11 08:40:25.414116+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 16, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 6, '{"ms": 6, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-be53-7153-adb6-6682108ab59f', '2026-12-11 08:40:25.432952+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 15, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-be68-720f-b632-87ec66eb847c', '2026-12-11 08:40:25.454812+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 14, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 8, '{"ms": 8, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-be7b-7d56-86dc-e9d801a5c573', '2026-12-11 08:40:25.473596+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 13, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-be91-7aab-9b76-de32e06c8239', '2026-12-11 08:40:25.495386+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 10, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-bea4-78a1-a89e-dce3699a874d', '2026-12-11 08:40:25.513957+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 9, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-beb7-723a-b330-f8eaac4a44a5', '2026-12-11 08:40:25.533539+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 8, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 6, '{"ms": 6, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-becc-7b7f-8e49-db87e29c0334', '2026-12-11 08:40:25.554415+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 7, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 6, '{"ms": 6, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-bee1-7e1d-bf39-fc10f2b529cb', '2026-12-11 08:40:25.576141+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 4, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 9, '{"ms": 8, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-bef5-7e06-b6bc-e2ee18a0ac27', '2026-12-11 08:40:25.595279+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 3, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 6, '{"ms": 6, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-bf06-7d9f-9b23-a558d9cb025d', '2026-12-11 08:40:25.612819+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 2, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-bf21-7840-9ec0-8af0b517ec24', '2026-12-11 08:40:25.639223+00', 'extract', '01a26442-b936-7121-bb4a-9d83ec98d72b', 1, 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'stub', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-bf44-7c9d-b939-66d92842e9a8', '2026-12-11 08:40:25.67443+00', 'extract', '01a26442-b936-7121-bb4a-9d83ec98d72b', 5, 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'stub', 'http://127.0.0.1:45923/v1', 'ok', NULL, 6, '{"ms": 6, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-bf60-7fdd-9520-e5f385e1dd3e', '2026-12-11 08:40:25.701968+00', 'extract', '01a26442-b936-7121-bb4a-9d83ec98d72b', 6, 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'stub', 'http://127.0.0.1:45923/v1', 'ok', NULL, 6, '{"ms": 6, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-bf7a-7bea-86d2-b54fed71cb16', '2026-12-11 08:40:25.728016+00', 'extract', '01a26442-b936-7121-bb4a-9d83ec98d72b', 11, 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'stub', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-bf92-7027-9c9e-329f59cded82', '2026-12-11 08:40:25.752221+00', 'extract', '01a26442-b936-7121-bb4a-9d83ec98d72b', 12, 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'stub', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-bfad-7d69-9b7e-dae1782a8523', '2026-12-11 08:40:25.779625+00', 'extract', '01a26442-b936-7121-bb4a-9d83ec98d72b', 17, 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'stub', 'http://127.0.0.1:45923/v1', 'ok', NULL, 7, '{"ms": 7, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-c3ad-7848-8e4a-43cdb4f0f3dc', '2026-12-11 08:40:26.804337+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 33, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-c3c0-71a5-b1db-c6de802b9493', '2026-12-11 08:40:26.82265+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 32, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-c3d2-7a98-890c-c84241be16b0', '2026-12-11 08:40:26.840417+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 27, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-c3e3-7444-a9d3-11a201fc9470', '2026-12-11 08:40:26.857498+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 26, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-c3f8-79da-b7fd-841523588e74', '2026-12-11 08:40:26.87962+00', 'embed', '01a26442-b936-7121-bb4a-9d83ec98d72b', 25, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 9, '{"ms": 9, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-c414-75cc-8c94-d55c82f52f2d', '2026-12-11 08:40:26.906576+00', 'extract', '01a26442-b936-7121-bb4a-9d83ec98d72b', 20, 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'stub', 'http://127.0.0.1:45923/v1', 'ok', NULL, 6, '{"ms": 6, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-c42d-766b-8c75-ff749e92e8cb', '2026-12-11 08:40:26.932542+00', 'extract', '01a26442-b936-7121-bb4a-9d83ec98d72b', 21, 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'stub', 'http://127.0.0.1:45923/v1', 'ok', NULL, 6, '{"ms": 6, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-c453-7433-94cc-138137c73a35', '2026-12-11 08:40:26.969682+00', 'extract', '01a26442-b936-7121-bb4a-9d83ec98d72b', 28, 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'stub', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-c46b-7e65-8c77-4ac9090884e8', '2026-12-11 08:40:26.993435+00', 'extract', '01a26442-b936-7121-bb4a-9d83ec98d72b', 29, 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'stub', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-c484-79c4-b5cc-d96c99307a06', '2026-12-11 08:40:27.018084+00', 'extract', '01a26442-b936-7121-bb4a-9d83ec98d72b', 30, 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'stub', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-c49d-791d-b693-4dd4bd9404f9', '2026-12-11 08:40:27.04314+00', 'extract', '01a26442-b936-7121-bb4a-9d83ec98d72b', 31, 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'stub', 'http://127.0.0.1:45923/v1', 'ok', NULL, 6, '{"ms": 6, "calls": 1}', NULL);
INSERT INTO public.model_call VALUES ('01a26442-c89e-75af-a342-534e376b5bf6', '2026-12-11 08:40:28.068861+00', 'embed', '01a26442-c628-7d66-a778-731fcfaff93f', 43, 'embed-8d25a27c3f95013c421fdd12864e7a23', 'stub-embed', 'http://127.0.0.1:45923/v1', 'ok', NULL, 5, '{"ms": 5, "calls": 1}', NULL);


--
-- Data for Name: observation_base; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.observation_base VALUES ('01a26442-b945-7567-876b-31ebb54a5f8f', '01a26442-b936-7121-bb4a-9d83ec98d72b');


--
-- Data for Name: owner_repair; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: projection_generation; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.projection_generation VALUES ('extract-d8a9fd422fba85bd396c2ac05fc61b75', 'extract', 'stub', 'http://127.0.0.1:45923/v1', '{"kind": "extract", "unit": "turn", "hints": 40, "model": "stub", "prompt": "a6fec3fe3aabc852", "aliases": "361e584289ae46a4", "confirm": "c1a68b38f8fcae60", "compiler": "extract-v16", "endpoint": "http://127.0.0.1:45923/v1", "revision": 1, "json_mode": true, "normalizer": "clean-v3", "predicates": "ec86a5ac4362f77d", "temperature": 0, "target_chars": 6000, "context_chars": 1000, "context_turns": 3}', '2026-12-11 08:40:23.913291+00', '2026-12-11 08:40:23.914579+00');
INSERT INTO public.projection_generation VALUES ('embed-8d25a27c3f95013c421fdd12864e7a23', 'embed', 'stub-embed', 'http://127.0.0.1:45923/v1', '{"kind": "embed", "model": "stub-embed", "chunker": "chunk-v1", "endpoint": "http://127.0.0.1:45923/v1", "max_chunks": 8, "normalizer": "clean-v3", "chunk_chars": 700, "document_profile": "plain"}', '2026-12-11 08:40:23.913291+00', '2026-12-11 08:40:23.91985+00');
INSERT INTO public.projection_generation VALUES ('summarize-7a3c488faa05d061d50bf9e894690f86', 'summarize', 'stub', 'http://127.0.0.1:45923/v1', '{"lag": 4, "kind": "summarize", "model": "stub", "prompt": "1cb5649d13d81671", "window": 8, "version": "summarize-v3", "endpoint": "http://127.0.0.1:45923/v1", "revision": 1, "json_mode": true, "normalizer": "clean-v3", "temperature": 0, "message_chars": 6000}', '2026-12-11 08:40:23.913291+00', '2026-12-11 08:40:23.92268+00');
INSERT INTO public.projection_generation VALUES ('canon-3aa92196a56f24772b3a815971fc5180', 'canon', 'stub', 'http://127.0.0.1:45923/v1', '{"kind": "canon", "model": "stub", "prompt": "c084747d55328ce7", "version": "canon-v1", "endpoint": "http://127.0.0.1:45923/v1", "revision": 1, "json_mode": true, "max_parts": 4, "normalizer": "clean-v3", "part_chars": 6000, "predicates": "9aebb33c40fcda7c", "temperature": 0}', '2026-12-11 08:40:23.913291+00', '2026-12-11 08:40:23.924686+00');
INSERT INTO public.projection_generation VALUES ('reveal-0cf9c711fe60428282f6caf946fc79e8', 'reveal', 'stub', 'http://127.0.0.1:45923/v1', '{"kind": "reveal", "model": "stub", "prompt": "799b88903bfe0c44", "version": "reveal-v1", "compiler": "extract-v15", "endpoint": "http://127.0.0.1:45923/v1", "revision": 1, "json_mode": true, "normalizer": "clean-v3", "temperature": 0, "target_chars": 6000, "context_chars": 1000, "context_turns": 3}', '2026-12-11 08:40:23.913291+00', '2026-12-11 08:40:23.929766+00');


--
-- Data for Name: retrieval_trace; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.retrieval_trace VALUES ('01a26442-b966-7b1d-ac81-1886d8e71e00', '01a26442-b936-7121-bb4a-9d83ec98d72b', '01a26442-b947-7665-89c7-032519bbbc16', 'Is Rin with you?', '[{"rrf": 0.03279, "sim": null, "score": 1.0, "position": 2, "user_score": 1.0, "revision_id": "01a26442-b942-7f10-9057-2f7097fbf5b6", "keyword_score": 1.0986, "host_logical_id": "5023eec9-422a-495e-a0d3-82b9bbbb203c"}]', '[]', '[{"rrf": 0.03279, "sim": null, "score": 1.0, "position": 2, "user_score": 1.0, "revision_id": "01a26442-b942-7f10-9057-2f7097fbf5b6", "keyword_score": 1.0986, "host_logical_id": "5023eec9-422a-495e-a0d3-82b9bbbb203c"}]', 0, '{"fit": 0.0, "cast": 0, "path": "normal", "embed": 17.95, "facts": 0, "placed": {"fact": 0, "claim": 0, "quote": 0, "state": 0, "secret": 0, "thread": 0, "excerpt": 0, "summary": 0, "source_time": 0, "state_history": 0}, "quotes": 0, "rested": 0, "vector": 1.67, "fits_at": null, "lexical": 6.1, "threads": 0, "coverage": 1.01, "keywords": 4.46, "extractor": "extract-d8a9fd422fba", "embed_wait": 1.84, "kept_facts": 0, "kept_state": 0, "memory_cut": 0, "quote_mode": "off", "scene_cast": ["{{user}}"], "below_floor": 0, "state_items": 0, "vector_mode": "on", "kept_threads": 0, "keyword_mode": "on", "lexical_mode": "on", "sidecar_total": 23.2, "ended_left_out": 0, "quote_withheld": 0, "keyword_withheld": 0, "replaced_left_out": 0, "embedding_projection": "embed-8d25a27c3f9501", "memory_mode_withheld": 0}', 'fresh', '2026-12-11 08:40:24.143724+00', 'packet-v19', 600, 3, '', '["430ed745-118e-4150-85ca-b738c45d0938", "5023eec9-422a-495e-a0d3-82b9bbbb203c", "ac520466-7011-4e4f-b6db-eea510dd6c8a", "f80ebfc7-118c-4299-8169-3ad5aaf4b679"]', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'embed-8d25a27c3f95013c421fdd12864e7a23', 'none', '{"fill": 1.0, "top_k": 5, "strict": false, "narrator": null, "canon_key": "canon-3aa92196a56f24772b3a815971fc5180", "first_cue": true, "threshold": 0.4, "rest_after": 2, "state_pins": [], "canon_facts": null, "canon_names": null, "facts_limit": 8, "events_limit": 3, "query_prefix": "", "replies_only": false, "source_clock": true, "history_marks": true, "name_variants": true, "state_changes": true, "summarize_key": "summarize-7a3c488faa05d061d50bf9e894690f86", "threads_limit": 3, "excerpt_anchor": "keywords", "vector_min_sim": 0.42, "embed_timeout_ms": 3000, "lexical_keywords": true, "keyword_particles": true, "lexical_timeout_ms": 300}', '[]', NULL, '[]');
INSERT INTO public.retrieval_trace VALUES ('01a26442-b994-7b3d-bb16-94bdc85b4c42', '01a26442-b936-7121-bb4a-9d83ec98d72b', '01a26442-b947-7665-89c7-032519bbbc16', 'Let''s check the market.', '[{"rrf": 0.03279, "sim": null, "score": 1.0, "position": 6, "user_score": 1.0, "revision_id": "01a26442-b975-7f55-8630-2c4661c78069", "keyword_score": 5.8377, "host_logical_id": "cb5c592a-f2d6-4abd-8d89-6b00b8d3caf4"}]', '[]', '[{"rrf": 0.03279, "sim": null, "score": 1.0, "position": 6, "user_score": 1.0, "revision_id": "01a26442-b975-7f55-8630-2c4661c78069", "keyword_score": 5.8377, "host_logical_id": "cb5c592a-f2d6-4abd-8d89-6b00b8d3caf4"}]', 0, '{"fit": 0.0, "cast": 0, "path": "normal", "embed": 7.27, "facts": 0, "placed": {"fact": 0, "claim": 0, "quote": 0, "state": 0, "secret": 0, "thread": 0, "excerpt": 0, "summary": 0, "source_time": 0, "state_history": 0}, "quotes": 0, "rested": 0, "vector": 1.03, "fits_at": null, "lexical": 3.6, "threads": 0, "coverage": 1.03, "keywords": 6.26, "extractor": "extract-d8a9fd422fba", "embed_wait": 0.01, "kept_facts": 0, "kept_state": 0, "memory_cut": 0, "quote_mode": "off", "scene_cast": ["{{user}}"], "below_floor": 0, "state_items": 0, "vector_mode": "on", "kept_threads": 0, "keyword_mode": "on", "lexical_mode": "on", "sidecar_total": 17.92, "ended_left_out": 0, "quote_withheld": 0, "keyword_withheld": 0, "replaced_left_out": 0, "embedding_projection": "embed-8d25a27c3f9501", "memory_mode_withheld": 0}', 'fresh', '2026-12-11 08:40:24.194531+00', 'packet-v19', 600, 7, '', '["17b45220-a097-43bb-90b5-c5ad7fb74858", "26bcfe8e-931b-453a-b99b-8a51b97f41f2", "91516a8b-00c4-4525-8386-33069849e722", "cb5c592a-f2d6-4abd-8d89-6b00b8d3caf4"]', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'embed-8d25a27c3f95013c421fdd12864e7a23', 'none', '{"fill": 1.0, "top_k": 5, "strict": false, "narrator": null, "canon_key": "canon-3aa92196a56f24772b3a815971fc5180", "first_cue": true, "threshold": 0.4, "rest_after": 2, "state_pins": [], "canon_facts": null, "canon_names": null, "facts_limit": 8, "events_limit": 3, "query_prefix": "", "replies_only": false, "source_clock": true, "history_marks": true, "name_variants": true, "state_changes": true, "summarize_key": "summarize-7a3c488faa05d061d50bf9e894690f86", "threads_limit": 3, "excerpt_anchor": "keywords", "vector_min_sim": 0.42, "embed_timeout_ms": 3000, "lexical_keywords": true, "keyword_particles": true, "lexical_timeout_ms": 300}', '[]', NULL, '[]');
INSERT INTO public.retrieval_trace VALUES ('01a26442-b9bb-7574-92cc-888c2fcf5137', '01a26442-b936-7121-bb4a-9d83ec98d72b', '01a26442-b947-7665-89c7-032519bbbc16', 'Where do we meet tonight?', '[{"rrf": 0.03279, "sim": null, "score": 1.0, "position": 10, "user_score": 1.0, "revision_id": "01a26442-b9a0-7222-87e0-90b4a8575fa4", "keyword_score": 4.7958, "host_logical_id": "8bc8d1cd-e869-49a8-9f80-d5c9040de75a"}]', '[]', '[{"rrf": 0.03279, "sim": null, "score": 1.0, "position": 10, "user_score": 1.0, "revision_id": "01a26442-b9a0-7222-87e0-90b4a8575fa4", "keyword_score": 4.7958, "host_logical_id": "8bc8d1cd-e869-49a8-9f80-d5c9040de75a"}]', 0, '{"fit": 0.0, "cast": 0, "path": "normal", "embed": 7.56, "facts": 0, "placed": {"fact": 0, "claim": 0, "quote": 0, "state": 0, "secret": 0, "thread": 0, "excerpt": 0, "summary": 0, "source_time": 0, "state_history": 0}, "quotes": 0, "rested": 0, "vector": 0.86, "fits_at": null, "lexical": 3.02, "threads": 0, "coverage": 0.88, "keywords": 4.57, "extractor": "extract-d8a9fd422fba", "embed_wait": 0.0, "kept_facts": 0, "kept_state": 0, "memory_cut": 0, "quote_mode": "off", "scene_cast": ["{{user}}"], "below_floor": 0, "state_items": 0, "vector_mode": "on", "kept_threads": 0, "keyword_mode": "on", "lexical_mode": "on", "sidecar_total": 14.77, "ended_left_out": 0, "quote_withheld": 0, "keyword_withheld": 0, "replaced_left_out": 0, "embedding_projection": "embed-8d25a27c3f9501", "memory_mode_withheld": 0}', 'fresh', '2026-12-11 08:40:24.236854+00', 'packet-v19', 600, 11, '', '["19318c96-3943-4187-bcd3-eb4376dbcd3c", "78dfaa34-ebe3-4de8-80c2-4aa3a77667ca", "8bc8d1cd-e869-49a8-9f80-d5c9040de75a", "96046819-0070-4daa-85bc-fd3125cf8ce4"]', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'embed-8d25a27c3f95013c421fdd12864e7a23', 'none', '{"fill": 1.0, "top_k": 5, "strict": false, "narrator": null, "canon_key": "canon-3aa92196a56f24772b3a815971fc5180", "first_cue": true, "threshold": 0.4, "rest_after": 2, "state_pins": [], "canon_facts": null, "canon_names": null, "facts_limit": 8, "events_limit": 3, "query_prefix": "", "replies_only": false, "source_clock": true, "history_marks": true, "name_variants": true, "state_changes": true, "summarize_key": "summarize-7a3c488faa05d061d50bf9e894690f86", "threads_limit": 3, "excerpt_anchor": "keywords", "vector_min_sim": 0.42, "embed_timeout_ms": 3000, "lexical_keywords": true, "keyword_particles": true, "lexical_timeout_ms": 300}', '[]', NULL, '[]');
INSERT INTO public.retrieval_trace VALUES ('01a26442-b9e6-7bd9-bc4c-00efe9d4613f', '01a26442-b936-7121-bb4a-9d83ec98d72b', '01a26442-b947-7665-89c7-032519bbbc16', 'Where is Mina now?', '[{"rrf": 0.03279, "sim": null, "score": 1.0, "position": 12, "user_score": 1.0, "revision_id": "01a26442-b9c6-7d55-8c57-6f26f912f176", "keyword_score": 0.7732, "host_logical_id": "17c2e067-24e4-4a42-bfb1-bd93e5257a37"}, {"rrf": 0.03151, "sim": null, "score": 0.4444, "position": 3, "user_score": 0.4444, "revision_id": "01a26442-b943-7d29-9090-1101bb0c0155", "keyword_score": 0.7732, "host_logical_id": "f80ebfc7-118c-4299-8169-3ad5aaf4b679"}, {"rrf": 0.03102, "sim": null, "score": 0.4444, "position": 1, "user_score": 0.4444, "revision_id": "01a26442-b941-7b56-a3aa-e8d18389e593", "keyword_score": 0.7732, "host_logical_id": "430ed745-118e-4150-85ca-b738c45d0938"}, {"rrf": 0.01613, "sim": null, "score": 0.0, "position": 11, "user_score": 0.0, "revision_id": "01a26442-b9a1-76b9-bac4-443687ed7ca7", "keyword_score": 0.7732, "host_logical_id": "19318c96-3943-4187-bcd3-eb4376dbcd3c"}, {"rrf": 0.01587, "sim": null, "score": 0.0, "position": 5, "user_score": 0.0, "revision_id": "01a26442-b973-7580-8d65-4c6c3aebb75f", "keyword_score": 0.7732, "host_logical_id": "91516a8b-00c4-4525-8386-33069849e722"}, {"rrf": 0.01562, "sim": null, "score": 0.0, "position": 4, "user_score": 0.0, "revision_id": "01a26442-b972-7edf-a8c1-b06dc31049e8", "keyword_score": 0.7732, "host_logical_id": "26bcfe8e-931b-453a-b99b-8a51b97f41f2"}]', '[{"turn": 0, "score": 0.03102, "revision_id": "01a26442-b941-7b56-a3aa-e8d18389e593"}, {"turn": 1, "score": 0.03151, "revision_id": "01a26442-b943-7d29-9090-1101bb0c0155"}, {"turn": 2, "score": 0.01562, "revision_id": "01a26442-b972-7edf-a8c1-b06dc31049e8"}, {"turn": 2, "score": 0.01587, "revision_id": "01a26442-b973-7580-8d65-4c6c3aebb75f"}]', '[{"rrf": 0.03279, "sim": null, "score": 1.0, "position": 12, "user_score": 1.0, "revision_id": "01a26442-b9c6-7d55-8c57-6f26f912f176", "keyword_score": 0.7732, "host_logical_id": "17c2e067-24e4-4a42-bfb1-bd93e5257a37"}, {"rrf": 0.01613, "sim": null, "score": 0.0, "position": 11, "user_score": 0.0, "revision_id": "01a26442-b9a1-76b9-bac4-443687ed7ca7", "keyword_score": 0.7732, "host_logical_id": "19318c96-3943-4187-bcd3-eb4376dbcd3c"}]', 227, '{"fit": 0.0, "cast": 0, "path": "normal", "embed": 8.66, "facts": 0, "placed": {"fact": 0, "claim": 0, "quote": 0, "state": 0, "secret": 0, "thread": 0, "excerpt": 4, "summary": 0, "source_time": 0, "state_history": 0}, "quotes": 0, "rested": 0, "vector": 1.03, "fits_at": null, "lexical": 2.91, "threads": 0, "coverage": 0.89, "keywords": 2.58, "extractor": "extract-d8a9fd422fba", "embed_lead": 20.55, "embed_wait": 0.01, "kept_facts": 0, "kept_state": 0, "memory_cut": 0, "quote_mode": "off", "scene_cast": ["{{user}}"], "below_floor": 0, "state_items": 0, "vector_mode": "on", "kept_threads": 0, "keyword_mode": "on", "lexical_mode": "on", "sidecar_total": 15.71, "ended_left_out": 0, "quote_withheld": 0, "keyword_withheld": 0, "replaced_left_out": 0, "embedding_projection": "embed-8d25a27c3f9501", "memory_mode_withheld": 0}', 'fresh', '2026-12-11 08:40:24.279081+00', 'packet-v19', 600, 12, '', '["17c2e067-24e4-4a42-bfb1-bd93e5257a37", "19318c96-3943-4187-bcd3-eb4376dbcd3c", "78dfaa34-ebe3-4de8-80c2-4aa3a77667ca", "8bc8d1cd-e869-49a8-9f80-d5c9040de75a"]', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'embed-8d25a27c3f95013c421fdd12864e7a23', 'none', '{"fill": 1.0, "top_k": 5, "strict": false, "narrator": null, "canon_key": "canon-3aa92196a56f24772b3a815971fc5180", "first_cue": true, "threshold": 0.4, "rest_after": 2, "state_pins": [], "canon_facts": null, "canon_names": null, "facts_limit": 8, "events_limit": 3, "query_prefix": "", "replies_only": false, "source_clock": true, "history_marks": true, "name_variants": true, "state_changes": true, "summarize_key": "summarize-7a3c488faa05d061d50bf9e894690f86", "threads_limit": 3, "excerpt_anchor": "keywords", "vector_min_sim": 0.42, "embed_timeout_ms": 3000, "lexical_keywords": true, "keyword_particles": true, "lexical_timeout_ms": 300}', '[{"ref": {"revision": "01a26442-b943-7d29-9090-1101bb0c0155"}, "tok": 28, "why": "placed", "kind": "excerpt", "text": "Rin is Mina''s sister. Rin went to the harbor.", "turn": 1, "label": "required", "marks": {"unextracted": true}, "placed": true}, {"ref": {"revision": "01a26442-b941-7b56-a3aa-e8d18389e593"}, "tok": 29, "why": "placed", "kind": "excerpt", "text": "Mina is in the old chapel. Mina has the brass key.", "turn": 0, "label": "supportive", "marks": {"unextracted": true}, "placed": true}, {"ref": {"revision": "01a26442-b973-7580-8d65-4c6c3aebb75f"}, "tok": 30, "why": "placed", "kind": "excerpt", "text": "Mina promised Takumi to return before the bell rings.", "turn": 2, "label": "supportive", "marks": {"unextracted": true}, "placed": true}, {"ref": {"revision": "01a26442-b972-7edf-a8c1-b06dc31049e8"}, "tok": 23, "why": "placed", "kind": "excerpt", "text": "What did Mina say before she left?", "turn": 2, "label": "supportive", "marks": {"unextracted": true}, "placed": true}]', NULL, '[]');
INSERT INTO public.retrieval_trace VALUES ('01a26442-bff5-7b35-b3ae-42d5e5dfaa7d', '01a26442-b936-7121-bb4a-9d83ec98d72b', '01a26442-bfdf-7a01-a139-c37d451d5097', 'And the compass?', '[{"rrf": 0.04741, "sim": 0.2407, "score": 0.75, "position": 9, "user_score": 0.75, "revision_id": "01a26442-b99f-7b39-9d28-55d431bb1da7", "keyword_score": 2.0149, "host_logical_id": "78dfaa34-ebe3-4de8-80c2-4aa3a77667ca"}, {"rrf": 0.03279, "sim": null, "score": 1.0, "position": 14, "user_score": 1.0, "revision_id": "01a26442-bfd9-724a-8b6b-72d52e8d88f4", "keyword_score": 2.0149, "host_logical_id": "43db6731-46ca-4fbc-9a86-2e682115abf2"}, {"rrf": 0.01639, "sim": 0.7934, "score": 0.0, "position": 1, "user_score": 0.0, "revision_id": "01a26442-b941-7b56-a3aa-e8d18389e593", "keyword_score": 0.0, "host_logical_id": "430ed745-118e-4150-85ca-b738c45d0938"}, {"rrf": 0.01613, "sim": 0.6967, "score": 0.0, "position": 0, "user_score": 0.0, "revision_id": "01a26442-b93f-77d9-b114-72cfcd0be246", "keyword_score": 0.0, "host_logical_id": "ac520466-7011-4e4f-b6db-eea510dd6c8a"}, {"rrf": 0.01587, "sim": 0.6691, "score": 0.0, "position": 7, "user_score": 0.0, "revision_id": "01a26442-b975-7cef-aaa7-a857e1005f65", "keyword_score": 0.0, "host_logical_id": "17b45220-a097-43bb-90b5-c5ad7fb74858"}, {"rrf": 0.01562, "sim": 0.4307, "score": 0.0, "position": 5, "user_score": 0.0, "revision_id": "01a26442-b973-7580-8d65-4c6c3aebb75f", "keyword_score": 0.0, "host_logical_id": "91516a8b-00c4-4525-8386-33069849e722"}]', '[{"turn": 4, "score": 0.04741, "revision_id": "01a26442-b99f-7b39-9d28-55d431bb1da7"}]', '[{"rrf": 0.03279, "sim": null, "score": 1.0, "position": 14, "user_score": 1.0, "revision_id": "01a26442-bfd9-724a-8b6b-72d52e8d88f4", "keyword_score": 2.0149, "host_logical_id": "43db6731-46ca-4fbc-9a86-2e682115abf2"}]', 222, '{"fit": 0.0, "cast": 2, "path": "normal", "embed": 8.28, "facts": 0, "placed": {"fact": 2, "claim": 0, "quote": 0, "state": 0, "secret": 0, "thread": 0, "excerpt": 1, "summary": 0, "source_time": 0, "state_history": 0}, "quotes": 0, "rested": 0, "vector": 1.26, "fits_at": null, "lexical": 2.63, "threads": 0, "coverage": 1.17, "keywords": 2.49, "extractor": "extract-d8a9fd422fba", "embed_lead": 17.34, "embed_wait": 0.0, "kept_facts": 2, "kept_state": 0, "memory_cut": 0, "quote_mode": "off", "scene_cast": ["Mina", "{{user}}"], "below_floor": 3, "state_items": 0, "vector_mode": "on", "kept_threads": 0, "keyword_mode": "on", "lexical_mode": "on", "sidecar_total": 16.34, "ended_left_out": 0, "quote_withheld": 0, "keyword_withheld": 0, "replaced_left_out": 1, "embedding_projection": "embed-8d25a27c3f9501", "memory_mode_withheld": 0}', 'fresh', '2026-12-11 08:40:25.829694+00', 'packet-v19', 600, 14, '', '["17c2e067-24e4-4a42-bfb1-bd93e5257a37", "19318c96-3943-4187-bcd3-eb4376dbcd3c", "43db6731-46ca-4fbc-9a86-2e682115abf2", "65e96ca9-e680-4200-9acd-ca3f27ef5207"]', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'embed-8d25a27c3f95013c421fdd12864e7a23', 'none', '{"fill": 1.0, "top_k": 5, "strict": false, "narrator": null, "canon_key": "canon-3aa92196a56f24772b3a815971fc5180", "first_cue": true, "threshold": 0.4, "rest_after": 2, "state_pins": [], "canon_facts": null, "canon_names": null, "facts_limit": 8, "events_limit": 3, "query_prefix": "", "replies_only": false, "source_clock": true, "history_marks": true, "name_variants": true, "state_changes": true, "summarize_key": "summarize-7a3c488faa05d061d50bf9e894690f86", "threads_limit": 3, "excerpt_anchor": "keywords", "vector_min_sim": 0.42, "embed_timeout_ms": 3000, "lexical_keywords": true, "keyword_particles": true, "lexical_timeout_ms": 300}', '[{"ref": {"assertion": 7}, "tok": 55, "why": "placed", "kind": "fact", "text": "Mina located in bell tower", "turn": 5, "label": "required", "placed": true, "content": "bell tower", "section": "cast"}, {"ref": {"assertion": 2}, "tok": 20, "why": "placed", "kind": "fact", "text": "Mina possesses brass key", "turn": 0, "label": "required", "placed": true, "content": "brass key", "section": "cast"}, {"ref": {"revision": "01a26442-b99f-7b39-9d28-55d431bb1da7"}, "tok": 30, "why": "placed", "kind": "excerpt", "text": "Rin has the silver compass. The gulls are loud today.", "turn": 4, "label": "required", "marks": {"unextracted": true}, "placed": true}, {"ref": {"revision": "01a26442-b93f-77d9-b114-72cfcd0be246"}, "tok": 0, "why": "below_floor", "kind": "excerpt", "text": "We should rest somewhere safe.", "turn": 0, "label": "supportive", "placed": false}, {"ref": {"revision": "01a26442-b975-7cef-aaa7-a857e1005f65"}, "tok": 0, "why": "below_floor", "kind": "excerpt", "text": "Idle reply about lanterns and rain.", "turn": 3, "label": "supportive", "marks": {"unextracted": true}, "placed": false}, {"ref": {"revision": "01a26442-b973-7580-8d65-4c6c3aebb75f"}, "tok": 0, "why": "below_floor", "kind": "excerpt", "text": "Mina promised Takumi to return before the bell rings.", "turn": 2, "label": "supportive", "marks": {"unextracted": true}, "placed": false}]', NULL, '[]');
INSERT INTO public.retrieval_trace VALUES ('01a26442-c018-7086-b4bd-73b207453315', '01a26442-b936-7121-bb4a-9d83ec98d72b', '01a26442-bfdf-7a01-a139-c37d451d5097', 'compass', '[{"rrf": 0.04615, "sim": -0.5878, "score": 1.0, "position": 9, "user_score": 1.0, "revision_id": "01a26442-b99f-7b39-9d28-55d431bb1da7", "keyword_score": 2.0149, "host_logical_id": "78dfaa34-ebe3-4de8-80c2-4aa3a77667ca"}, {"rrf": 0.03279, "sim": null, "score": 1.0, "position": 14, "user_score": 1.0, "revision_id": "01a26442-bfd9-724a-8b6b-72d52e8d88f4", "keyword_score": 2.0149, "host_logical_id": "43db6731-46ca-4fbc-9a86-2e682115abf2"}, {"rrf": 0.01639, "sim": 0.4581, "score": 0.0, "position": 11, "user_score": 0.0, "revision_id": "01a26442-b9a1-76b9-bac4-443687ed7ca7", "keyword_score": 0.0, "host_logical_id": "19318c96-3943-4187-bcd3-eb4376dbcd3c"}]', '[{"turn": 4, "score": 0.04615, "revision_id": "01a26442-b99f-7b39-9d28-55d431bb1da7"}]', '[{"rrf": 0.03279, "sim": null, "score": 1.0, "position": 14, "user_score": 1.0, "revision_id": "01a26442-bfd9-724a-8b6b-72d52e8d88f4", "keyword_score": 2.0149, "host_logical_id": "43db6731-46ca-4fbc-9a86-2e682115abf2"}]', 222, '{"fit": 0.0, "cast": 2, "path": "normal", "embed": 7.0, "facts": 0, "placed": {"fact": 2, "claim": 0, "quote": 0, "state": 0, "secret": 0, "thread": 0, "excerpt": 1, "summary": 0, "source_time": 0, "state_history": 0}, "quotes": 0, "rested": 0, "vector": 0.94, "fits_at": null, "lexical": 3.04, "threads": 0, "coverage": 1.4, "keywords": 3.32, "extractor": "extract-d8a9fd422fba", "embed_wait": 0.0, "kept_facts": 2, "kept_state": 0, "memory_cut": 0, "quote_mode": "off", "scene_cast": ["Mina", "{{user}}"], "below_floor": 0, "state_items": 0, "vector_mode": "on", "kept_threads": 0, "keyword_mode": "on", "lexical_mode": "on", "sidecar_total": 17.13, "ended_left_out": 0, "quote_withheld": 0, "keyword_withheld": 0, "replaced_left_out": 0, "embedding_projection": "embed-8d25a27c3f9501", "memory_mode_withheld": 0}', 'fresh', '2026-12-11 08:40:25.863076+00', 'packet-v19', 600, 15, '', '["17c2e067-24e4-4a42-bfb1-bd93e5257a37", "43db6731-46ca-4fbc-9a86-2e682115abf2", "4538d494-58c4-4cee-b870-2f64562d3ce5", "65e96ca9-e680-4200-9acd-ca3f27ef5207"]', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'embed-8d25a27c3f95013c421fdd12864e7a23', 'none', '{"fill": 1.0, "top_k": 5, "strict": false, "narrator": null, "canon_key": "canon-3aa92196a56f24772b3a815971fc5180", "first_cue": true, "threshold": 0.4, "rest_after": 2, "state_pins": [], "canon_facts": null, "canon_names": null, "facts_limit": 8, "events_limit": 3, "query_prefix": "", "replies_only": false, "source_clock": true, "history_marks": true, "name_variants": true, "state_changes": true, "summarize_key": "summarize-7a3c488faa05d061d50bf9e894690f86", "threads_limit": 3, "excerpt_anchor": "keywords", "vector_min_sim": 0.42, "embed_timeout_ms": 3000, "lexical_keywords": true, "keyword_particles": true, "lexical_timeout_ms": 300}', '[{"ref": {"assertion": 7}, "tok": 55, "why": "placed", "kind": "fact", "text": "Mina located in bell tower", "turn": 5, "label": "required", "placed": true, "content": "bell tower", "section": "cast"}, {"ref": {"assertion": 2}, "tok": 20, "why": "placed", "kind": "fact", "text": "Mina possesses brass key", "turn": 0, "label": "required", "placed": true, "content": "brass key", "section": "cast"}, {"ref": {"revision": "01a26442-b99f-7b39-9d28-55d431bb1da7"}, "tok": 30, "why": "placed", "kind": "excerpt", "text": "Rin has the silver compass. The gulls are loud today.", "turn": 4, "label": "required", "marks": {"unextracted": true}, "placed": true}, {"ref": {"revision": "01a26442-b9a1-76b9-bac4-443687ed7ca7"}, "tok": 0, "why": "repeats", "kind": "excerpt", "text": "Mina moved to the bell tower.", "turn": 5, "label": "supportive", "placed": false, "repeats": {"assertion": 7}}]', NULL, '[]');
INSERT INTO public.retrieval_trace VALUES ('01a26442-c03d-71c9-aaee-bf8230b8c8f2', '01a26442-b936-7121-bb4a-9d83ec98d72b', '01a26442-c028-7168-b309-e926bfd51e41', 'Let''s go.', '[{"rrf": 0.04865, "sim": 0.5775, "score": 0.6667, "position": 6, "user_score": 0.6667, "revision_id": "01a26442-b975-7f55-8630-2c4661c78069", "keyword_score": 2.0794, "host_logical_id": "cb5c592a-f2d6-4abd-8d89-6b00b8d3caf4"}, {"rrf": 0.03279, "sim": null, "score": 1.0, "position": 16, "user_score": 1.0, "revision_id": "01a26442-c025-7a86-9302-be4798605684", "keyword_score": 2.0794, "host_logical_id": "a286bbba-1105-4a53-ad79-bc634369034a"}]', '[{"turn": 3, "score": 0.04865, "revision_id": "01a26442-b975-7f55-8630-2c4661c78069"}]', '[{"rrf": 0.03279, "sim": null, "score": 1.0, "position": 16, "user_score": 1.0, "revision_id": "01a26442-c025-7a86-9302-be4798605684", "keyword_score": 2.0794, "host_logical_id": "a286bbba-1105-4a53-ad79-bc634369034a"}]', 138, '{"fit": 0.0, "cast": 0, "path": "normal", "embed": 7.94, "facts": 0, "placed": {"fact": 0, "claim": 0, "quote": 0, "state": 0, "secret": 0, "thread": 0, "excerpt": 1, "summary": 0, "source_time": 0, "state_history": 0}, "quotes": 0, "rested": 0, "vector": 0.99, "fits_at": null, "lexical": 2.79, "threads": 0, "coverage": 1.09, "keywords": 2.58, "extractor": "extract-d8a9fd422fba", "embed_lead": 15.88, "embed_wait": 0.0, "kept_facts": 0, "kept_state": 0, "memory_cut": 0, "quote_mode": "off", "scene_cast": ["{{user}}"], "below_floor": 0, "state_items": 0, "vector_mode": "on", "kept_threads": 0, "keyword_mode": "on", "lexical_mode": "on", "sidecar_total": 14.06, "ended_left_out": 0, "quote_withheld": 0, "keyword_withheld": 0, "replaced_left_out": 0, "embedding_projection": "embed-8d25a27c3f9501", "memory_mode_withheld": 0}', 'fresh', '2026-12-11 08:40:25.903942+00', 'packet-v19', 600, 16, '', '["43db6731-46ca-4fbc-9a86-2e682115abf2", "4538d494-58c4-4cee-b870-2f64562d3ce5", "65e96ca9-e680-4200-9acd-ca3f27ef5207", "a286bbba-1105-4a53-ad79-bc634369034a"]', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'embed-8d25a27c3f95013c421fdd12864e7a23', 'none', '{"fill": 1.0, "top_k": 5, "strict": false, "narrator": null, "canon_key": "canon-3aa92196a56f24772b3a815971fc5180", "first_cue": true, "threshold": 0.4, "rest_after": 2, "state_pins": [], "canon_facts": null, "canon_names": null, "facts_limit": 8, "events_limit": 3, "query_prefix": "", "replies_only": false, "source_clock": true, "history_marks": true, "name_variants": true, "state_changes": true, "summarize_key": "summarize-7a3c488faa05d061d50bf9e894690f86", "threads_limit": 3, "excerpt_anchor": "keywords", "vector_min_sim": 0.42, "embed_timeout_ms": 3000, "lexical_keywords": true, "keyword_particles": true, "lexical_timeout_ms": 300}', '[{"ref": {"revision": "01a26442-b975-7f55-8630-2c4661c78069"}, "tok": 20, "why": "placed", "kind": "excerpt", "text": "Let''s check the market.", "turn": 3, "label": "required", "marks": {"unextracted": true}, "placed": true}]', NULL, '[]');
INSERT INTO public.retrieval_trace VALUES ('01a26442-c663-7c34-b6d1-d55649c98f10', '01a26442-c628-7d66-a778-731fcfaff93f', '01a26442-c638-75b3-9ed8-754c7a5a264c', 'Where is Rin?', '[{"rrf": 0.04865, "sim": 0.9161, "score": 0.5385, "position": 3, "user_score": 0.5385, "revision_id": "01a26442-c630-7f08-a982-04aa84a7e4a0", "keyword_score": 0.8473, "host_logical_id": "1999f6de-9b09-4609-bd20-b2e596ecd89e"}, {"rrf": 0.04742, "sim": -0.2529, "score": 0.6154, "position": 2, "user_score": 0.6154, "revision_id": "01a26442-c630-73ed-9093-af2262e36aaa", "keyword_score": 0.8473, "host_logical_id": "98560675-d079-4c1a-93a8-b0a535d4c019"}, {"rrf": 0.01639, "sim": null, "score": 0.0, "position": 7, "user_score": 0.0, "revision_id": "01a26442-c635-7d4f-908d-2f23ddb28f8a", "keyword_score": 0.8473, "host_logical_id": "785adf7e-d5e2-4059-bca7-2d2e10e6b607"}, {"rrf": 0.01613, "sim": 0.5809, "score": 0.0, "position": 1, "user_score": 0.0, "revision_id": "01a26442-c62f-750d-b156-be4746feb64f", "keyword_score": 0.0, "host_logical_id": "63f27054-4d08-47e2-b33b-bb716ea5d01a"}]', '[{"turn": 1, "score": 0.04742, "revision_id": "01a26442-c630-73ed-9093-af2262e36aaa"}, {"turn": 1, "score": 0.04865, "revision_id": "01a26442-c630-7f08-a982-04aa84a7e4a0"}]', '[{"rrf": 0.01639, "sim": null, "score": 0.0, "position": 7, "user_score": 0.0, "revision_id": "01a26442-c635-7d4f-908d-2f23ddb28f8a", "keyword_score": 0.8473, "host_logical_id": "785adf7e-d5e2-4059-bca7-2d2e10e6b607"}]', 298, '{"fit": 0.0, "cast": 3, "path": "normal", "embed": 8.68, "facts": 1, "placed": {"fact": 4, "claim": 0, "quote": 0, "state": 0, "secret": 0, "thread": 0, "excerpt": 2, "summary": 0, "source_time": 0, "state_history": 0}, "quotes": 0, "rested": 0, "vector": 0.71, "fits_at": null, "lexical": 4.84, "threads": 0, "coverage": 0.96, "keywords": 3.49, "extractor": "extract-d8a9fd422fba", "embed_wait": 0.0, "kept_facts": 4, "kept_state": 0, "memory_cut": 0, "quote_mode": "off", "scene_cast": ["Mina", "Rin", "Takumi"], "below_floor": 1, "state_items": 0, "vector_mode": "on", "kept_threads": 0, "keyword_mode": "on", "lexical_mode": "on", "sidecar_total": 16.55, "ended_left_out": 0, "quote_withheld": 0, "keyword_withheld": 0, "replaced_left_out": 0, "embedding_projection": "embed-8d25a27c3f9501", "memory_mode_withheld": 0}', 'fresh', '2026-12-11 08:40:27.475026+00', 'packet-v19', 600, 7, '', '["785adf7e-d5e2-4059-bca7-2d2e10e6b607", "9f2e317a-f981-44df-8de1-82290abeb0dc", "f8d2f5dc-7ae5-40ba-bf91-aa4da5281ab3", "fc1de969-6287-4a69-9983-99c46ccc60f5"]', 'extract-d8a9fd422fba85bd396c2ac05fc61b75', 'embed-8d25a27c3f95013c421fdd12864e7a23', 'none', '{"fill": 1.0, "top_k": 5, "strict": false, "narrator": null, "canon_key": "canon-3aa92196a56f24772b3a815971fc5180", "first_cue": true, "threshold": 0.4, "rest_after": 2, "state_pins": [], "canon_facts": null, "canon_names": null, "facts_limit": 8, "events_limit": 3, "query_prefix": "", "replies_only": false, "source_clock": true, "history_marks": true, "name_variants": true, "state_changes": true, "summarize_key": "summarize-7a3c488faa05d061d50bf9e894690f86", "threads_limit": 3, "excerpt_anchor": "keywords", "vector_min_sim": 0.42, "embed_timeout_ms": 3000, "lexical_keywords": true, "keyword_particles": true, "lexical_timeout_ms": 300}', '[{"ref": {"assertion": 16}, "tok": 55, "why": "placed", "kind": "fact", "text": "Rin located in lighthouse", "turn": 1, "label": "required", "placed": true, "content": "lighthouse", "section": "cast"}, {"ref": {"assertion": 14}, "tok": 34, "why": "placed", "kind": "fact", "text": "Mina located in old chapel", "turn": 0, "label": "required", "placed": true, "content": "old chapel", "section": "cast"}, {"ref": {"assertion": 15}, "tok": 20, "why": "placed", "kind": "fact", "text": "Mina possesses brass key", "turn": 0, "label": "required", "placed": true, "content": "brass key", "section": "cast"}, {"ref": {"assertion": 17}, "tok": 28, "why": "placed", "kind": "fact", "text": "Rin relationship Mina: rival", "turn": 1, "label": "required", "placed": true, "content": "rival"}, {"ref": {"revision": "01a26442-c630-7f08-a982-04aa84a7e4a0"}, "tok": 29, "why": "placed", "kind": "excerpt", "text": "Rin is Mina''s rival. Rin went to the lighthouse.", "turn": 1, "label": "required", "placed": true}, {"ref": {"revision": "01a26442-c630-73ed-9093-af2262e36aaa"}, "tok": 18, "why": "placed", "kind": "excerpt", "text": "Is Rin with you?", "turn": 1, "label": "supportive", "placed": true}, {"ref": {"revision": "01a26442-c62f-750d-b156-be4746feb64f"}, "tok": 0, "why": "below_floor", "kind": "excerpt", "text": "Mina is in the old chapel. Mina has the brass key.", "turn": 0, "label": "supportive", "placed": false}]', NULL, '[]');


--
-- Data for Name: revision_embedding; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.revision_embedding VALUES ('01a26442-b9c6-7d55-8c57-6f26f912f176', 'stub-embed', 0, 8, 0, 18, '[-0.233931,-0.15847,0.586086,0.1635,-0.173562,0.465347,-0.0729463,-0.54584]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.373848+00', '{"ms": 22, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-b9a1-76b9-bac4-443687ed7ca7', 'stub-embed', 0, 8, 0, 29, '[0.271687,-0.046505,-0.433231,0.257001,0.565403,0.0905623,-0.183572,-0.555612]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.395613+00', '{"ms": 6, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-b9a0-7222-87e0-90b4a8575fa4', 'stub-embed', 0, 8, 0, 25, '[-0.241049,0.405869,-0.381146,0.0473857,-0.265772,0.455315,0.364664,-0.467677]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.416045+00', '{"ms": 6, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-b99f-7b39-9d28-55d431bb1da7', 'stub-embed', 0, 8, 0, 53, '[0.0115691,0.590025,-0.354015,-0.340132,-0.247579,-0.0347073,-0.391036,-0.44194]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.434885+00', '{"ms": 5, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-b99e-764b-8c99-4bbe2b7f873d', 'stub-embed', 0, 8, 0, 25, '[-0.163073,-0.203126,-0.529272,-0.140186,-0.0658014,0.391947,-0.512106,-0.46061]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.456776+00', '{"ms": 8, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-b975-7cef-aaa7-a857e1005f65', 'stub-embed', 0, 8, 0, 35, '[0.393995,0.322822,0.521091,0.521091,0.0432124,0.317738,0.307571,0.00762572]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.475588+00', '{"ms": 5, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-b975-7f55-8630-2c4661c78069', 'stub-embed', 0, 8, 0, 23, '[0.190974,-0.374309,0.384494,-0.33866,-0.0738432,0.231715,-0.5882,0.394679]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.497312+00', '{"ms": 5, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-b973-7580-8d65-4c6c3aebb75f', 'stub-embed', 0, 8, 0, 53, '[0.301112,0.390946,0.281149,-0.417564,-0.367656,0.221259,0.390946,-0.407582]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.515907+00', '{"ms": 5, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-b972-7edf-a8c1-b06dc31049e8', 'stub-embed', 0, 8, 0, 34, '[-0.527883,-0.229689,-0.648772,0.0523853,-0.0765631,0.302223,0.33446,-0.189393]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.535454+00', '{"ms": 6, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-b943-7d29-9090-1101bb0c0155', 'stub-embed', 0, 8, 0, 45, '[0.00244447,-0.422893,-0.422893,0.30067,-0.0268892,0.540228,0.418004,0.290892]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.556145+00', '{"ms": 6, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-b942-7f10-9057-2f7097fbf5b6', 'stub-embed', 0, 8, 0, 16, '[-0.200389,-0.403031,0.385018,0.0788048,0.398527,-0.461571,0.240918,-0.461571]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.578163+00', '{"ms": 8, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-b941-7b56-a3aa-e8d18389e593', 'stub-embed', 0, 8, 0, 50, '[0.608081,0.251967,-0.0839891,0.104147,0.359474,0.245248,0.258687,-0.54089]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.59714+00', '{"ms": 6, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-b93f-77d9-b114-72cfcd0be246', 'stub-embed', 0, 8, 0, 30, '[0.40009,0.258882,0.626023,-0.211812,0.10826,0.550712,-0.0706041,0.127087]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.614708+00', '{"ms": 5, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-c025-7a86-9302-be4798605684', 'stub-embed', 0, 8, 0, 9, '[0.431965,-0.245728,0.0181063,0.380232,-0.406098,0.230209,-0.540602,0.31298]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:26.806406+00', '{"ms": 5, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-c024-788e-9235-b0441346e776', 'stub-embed', 0, 8, 0, 27, '[-0.383691,0.28722,-0.370536,-0.0898933,-0.120589,0.550322,-0.225829,0.506472]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:26.824564+00', '{"ms": 5, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-bfd9-724a-8b6b-72d52e8d88f4', 'stub-embed', 0, 8, 0, 16, '[0.543079,0.579113,0.239367,0.0694935,0.393797,0.321729,-0.0334598,-0.218776]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:26.842276+00', '{"ms": 5, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-bfd8-7bd7-9d4a-88ddf17b41b4', 'stub-embed', 0, 8, 0, 31, '[-0.366575,0.115356,-0.176879,-0.45886,-0.433225,-0.238402,-0.146117,-0.587033]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:26.859339+00', '{"ms": 5, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-bfd7-7727-b7d0-e0fb0cf96325', 'stub-embed', 0, 8, 0, 48, '[0.293462,-0.419512,-0.395878,-0.238315,-0.187107,0.321035,0.454964,-0.423452]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:26.881677+00', '{"ms": 9, "calls": 1}');
INSERT INTO public.revision_embedding VALUES ('01a26442-c630-73ed-9093-af2262e36aaa', 'stub-embed', 0, 8, 0, 16, '[-0.200389,-0.403031,0.385018,0.0788048,0.398527,-0.461571,0.240918,-0.461571]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.578163+00', '{"calls": 0, "inherited_from": "01a26442-b942-7f10-9057-2f7097fbf5b6"}');
INSERT INTO public.revision_embedding VALUES ('01a26442-c62f-750d-b156-be4746feb64f', 'stub-embed', 0, 8, 0, 50, '[0.608081,0.251967,-0.0839891,0.104147,0.359474,0.245248,0.258687,-0.54089]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.59714+00', '{"calls": 0, "inherited_from": "01a26442-b941-7b56-a3aa-e8d18389e593"}');
INSERT INTO public.revision_embedding VALUES ('01a26442-c631-7840-a72b-cba3b8169682', 'stub-embed', 0, 8, 0, 34, '[-0.527883,-0.229689,-0.648772,0.0523853,-0.0765631,0.302223,0.33446,-0.189393]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.535454+00', '{"calls": 0, "inherited_from": "01a26442-b972-7edf-a8c1-b06dc31049e8"}');
INSERT INTO public.revision_embedding VALUES ('01a26442-c62e-711f-9373-2f3225d50bec', 'stub-embed', 0, 8, 0, 30, '[0.40009,0.258882,0.626023,-0.211812,0.10826,0.550712,-0.0706041,0.127087]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.614708+00', '{"calls": 0, "inherited_from": "01a26442-b93f-77d9-b114-72cfcd0be246"}');
INSERT INTO public.revision_embedding VALUES ('01a26442-c630-7f08-a982-04aa84a7e4a0', 'stub-embed', 0, 8, 0, 48, '[0.293462,-0.419512,-0.395878,-0.238315,-0.187107,0.321035,0.454964,-0.423452]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:26.881677+00', '{"calls": 0, "inherited_from": "01a26442-bfd7-7727-b7d0-e0fb0cf96325"}');
INSERT INTO public.revision_embedding VALUES ('01a26442-c632-7473-bbb7-5fbc8ed6fdc4', 'stub-embed', 0, 8, 0, 53, '[0.301112,0.390946,0.281149,-0.417564,-0.367656,0.221259,0.390946,-0.407582]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:25.515907+00', '{"calls": 0, "inherited_from": "01a26442-b973-7580-8d65-4c6c3aebb75f"}');
INSERT INTO public.revision_embedding VALUES ('01a26442-c635-7d4f-908d-2f23ddb28f8a', 'stub-embed', 0, 8, 0, 24, '[0.162346,-0.189033,-0.527068,-0.406976,-0.309124,-0.340259,-0.233511,0.478142]', 'embed-8d25a27c3f95013c421fdd12864e7a23', '2026-12-11 08:40:28.070941+00', '{"ms": 5, "calls": 1}');


--
-- Data for Name: revision_text; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.revision_text VALUES ('01a26442-b93f-77d9-b114-72cfcd0be246', 'clean-v3', 'We should rest somewhere safe.', 30, 30, '2026-12-11 08:40:24.12557+00');
INSERT INTO public.revision_text VALUES ('01a26442-b941-7b56-a3aa-e8d18389e593', 'clean-v3', 'Mina is in the old chapel. Mina has the brass key.', 50, 50, '2026-12-11 08:40:24.12557+00');
INSERT INTO public.revision_text VALUES ('01a26442-b942-7f10-9057-2f7097fbf5b6', 'clean-v3', 'Is Rin with you?', 16, 16, '2026-12-11 08:40:24.12557+00');
INSERT INTO public.revision_text VALUES ('01a26442-b943-7d29-9090-1101bb0c0155', 'clean-v3', 'Rin is Mina''s sister. Rin went to the harbor.', 45, 45, '2026-12-11 08:40:24.12557+00');
INSERT INTO public.revision_text VALUES ('01a26442-b972-7edf-a8c1-b06dc31049e8', 'clean-v3', 'What did Mina say before she left?', 34, 34, '2026-12-11 08:40:24.177358+00');
INSERT INTO public.revision_text VALUES ('01a26442-b973-7580-8d65-4c6c3aebb75f', 'clean-v3', 'Mina promised Takumi to return before the bell rings.', 53, 53, '2026-12-11 08:40:24.177358+00');
INSERT INTO public.revision_text VALUES ('01a26442-b975-7f55-8630-2c4661c78069', 'clean-v3', 'Let''s check the market.', 23, 23, '2026-12-11 08:40:24.177358+00');
INSERT INTO public.revision_text VALUES ('01a26442-b975-7cef-aaa7-a857e1005f65', 'clean-v3', 'Idle reply about lanterns and rain.', 35, 35, '2026-12-11 08:40:24.177358+00');
INSERT INTO public.revision_text VALUES ('01a26442-b99e-764b-8c99-4bbe2b7f873d', 'clean-v3', 'Any news from the harbor?', 25, 25, '2026-12-11 08:40:24.221884+00');
INSERT INTO public.revision_text VALUES ('01a26442-b99f-7b39-9d28-55d431bb1da7', 'clean-v3', 'Rin has the silver compass. The gulls are loud today.', 53, 53, '2026-12-11 08:40:24.221884+00');
INSERT INTO public.revision_text VALUES ('01a26442-b9a0-7222-87e0-90b4a8575fa4', 'clean-v3', 'Where do we meet tonight?', 25, 25, '2026-12-11 08:40:24.221884+00');
INSERT INTO public.revision_text VALUES ('01a26442-b9a1-76b9-bac4-443687ed7ca7', 'clean-v3', 'Mina moved to the bell tower.', 29, 29, '2026-12-11 08:40:24.221884+00');
INSERT INTO public.revision_text VALUES ('01a26442-b9c6-7d55-8c57-6f26f912f176', 'clean-v3', 'Where is Mina now?', 18, 18, '2026-12-11 08:40:24.261298+00');
INSERT INTO public.revision_text VALUES ('01a26442-bfd7-7727-b7d0-e0fb0cf96325', 'clean-v3', 'Rin is Mina''s rival. Rin went to the lighthouse.', 48, 48, '2026-12-11 08:40:25.814885+00');
INSERT INTO public.revision_text VALUES ('01a26442-bfd8-7bd7-9d4a-88ddf17b41b4', 'clean-v3', 'Mina keeps the brass key close.', 31, 31, '2026-12-11 08:40:25.814885+00');
INSERT INTO public.revision_text VALUES ('01a26442-bfd9-724a-8b6b-72d52e8d88f4', 'clean-v3', 'And the compass?', 16, 16, '2026-12-11 08:40:25.814885+00');
INSERT INTO public.revision_text VALUES ('01a26442-bfff-78a4-95f9-e469ff0df93b', 'clean-v3', 'Rin carries the silver compass and a map.', 41, 41, '2026-12-11 08:40:25.85462+00');
INSERT INTO public.revision_text VALUES ('01a26442-c023-7737-be56-1f834429d841', 'clean-v3', 'Any news from the harbor?', 25, 25, '2026-12-11 08:40:25.889991+00');
INSERT INTO public.revision_text VALUES ('01a26442-c024-788e-9235-b0441346e776', 'clean-v3', 'Rin has the silver compass.', 27, 27, '2026-12-11 08:40:25.889991+00');
INSERT INTO public.revision_text VALUES ('01a26442-c025-7a86-9302-be4798605684', 'clean-v3', 'Let''s go.', 9, 9, '2026-12-11 08:40:25.889991+00');
INSERT INTO public.revision_text VALUES ('01a26442-c62e-711f-9373-2f3225d50bec', 'clean-v3', 'We should rest somewhere safe.', 30, 30, '2026-12-11 08:40:27.437874+00');
INSERT INTO public.revision_text VALUES ('01a26442-c62f-750d-b156-be4746feb64f', 'clean-v3', 'Mina is in the old chapel. Mina has the brass key.', 50, 50, '2026-12-11 08:40:27.437874+00');
INSERT INTO public.revision_text VALUES ('01a26442-c630-73ed-9093-af2262e36aaa', 'clean-v3', 'Is Rin with you?', 16, 16, '2026-12-11 08:40:27.437874+00');
INSERT INTO public.revision_text VALUES ('01a26442-c630-7f08-a982-04aa84a7e4a0', 'clean-v3', 'Rin is Mina''s rival. Rin went to the lighthouse.', 48, 48, '2026-12-11 08:40:27.437874+00');
INSERT INTO public.revision_text VALUES ('01a26442-c631-7840-a72b-cba3b8169682', 'clean-v3', 'What did Mina say before she left?', 34, 34, '2026-12-11 08:40:27.437874+00');
INSERT INTO public.revision_text VALUES ('01a26442-c632-7473-bbb7-5fbc8ed6fdc4', 'clean-v3', 'Mina promised Takumi to return before the bell rings.', 53, 53, '2026-12-11 08:40:27.437874+00');
INSERT INTO public.revision_text VALUES ('01a26442-c634-71b5-9331-3fffabd6cdf2', 'clean-v3', '{{specialcomment::branchedfrom::b3dc5761-7a25-44ec-8f40-4021220d545f::Harbor route::91516a8b-00c4-4525-8386-33069849e722::}}', 124, 124, '2026-12-11 08:40:27.437874+00');
INSERT INTO public.revision_text VALUES ('01a26442-c635-7d4f-908d-2f23ddb28f8a', 'clean-v3', 'Rin moved to the market.', 24, 24, '2026-12-11 08:40:27.437874+00');


--
-- Data for Name: schema_migrations; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.schema_migrations VALUES ('0001_source_layer.sql', '638e0ec52a7b07c84c59ba26bdf0cfe108aa1cb87898c7e53c4e2c9ad23c2cd8', '2026-12-11 08:40:22.206315+00');
INSERT INTO public.schema_migrations VALUES ('0002_state_observation.sql', '72c74bf739dd90c171dfd3dba1294bd794ca307e706a9e6850bc9ae4e6a16cae', '2026-12-11 08:40:22.313852+00');
INSERT INTO public.schema_migrations VALUES ('0003_extraction.sql', '587f4232c0b552a1139df319d90a3fb53a84d21800660d8b4ceb7b4b969b4e93', '2026-12-11 08:40:22.329565+00');
INSERT INTO public.schema_migrations VALUES ('0004_embeddings.sql', '3d4afb7f842fb9d86be9ab56ee983f892be535f3fe5ef4c719eb9e342e052704', '2026-12-11 08:40:22.366689+00');
INSERT INTO public.schema_migrations VALUES ('0005_app_config.sql', '8a563690e0c87d333a08d33686bd47108c32876b3e2f357b82cfdc7bf9c796f6', '2026-12-11 08:40:22.392472+00');
INSERT INTO public.schema_migrations VALUES ('0006_knowledge.sql', 'deed697a1ca758ebf0e23a47df9a0d922a0714e0501ab5870cd6883dd16e897f', '2026-12-11 08:40:22.40128+00');
INSERT INTO public.schema_migrations VALUES ('0007_normalized_text.sql', 'ba1b4656ce595f7c9d471d20137b603fbca6d3a52f63184d1b63d863d231aecc', '2026-12-11 08:40:22.402942+00');
INSERT INTO public.schema_migrations VALUES ('0008_projection_generations.sql', 'a18c2870dcaec3d5fec05b2a2def6def74e0e377eb7d69a6fbdd00cc0232d7ae', '2026-12-11 08:40:22.412632+00');
INSERT INTO public.schema_migrations VALUES ('0009_knowledge_scope.sql', '01f8c241a3a760f9caf982eee64192cfa6c10cc30dc075cafda95328cbf1f156', '2026-12-11 08:40:22.429585+00');
INSERT INTO public.schema_migrations VALUES ('0010_conversation_labels.sql', 'eae4508050525090580b6451ee84eb1755385cbf9c6c44f3cc095934a355717a', '2026-12-11 08:40:22.431411+00');
INSERT INTO public.schema_migrations VALUES ('0011_turn_extraction.sql', '5e88ea510bf25d241f2304260bf43983a7060c93daef03f920d697d2b520d25f', '2026-12-11 08:40:22.433069+00');
INSERT INTO public.schema_migrations VALUES ('0012_conversation_delete.sql', '055e219a5ddc27f17442ab0961aca9c6201a0c6d4b44819849ef23ebff175fde', '2026-12-11 08:40:22.441656+00');
INSERT INTO public.schema_migrations VALUES ('0013_worldline_append.sql', 'cf5882dbc0f25785ef7fed2ab6feaa6b90989cdbda2345364aba6bf5c16b0a82', '2026-12-11 08:40:22.466459+00');
INSERT INTO public.schema_migrations VALUES ('0014_assertion_semantics.sql', 'e8bcdb0ac0c70040dc0ccfb120ef7cb1ebc238ea2fba64cd49fcab3a427b4e7b', '2026-12-11 08:40:22.481515+00');
INSERT INTO public.schema_migrations VALUES ('0015_observation_compaction.sql', '80b08845a8dae426f83ea49628277cd2debb89477432cea0e8389ac5b718aa65', '2026-12-11 08:40:22.483873+00');
INSERT INTO public.schema_migrations VALUES ('0016_event_salience.sql', 'abe34caf31f5c86893ac8ecadc3cc043f5f224ddec913f932a83bc950e715dac', '2026-12-11 08:40:22.49526+00');
INSERT INTO public.schema_migrations VALUES ('0017_assertion_participants.sql', '03e762f36f8309f34363f15b9808ae47a761c41147d0e7bbd55eb969845b8843', '2026-12-11 08:40:22.496971+00');
INSERT INTO public.schema_migrations VALUES ('0018_conversation_persona.sql', '36b797a79bccc3c1d6d1bcd46532cd1060c9e1044faca6ae90d53552df8a2b0e', '2026-12-11 08:40:22.498638+00');
INSERT INTO public.schema_migrations VALUES ('0019_entity_link.sql', 'b67091edc7910741211600a83c8eb819dcf5645cd14b29793ae5a06960eddfd0', '2026-12-11 08:40:22.500335+00');
INSERT INTO public.schema_migrations VALUES ('0020_packet_ledger.sql', '16fbe8fdb5813d158c99d065119ba90ca10fa2f8434756ae2db550c2690e8b1b', '2026-12-11 08:40:22.512988+00');
INSERT INTO public.schema_migrations VALUES ('0021_conversation_memory_mode.sql', 'ed67cf9e22eae4fa4f23935a1a43e64e9fa1114bc6f0ef34480441650b3f5235', '2026-12-11 08:40:22.515121+00');
INSERT INTO public.schema_migrations VALUES ('0022_thread_outcome_and_cause.sql', '9a8507f1b42457d2c44d568a2bd60d868f923613f8c83acb2be7f9104041cc88', '2026-12-11 08:40:22.51705+00');
INSERT INTO public.schema_migrations VALUES ('0023_summaries.sql', 'da452cf41917f9cc59c3a9d71e4114bf5179d3c5493669a5c7ce83ea13e0fb77', '2026-12-11 08:40:22.518733+00');
INSERT INTO public.schema_migrations VALUES ('0024_owner_repair.sql', 'de78024aceb993e7822500bb13d17d034b0123cdf67225fc9c8d82e16164e3be', '2026-12-11 08:40:22.531788+00');
INSERT INTO public.schema_migrations VALUES ('0025_canon.sql', '692a149bab93cd46b4bff801fc8ca0d857dc72ae88ca73471b33668cc2e694e3', '2026-12-11 08:40:22.543819+00');
INSERT INTO public.schema_migrations VALUES ('0026_canon_facts.sql', '5998bd556819cc977b9c0dabf9baa53303a5ac0504abb5742f6c3c11f1ec81dd', '2026-12-11 08:40:22.559406+00');
INSERT INTO public.schema_migrations VALUES ('0027_model_usage.sql', 'a0397dba46c52771feba09a4ce8f7fa1e8307fe36ba1a5fbaf4ad1489bfda2c6', '2026-12-11 08:40:22.565065+00');
INSERT INTO public.schema_migrations VALUES ('0028_reveal_checks.sql', '24d4cea55f72664dd0370f396582daa93d69881fc5f06dd5de46bfc295eb3325', '2026-12-11 08:40:22.566755+00');
INSERT INTO public.schema_migrations VALUES ('0029_state_dismiss.sql', '6d6c3162977286ea96ad0860e74e102fcd0fe24847a4aa49d9d72d9c16f3227d', '2026-12-11 08:40:22.568709+00');
INSERT INTO public.schema_migrations VALUES ('0030_extract_v17.sql', '2b5769d94c377d07b2ae6b7e1d4832211a9e9850443b54e5ffa057900ca2fb58', '2026-12-11 08:40:22.570406+00');
INSERT INTO public.schema_migrations VALUES ('0031_entity_exclude.sql', '46ca60d3b6c3d2c0e1af72a4d4581c57e8ae1bd156f437a277235cdb18fbd055', '2026-12-11 08:40:22.572641+00');
INSERT INTO public.schema_migrations VALUES ('0032_replies_only.sql', 'def2b7e56a5f87f72763664df386407be7e7df8fc4725d7c223fd40d187bd1a3', '2026-12-11 08:40:22.574424+00');
INSERT INTO public.schema_migrations VALUES ('0033_canon_input.sql', '80c6ac0535393bcfcb3ac00d047de4bfc2836c2b1f6310472a88604637bb2b4f', '2026-12-11 08:40:22.576137+00');
INSERT INTO public.schema_migrations VALUES ('0034_repair_batch.sql', 'ac1ade283027188d7c747e8d581250293961d3703d8adbe0efefcde9baff6acb', '2026-12-11 08:40:22.581333+00');
INSERT INTO public.schema_migrations VALUES ('0035_feeling.sql', 'eeb65bab135440c21a026079638deeea16caaa2541315f89a865a0e2b8c6f0e4', '2026-12-11 08:40:22.585561+00');
INSERT INTO public.schema_migrations VALUES ('0036_conversation_carry.sql', '04cd8eba2c98e8dda400d3241acb18d918288d8f441f1998d962385febd83447', '2026-12-11 08:40:22.587448+00');
INSERT INTO public.schema_migrations VALUES ('0037_when_happened.sql', '30fc462613ac5d909d36f8d6823e77b60c3a7c869e276708e9a68589704c51dc', '2026-12-11 08:40:22.60364+00');
INSERT INTO public.schema_migrations VALUES ('0038_entity_pin.sql', '72940dc4552e1df77cd4d62d59fa2ca1db111b0bce8c090f2fd13d90a45c6b41', '2026-12-11 08:40:22.605543+00');
INSERT INTO public.schema_migrations VALUES ('0039_model_call.sql', '5003f95d4071478373ff8b342f22899d5068adeb0ff161fbe14ed24e9a91c8a7', '2026-12-11 08:40:22.609434+00');
INSERT INTO public.schema_migrations VALUES ('0040_address_condition.sql', '5059130f8fc4707b5ab3a5f20ecf73669f6d90f62385db63c9ccdb18879ce130', '2026-12-11 08:40:22.625987+00');
INSERT INTO public.schema_migrations VALUES ('0041_extract_v21_ontology.sql', '6fafebe063a23f60649e6f0c5eb3104f0d853fb4f78dbcb8e17a2fadec1acfb6', '2026-12-11 08:40:22.628363+00');
INSERT INTO public.schema_migrations VALUES ('0042_branch_inherit.sql', 'd11c2746549b8379f3ce20b3b536ccc1972c175d5e645df2815c04321f3fba34', '2026-12-11 08:40:22.631517+00');
INSERT INTO public.schema_migrations VALUES ('0043_repair_anchor.sql', 'fe5d016161e89c00990c2df8eb029734652cbff6daff248fce429990766aba03', '2026-12-11 08:40:22.633559+00');
INSERT INTO public.schema_migrations VALUES ('0044_turn_persona.sql', 'a377079fa206e41940d01d905d069ad83ebde1f037c4ed4f40150fd2783bbc74', '2026-12-11 08:40:22.635683+00');
INSERT INTO public.schema_migrations VALUES ('0045_entity_note.sql', '2a2a586583e2f008f2459900b0681cbf7a26ad0c9e6937a85f4d6637e2fbe369', '2026-12-11 08:40:22.637393+00');


--
-- Data for Name: source_object; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.source_object VALUES ('01a26442-b93e-7a2c-9a55-831fa151fd34', '01a26442-b936-7121-bb4a-9d83ec98d72b', 'ac520466-7011-4e4f-b6db-eea510dd6c8a', 'message', '2026-12-11 08:40:24.12557+00');
INSERT INTO public.source_object VALUES ('01a26442-b941-74d3-b52f-fdc1370e3153', '01a26442-b936-7121-bb4a-9d83ec98d72b', '430ed745-118e-4150-85ca-b738c45d0938', 'message', '2026-12-11 08:40:24.12557+00');
INSERT INTO public.source_object VALUES ('01a26442-b942-7acd-ba68-19974b527c28', '01a26442-b936-7121-bb4a-9d83ec98d72b', '5023eec9-422a-495e-a0d3-82b9bbbb203c', 'message', '2026-12-11 08:40:24.12557+00');
INSERT INTO public.source_object VALUES ('01a26442-b943-7d36-9425-74ce3f19377a', '01a26442-b936-7121-bb4a-9d83ec98d72b', 'f80ebfc7-118c-4299-8169-3ad5aaf4b679', 'message', '2026-12-11 08:40:24.12557+00');
INSERT INTO public.source_object VALUES ('01a26442-b972-76c1-b289-01fb4840be93', '01a26442-b936-7121-bb4a-9d83ec98d72b', '26bcfe8e-931b-453a-b99b-8a51b97f41f2', 'message', '2026-12-11 08:40:24.177358+00');
INSERT INTO public.source_object VALUES ('01a26442-b973-7e6f-9b38-839ca330f091', '01a26442-b936-7121-bb4a-9d83ec98d72b', '91516a8b-00c4-4525-8386-33069849e722', 'message', '2026-12-11 08:40:24.177358+00');
INSERT INTO public.source_object VALUES ('01a26442-b974-7708-893f-d7522aabdd1a', '01a26442-b936-7121-bb4a-9d83ec98d72b', 'cb5c592a-f2d6-4abd-8d89-6b00b8d3caf4', 'message', '2026-12-11 08:40:24.177358+00');
INSERT INTO public.source_object VALUES ('01a26442-b975-75d8-9486-5e7eb5732224', '01a26442-b936-7121-bb4a-9d83ec98d72b', '17b45220-a097-43bb-90b5-c5ad7fb74858', 'message', '2026-12-11 08:40:24.177358+00');
INSERT INTO public.source_object VALUES ('01a26442-b99e-7d48-91c0-7cd04129f8b2', '01a26442-b936-7121-bb4a-9d83ec98d72b', '96046819-0070-4daa-85bc-fd3125cf8ce4', 'message', '2026-12-11 08:40:24.221884+00');
INSERT INTO public.source_object VALUES ('01a26442-b99f-77bb-b8a9-b24ae593926c', '01a26442-b936-7121-bb4a-9d83ec98d72b', '78dfaa34-ebe3-4de8-80c2-4aa3a77667ca', 'message', '2026-12-11 08:40:24.221884+00');
INSERT INTO public.source_object VALUES ('01a26442-b9a0-788e-ad36-72e85f7442bf', '01a26442-b936-7121-bb4a-9d83ec98d72b', '8bc8d1cd-e869-49a8-9f80-d5c9040de75a', 'message', '2026-12-11 08:40:24.221884+00');
INSERT INTO public.source_object VALUES ('01a26442-b9a1-710e-852e-db48d703d754', '01a26442-b936-7121-bb4a-9d83ec98d72b', '19318c96-3943-4187-bcd3-eb4376dbcd3c', 'message', '2026-12-11 08:40:24.221884+00');
INSERT INTO public.source_object VALUES ('01a26442-b9c6-759b-a1ca-435f411996a6', '01a26442-b936-7121-bb4a-9d83ec98d72b', '17c2e067-24e4-4a42-bfb1-bd93e5257a37', 'message', '2026-12-11 08:40:24.261298+00');
INSERT INTO public.source_object VALUES ('01a26442-bfd8-7adf-9d3d-edd7d9bd942d', '01a26442-b936-7121-bb4a-9d83ec98d72b', '65e96ca9-e680-4200-9acd-ca3f27ef5207', 'message', '2026-12-11 08:40:25.814885+00');
INSERT INTO public.source_object VALUES ('01a26442-bfd9-771e-9e35-90480b90b8ed', '01a26442-b936-7121-bb4a-9d83ec98d72b', '43db6731-46ca-4fbc-9a86-2e682115abf2', 'message', '2026-12-11 08:40:25.814885+00');
INSERT INTO public.source_object VALUES ('01a26442-bfff-7abe-ad39-a35f28a76a72', '01a26442-b936-7121-bb4a-9d83ec98d72b', '4538d494-58c4-4cee-b870-2f64562d3ce5', 'message', '2026-12-11 08:40:25.85462+00');
INSERT INTO public.source_object VALUES ('01a26442-c024-7d12-a738-c6056510b162', '01a26442-b936-7121-bb4a-9d83ec98d72b', 'a286bbba-1105-4a53-ad79-bc634369034a', 'message', '2026-12-11 08:40:25.889991+00');
INSERT INTO public.source_object VALUES ('01a26442-c62e-78d0-b1de-1bbfea745bf5', '01a26442-c628-7d66-a778-731fcfaff93f', 'e73bb835-e142-4745-a06a-00f8c5841ba9', 'message', '2026-12-11 08:40:27.437874+00');
INSERT INTO public.source_object VALUES ('01a26442-c62f-7c39-89bc-337e4ffc23d9', '01a26442-c628-7d66-a778-731fcfaff93f', '63f27054-4d08-47e2-b33b-bb716ea5d01a', 'message', '2026-12-11 08:40:27.437874+00');
INSERT INTO public.source_object VALUES ('01a26442-c62f-77e3-ba79-6e40ba92553b', '01a26442-c628-7d66-a778-731fcfaff93f', '98560675-d079-4c1a-93a8-b0a535d4c019', 'message', '2026-12-11 08:40:27.437874+00');
INSERT INTO public.source_object VALUES ('01a26442-c630-7cf4-93b0-1e8361c61e8e', '01a26442-c628-7d66-a778-731fcfaff93f', '1999f6de-9b09-4609-bd20-b2e596ecd89e', 'message', '2026-12-11 08:40:27.437874+00');
INSERT INTO public.source_object VALUES ('01a26442-c631-71f0-b22d-5c4012e15107', '01a26442-c628-7d66-a778-731fcfaff93f', 'fc1de969-6287-4a69-9983-99c46ccc60f5', 'message', '2026-12-11 08:40:27.437874+00');
INSERT INTO public.source_object VALUES ('01a26442-c632-7d11-acb3-d75752607fbd', '01a26442-c628-7d66-a778-731fcfaff93f', '9f2e317a-f981-44df-8de1-82290abeb0dc', 'message', '2026-12-11 08:40:27.437874+00');
INSERT INTO public.source_object VALUES ('01a26442-c633-7d19-a97c-ab8270fee6b4', '01a26442-c628-7d66-a778-731fcfaff93f', 'f8d2f5dc-7ae5-40ba-bf91-aa4da5281ab3', 'message', '2026-12-11 08:40:27.437874+00');
INSERT INTO public.source_object VALUES ('01a26442-c635-74d5-97f3-7ab428412646', '01a26442-c628-7d66-a778-731fcfaff93f', '785adf7e-d5e2-4059-bca7-2d2e10e6b607', 'message', '2026-12-11 08:40:27.437874+00');


--
-- Data for Name: source_revision; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.source_revision VALUES ('01a26442-b93f-77d9-b114-72cfcd0be246', '01a26442-b93e-7a2c-9a55-831fa151fd34', '9fea97d455265c136513c14a2969a81b93a2f4046f07a1bd0494dcbac81e039e', 'We should rest somewhere safe.', '{"name": null, "role": "user", "chatId": "ac520466-7011-4e4f-b6db-eea510dd6c8a", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:24.12557+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-b942-7f10-9057-2f7097fbf5b6', '01a26442-b942-7acd-ba68-19974b527c28', '35cfe2ed24a36b65af3f9bdd9ab36ebdb7614722de46d4981c0987237dcd1120', 'Is Rin with you?', '{"name": null, "role": "user", "chatId": "5023eec9-422a-495e-a0d3-82b9bbbb203c", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:24.12557+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-b941-7b56-a3aa-e8d18389e593', '01a26442-b941-74d3-b52f-fdc1370e3153', '07cd4f3a95acfbacd7cfc8235a78b8da8076aaac04b591e15bb54c8cdc9aecfb', 'Mina is in the old chapel. Mina has the brass key.', '{"name": null, "role": "char", "chatId": "430ed745-118e-4150-85ca-b738c45d0938", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": "430ed745-118e-4150-85ca-b738c45d0938", "specialComments": []}', '2026-12-11 08:40:24.12557+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-b972-7edf-a8c1-b06dc31049e8', '01a26442-b972-76c1-b289-01fb4840be93', 'ae40f376098288a08f67145d87c7136a8591b5b8fcbb8d909aabf3ef29de903d', 'What did Mina say before she left?', '{"name": null, "role": "user", "chatId": "26bcfe8e-931b-453a-b99b-8a51b97f41f2", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:24.177358+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-b975-7f55-8630-2c4661c78069', '01a26442-b974-7708-893f-d7522aabdd1a', 'da03aa1745b16a86af677e4c00c8519e39b8b21e07a660cab72d7bcb5b73e924', 'Let''s check the market.', '{"name": null, "role": "user", "chatId": "cb5c592a-f2d6-4abd-8d89-6b00b8d3caf4", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:24.177358+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-b973-7580-8d65-4c6c3aebb75f', '01a26442-b973-7e6f-9b38-839ca330f091', '7967068cb159e7ac3a7848dac8100d84352f3f657582c529310808ad48e4c10b', 'Mina promised Takumi to return before the bell rings.', '{"name": null, "role": "char", "chatId": "91516a8b-00c4-4525-8386-33069849e722", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": "91516a8b-00c4-4525-8386-33069849e722", "specialComments": []}', '2026-12-11 08:40:24.177358+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-b99e-764b-8c99-4bbe2b7f873d', '01a26442-b99e-7d48-91c0-7cd04129f8b2', '0769accb35c38f4109ff36dbff90abcea05e885f21824966de90aff059797ef1', 'Any news from the harbor?', '{"name": null, "role": "user", "chatId": "96046819-0070-4daa-85bc-fd3125cf8ce4", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:24.221884+00', 'superseded', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-b9a0-7222-87e0-90b4a8575fa4', '01a26442-b9a0-788e-ad36-72e85f7442bf', 'f7b68449de23f009414f707304de134158cc51823f6913c3575a3ba52f2e7b41', 'Where do we meet tonight?', '{"name": null, "role": "user", "chatId": "8bc8d1cd-e869-49a8-9f80-d5c9040de75a", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:24.221884+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-b975-7cef-aaa7-a857e1005f65', '01a26442-b975-75d8-9486-5e7eb5732224', '0c77b3287db0d7fbf220ceba3b3c64a4d6fe2880fd199163571029c0ee547b0b', 'Idle reply about lanterns and rain.', '{"name": null, "role": "char", "chatId": "17b45220-a097-43bb-90b5-c5ad7fb74858", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": "17b45220-a097-43bb-90b5-c5ad7fb74858", "specialComments": []}', '2026-12-11 08:40:24.177358+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-b99f-7b39-9d28-55d431bb1da7', '01a26442-b99f-77bb-b8a9-b24ae593926c', '54afce84e86cf80c93fcab809a00cc210dac76a27b3005b79e4fb6b3615ca045', 'Rin has the silver compass. The gulls are loud today.', '{"name": null, "role": "char", "chatId": "78dfaa34-ebe3-4de8-80c2-4aa3a77667ca", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": "78dfaa34-ebe3-4de8-80c2-4aa3a77667ca", "specialComments": []}', '2026-12-11 08:40:24.221884+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-b9c6-7d55-8c57-6f26f912f176', '01a26442-b9c6-759b-a1ca-435f411996a6', '8e8e39a497c83996d3c467418a79a563c131333bceea20c77f3e64b56ff38366', 'Where is Mina now?', '{"name": null, "role": "user", "chatId": "17c2e067-24e4-4a42-bfb1-bd93e5257a37", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:24.261298+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-b9a1-76b9-bac4-443687ed7ca7', '01a26442-b9a1-710e-852e-db48d703d754', '77c72722419eb309827394d216f89b84b8293d14c0d75accee91d4c4014c820b', 'Mina moved to the bell tower.', '{"name": null, "role": "char", "chatId": "19318c96-3943-4187-bcd3-eb4376dbcd3c", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": "19318c96-3943-4187-bcd3-eb4376dbcd3c", "specialComments": []}', '2026-12-11 08:40:24.221884+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-bfd9-724a-8b6b-72d52e8d88f4', '01a26442-bfd9-771e-9e35-90480b90b8ed', '15e5731fa7b73aeef903fc98fd86dec1da53f4b542f9c88ec4b34263d9045d61', 'And the compass?', '{"name": null, "role": "user", "chatId": "43db6731-46ca-4fbc-9a86-2e682115abf2", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:25.814885+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-bfd8-7bd7-9d4a-88ddf17b41b4', '01a26442-bfd8-7adf-9d3d-edd7d9bd942d', 'ff32c1bf851734ad88ecdb0882cd5fc1a804686afa248bfcf91a728b9fce706e', 'Mina keeps the brass key close.', '{"name": null, "role": "char", "chatId": "65e96ca9-e680-4200-9acd-ca3f27ef5207", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": "65e96ca9-e680-4200-9acd-ca3f27ef5207", "specialComments": []}', '2026-12-11 08:40:25.814885+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-b943-7d29-9090-1101bb0c0155', '01a26442-b943-7d36-9425-74ce3f19377a', '39c1325b0206ab982167c791c731b5d46681fb3444911f64deddc839eb322168', 'Rin is Mina''s sister. Rin went to the harbor.', '{"name": null, "role": "char", "chatId": "f80ebfc7-118c-4299-8169-3ad5aaf4b679", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": "f80ebfc7-118c-4299-8169-3ad5aaf4b679", "specialComments": []}', '2026-12-11 08:40:24.12557+00', 'superseded', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-bfd7-7727-b7d0-e0fb0cf96325', '01a26442-b943-7d36-9425-74ce3f19377a', '62bc3a71f7ed1d9c37b59f3e6b24b986772d25e3922190959196895a4ec44595', 'Rin is Mina''s rival. Rin went to the lighthouse.', '{"name": null, "role": "char", "chatId": "f80ebfc7-118c-4299-8169-3ad5aaf4b679", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": "f80ebfc7-118c-4299-8169-3ad5aaf4b679", "specialComments": []}', '2026-12-11 08:40:25.814885+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-c023-7737-be56-1f834429d841', '01a26442-b99e-7d48-91c0-7cd04129f8b2', '03248216f5fc36e1d3945848a4b6429270d5f47c543bafcdb6eed62dc8a01246', 'Any news from the harbor?', '{"name": null, "role": "user", "chatId": "96046819-0070-4daa-85bc-fd3125cf8ce4", "saying": null, "swipeId": null, "disabled": true, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:25.889991+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-c025-7a86-9302-be4798605684', '01a26442-c024-7d12-a738-c6056510b162', '213777cc6ffcc1b9871664764b22b6ca6ebf3758e57917185c7a9722ce0c5c52', 'Let''s go.', '{"name": null, "role": "user", "chatId": "a286bbba-1105-4a53-ad79-bc634369034a", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:25.889991+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-c024-788e-9235-b0441346e776', '01a26442-bfff-7abe-ad39-a35f28a76a72', '0371c5a052acdf33c3018904c74bb868ffa15065a07ca296dcb1bcbcade91cb5', 'Rin has the silver compass.', '{"name": null, "role": "char", "chatId": "4538d494-58c4-4cee-b870-2f64562d3ce5", "saying": null, "swipeId": 0, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 2, "generationId": "4538d494-58c4-4cee-b870-2f64562d3ce5", "specialComments": []}', '2026-12-11 08:40:25.889991+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-bfff-78a4-95f9-e469ff0df93b', '01a26442-bfff-7abe-ad39-a35f28a76a72', '1bb51e90a03170acb85a8f4ec6ea31e87343806cb34f8617442f4cd03a5bc6a4', 'Rin carries the silver compass and a map.', '{"name": null, "role": "char", "chatId": "4538d494-58c4-4cee-b870-2f64562d3ce5", "saying": null, "swipeId": 1, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 2, "generationId": "4538d494-58c4-4cee-b870-2f64562d3ce5", "specialComments": []}', '2026-12-11 08:40:25.85462+00', 'superseded', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-c62e-711f-9373-2f3225d50bec', '01a26442-c62e-78d0-b1de-1bbfea745bf5', '4126183a4a5eda3d0596ac38289e198b68355ea95c9d30b048c37621cdc82ea5', 'We should rest somewhere safe.', '{"name": null, "role": "user", "chatId": "e73bb835-e142-4745-a06a-00f8c5841ba9", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:27.437874+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-c630-73ed-9093-af2262e36aaa', '01a26442-c62f-77e3-ba79-6e40ba92553b', 'b4f4745ef0dded6ede0f07445f6878fe11d360a5496a471954c9aecbbd26e165', 'Is Rin with you?', '{"name": null, "role": "user", "chatId": "98560675-d079-4c1a-93a8-b0a535d4c019", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:27.437874+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-c631-7840-a72b-cba3b8169682', '01a26442-c631-71f0-b22d-5c4012e15107', '585ea748332e39bf1b429035951dc632b4b42b0b8dcdc2268e3bad037d4123a4', 'What did Mina say before she left?', '{"name": null, "role": "user", "chatId": "fc1de969-6287-4a69-9983-99c46ccc60f5", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:27.437874+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-c634-71b5-9331-3fffabd6cdf2', '01a26442-c633-7d19-a97c-ab8270fee6b4', 'a4823aedd888ac2e35f0a627c3c366e0261d01b134face4a0484d18705daffca', '{{specialcomment::branchedfrom::b3dc5761-7a25-44ec-8f40-4021220d545f::Harbor route::91516a8b-00c4-4525-8386-33069849e722::}}', '{"name": null, "role": "char", "chatId": "f8d2f5dc-7ae5-40ba-bf91-aa4da5281ab3", "saying": null, "swipeId": null, "disabled": true, "isComment": true, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": ["{{specialcomment::branchedfrom::b3dc5761-7a25-44ec-8f40-4021220d545f::Harbor route::91516a8b-00c4-4525-8386-33069849e722::}}"]}', '2026-12-11 08:40:27.437874+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-c635-7d4f-908d-2f23ddb28f8a', '01a26442-c635-74d5-97f3-7ab428412646', 'c3da0333fce7587eec3483d751576d66a926e4f21a593f78e70b551cd6fdff5b', 'Rin moved to the market.', '{"name": null, "role": "user", "chatId": "785adf7e-d5e2-4059-bca7-2d2e10e6b607", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": null, "specialComments": []}', '2026-12-11 08:40:27.437874+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-c630-7f08-a982-04aa84a7e4a0', '01a26442-c630-7cf4-93b0-1e8361c61e8e', '8e76ae8bbda85a847a49960d09e8c5ea9eae8ed1b1cf880e8d4e42baa7e5c686', 'Rin is Mina''s rival. Rin went to the lighthouse.', '{"name": null, "role": "char", "chatId": "1999f6de-9b09-4609-bd20-b2e596ecd89e", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": "f80ebfc7-118c-4299-8169-3ad5aaf4b679", "specialComments": []}', '2026-12-11 08:40:27.437874+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-c62f-750d-b156-be4746feb64f', '01a26442-c62f-7c39-89bc-337e4ffc23d9', 'c6e6e000bca2f8e0f360bf4fe58e86af574db90a43f8de6c4b98bfeba68d2b32', 'Mina is in the old chapel. Mina has the brass key.', '{"name": null, "role": "char", "chatId": "63f27054-4d08-47e2-b33b-bb716ea5d01a", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": "430ed745-118e-4150-85ca-b738c45d0938", "specialComments": []}', '2026-12-11 08:40:27.437874+00', 'accepted', NULL, 'Takumi');
INSERT INTO public.source_revision VALUES ('01a26442-c632-7473-bbb7-5fbc8ed6fdc4', '01a26442-c632-7d11-acb3-d75752607fbd', '51d6afd4234968ef0b3155229b28f3cc995eab795b9fb33f233c6a38e2de2728', 'Mina promised Takumi to return before the bell rings.', '{"name": null, "role": "char", "chatId": "9f2e317a-f981-44df-8de1-82290abeb0dc", "saying": null, "swipeId": null, "disabled": null, "isComment": null, "otherUser": null, "swipeCount": 0, "generationId": "91516a8b-00c4-4525-8386-33069849e722", "specialComments": []}', '2026-12-11 08:40:27.437874+00', 'accepted', NULL, 'Takumi');


--
-- Data for Name: state_observation; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: summary; Type: TABLE DATA; Schema: public; Owner: -
--



--
-- Data for Name: worldline_append; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.worldline_append VALUES (1, '01a26442-b947-7665-89c7-032519bbbc16', '[{"op": "insert", "after": ["f80ebfc7-118c-4299-8169-3ad5aaf4b679", "39c1325b0206ab982167c791c731b5d46681fb3444911f64deddc839eb322168"], "member": ["26bcfe8e-931b-453a-b99b-8a51b97f41f2", "ae40f376098288a08f67145d87c7136a8591b5b8fcbb8d909aabf3ef29de903d"]}, {"op": "insert", "after": ["26bcfe8e-931b-453a-b99b-8a51b97f41f2", "ae40f376098288a08f67145d87c7136a8591b5b8fcbb8d909aabf3ef29de903d"], "member": ["91516a8b-00c4-4525-8386-33069849e722", "7967068cb159e7ac3a7848dac8100d84352f3f657582c529310808ad48e4c10b"]}, {"op": "insert", "after": ["91516a8b-00c4-4525-8386-33069849e722", "7967068cb159e7ac3a7848dac8100d84352f3f657582c529310808ad48e4c10b"], "member": ["cb5c592a-f2d6-4abd-8d89-6b00b8d3caf4", "da03aa1745b16a86af677e4c00c8519e39b8b21e07a660cab72d7bcb5b73e924"]}, {"op": "insert", "after": ["cb5c592a-f2d6-4abd-8d89-6b00b8d3caf4", "da03aa1745b16a86af677e4c00c8519e39b8b21e07a660cab72d7bcb5b73e924"], "member": ["17b45220-a097-43bb-90b5-c5ad7fb74858", "0c77b3287db0d7fbf220ceba3b3c64a4d6fe2880fd199163571029c0ee547b0b"]}]', '[{"new": ["26bcfe8e-931b-453a-b99b-8a51b97f41f2", "ae40f376098288a08f67145d87c7136a8591b5b8fcbb8d909aabf3ef29de903d"], "old": null, "kind": "append", "position": 4, "host_logical_id": "26bcfe8e-931b-453a-b99b-8a51b97f41f2"}, {"new": ["91516a8b-00c4-4525-8386-33069849e722", "7967068cb159e7ac3a7848dac8100d84352f3f657582c529310808ad48e4c10b"], "old": null, "kind": "append", "position": 5, "host_logical_id": "91516a8b-00c4-4525-8386-33069849e722"}, {"new": ["cb5c592a-f2d6-4abd-8d89-6b00b8d3caf4", "da03aa1745b16a86af677e4c00c8519e39b8b21e07a660cab72d7bcb5b73e924"], "old": null, "kind": "append", "position": 6, "host_logical_id": "cb5c592a-f2d6-4abd-8d89-6b00b8d3caf4"}, {"new": ["17b45220-a097-43bb-90b5-c5ad7fb74858", "0c77b3287db0d7fbf220ceba3b3c64a4d6fe2880fd199163571029c0ee547b0b"], "old": null, "kind": "append", "position": 7, "host_logical_id": "17b45220-a097-43bb-90b5-c5ad7fb74858"}]', '01a26442-b97a-7631-87e2-0b531a01ac65', '2026-12-11 08:40:24.177358+00');
INSERT INTO public.worldline_append VALUES (2, '01a26442-b947-7665-89c7-032519bbbc16', '[{"op": "insert", "after": ["17b45220-a097-43bb-90b5-c5ad7fb74858", "0c77b3287db0d7fbf220ceba3b3c64a4d6fe2880fd199163571029c0ee547b0b"], "member": ["96046819-0070-4daa-85bc-fd3125cf8ce4", "0769accb35c38f4109ff36dbff90abcea05e885f21824966de90aff059797ef1"]}, {"op": "insert", "after": ["96046819-0070-4daa-85bc-fd3125cf8ce4", "0769accb35c38f4109ff36dbff90abcea05e885f21824966de90aff059797ef1"], "member": ["78dfaa34-ebe3-4de8-80c2-4aa3a77667ca", "54afce84e86cf80c93fcab809a00cc210dac76a27b3005b79e4fb6b3615ca045"]}, {"op": "insert", "after": ["78dfaa34-ebe3-4de8-80c2-4aa3a77667ca", "54afce84e86cf80c93fcab809a00cc210dac76a27b3005b79e4fb6b3615ca045"], "member": ["8bc8d1cd-e869-49a8-9f80-d5c9040de75a", "f7b68449de23f009414f707304de134158cc51823f6913c3575a3ba52f2e7b41"]}, {"op": "insert", "after": ["8bc8d1cd-e869-49a8-9f80-d5c9040de75a", "f7b68449de23f009414f707304de134158cc51823f6913c3575a3ba52f2e7b41"], "member": ["19318c96-3943-4187-bcd3-eb4376dbcd3c", "77c72722419eb309827394d216f89b84b8293d14c0d75accee91d4c4014c820b"]}]', '[{"new": ["96046819-0070-4daa-85bc-fd3125cf8ce4", "0769accb35c38f4109ff36dbff90abcea05e885f21824966de90aff059797ef1"], "old": null, "kind": "append", "position": 8, "host_logical_id": "96046819-0070-4daa-85bc-fd3125cf8ce4"}, {"new": ["78dfaa34-ebe3-4de8-80c2-4aa3a77667ca", "54afce84e86cf80c93fcab809a00cc210dac76a27b3005b79e4fb6b3615ca045"], "old": null, "kind": "append", "position": 9, "host_logical_id": "78dfaa34-ebe3-4de8-80c2-4aa3a77667ca"}, {"new": ["8bc8d1cd-e869-49a8-9f80-d5c9040de75a", "f7b68449de23f009414f707304de134158cc51823f6913c3575a3ba52f2e7b41"], "old": null, "kind": "append", "position": 10, "host_logical_id": "8bc8d1cd-e869-49a8-9f80-d5c9040de75a"}, {"new": ["19318c96-3943-4187-bcd3-eb4376dbcd3c", "77c72722419eb309827394d216f89b84b8293d14c0d75accee91d4c4014c820b"], "old": null, "kind": "append", "position": 11, "host_logical_id": "19318c96-3943-4187-bcd3-eb4376dbcd3c"}]', '01a26442-b9a5-79c0-9f0c-0928ebcf53fc', '2026-12-11 08:40:24.221884+00');
INSERT INTO public.worldline_append VALUES (3, '01a26442-b947-7665-89c7-032519bbbc16', '[{"op": "insert", "after": ["19318c96-3943-4187-bcd3-eb4376dbcd3c", "77c72722419eb309827394d216f89b84b8293d14c0d75accee91d4c4014c820b"], "member": ["17c2e067-24e4-4a42-bfb1-bd93e5257a37", "8e8e39a497c83996d3c467418a79a563c131333bceea20c77f3e64b56ff38366"]}]', '[{"new": ["17c2e067-24e4-4a42-bfb1-bd93e5257a37", "8e8e39a497c83996d3c467418a79a563c131333bceea20c77f3e64b56ff38366"], "old": null, "kind": "append", "position": 12, "host_logical_id": "17c2e067-24e4-4a42-bfb1-bd93e5257a37"}]', '01a26442-b9cb-705e-b475-a0d8745929d4', '2026-12-11 08:40:24.261298+00');
INSERT INTO public.worldline_append VALUES (4, '01a26442-bfdf-7a01-a139-c37d451d5097', '[{"op": "insert", "after": ["43db6731-46ca-4fbc-9a86-2e682115abf2", "15e5731fa7b73aeef903fc98fd86dec1da53f4b542f9c88ec4b34263d9045d61"], "member": ["4538d494-58c4-4cee-b870-2f64562d3ce5", "1bb51e90a03170acb85a8f4ec6ea31e87343806cb34f8617442f4cd03a5bc6a4"]}]', '[{"new": ["4538d494-58c4-4cee-b870-2f64562d3ce5", "1bb51e90a03170acb85a8f4ec6ea31e87343806cb34f8617442f4cd03a5bc6a4"], "old": null, "kind": "append", "position": 15, "host_logical_id": "4538d494-58c4-4cee-b870-2f64562d3ce5"}]', '01a26442-c002-7cfe-b55c-16c59ab1050e', '2026-12-11 08:40:25.85462+00');


--
-- Data for Name: worldline_commit; Type: TABLE DATA; Schema: public; Owner: -
--

INSERT INTO public.worldline_commit OVERRIDING SYSTEM VALUE VALUES ('01a26442-b947-7665-89c7-032519bbbc16', 1, '01a26442-b936-7121-bb4a-9d83ec98d72b', '{}', 'import', 'fef4f39ce62c2bede6c52d4cc7941b41802b8cbbfd7e6c57b0952be58395b6f4', '{"ops": [{"op": "set", "members": [["ac520466-7011-4e4f-b6db-eea510dd6c8a", "9fea97d455265c136513c14a2969a81b93a2f4046f07a1bd0494dcbac81e039e"], ["430ed745-118e-4150-85ca-b738c45d0938", "07cd4f3a95acfbacd7cfc8235a78b8da8076aaac04b591e15bb54c8cdc9aecfb"], ["5023eec9-422a-495e-a0d3-82b9bbbb203c", "35cfe2ed24a36b65af3f9bdd9ab36ebdb7614722de46d4981c0987237dcd1120"], ["f80ebfc7-118c-4299-8169-3ad5aaf4b679", "39c1325b0206ab982167c791c731b5d46681fb3444911f64deddc839eb322168"]]}], "changes": [{"new": ["ac520466-7011-4e4f-b6db-eea510dd6c8a", "9fea97d455265c136513c14a2969a81b93a2f4046f07a1bd0494dcbac81e039e"], "old": null, "kind": "append", "position": 0, "host_logical_id": "ac520466-7011-4e4f-b6db-eea510dd6c8a"}, {"new": ["430ed745-118e-4150-85ca-b738c45d0938", "07cd4f3a95acfbacd7cfc8235a78b8da8076aaac04b591e15bb54c8cdc9aecfb"], "old": null, "kind": "append", "position": 1, "host_logical_id": "430ed745-118e-4150-85ca-b738c45d0938"}, {"new": ["5023eec9-422a-495e-a0d3-82b9bbbb203c", "35cfe2ed24a36b65af3f9bdd9ab36ebdb7614722de46d4981c0987237dcd1120"], "old": null, "kind": "append", "position": 2, "host_logical_id": "5023eec9-422a-495e-a0d3-82b9bbbb203c"}, {"new": ["f80ebfc7-118c-4299-8169-3ad5aaf4b679", "39c1325b0206ab982167c791c731b5d46681fb3444911f64deddc839eb322168"], "old": null, "kind": "append", "position": 3, "host_logical_id": "f80ebfc7-118c-4299-8169-3ad5aaf4b679"}]}', '2026-12-11 08:40:24.12557+00', '01a26442-b945-7567-876b-31ebb54a5f8f');
INSERT INTO public.worldline_commit OVERRIDING SYSTEM VALUE VALUES ('01a26442-bfdf-7a01-a139-c37d451d5097', 2, '01a26442-b936-7121-bb4a-9d83ec98d72b', '{01a26442-b947-7665-89c7-032519bbbc16}', 'edit', 'e653eea701a0ca75887fd3d485358587d8501b72008acff4e1d9cf25468cb994', '{"ops": [{"op": "replace", "to": ["f80ebfc7-118c-4299-8169-3ad5aaf4b679", "62bc3a71f7ed1d9c37b59f3e6b24b986772d25e3922190959196895a4ec44595"], "from": ["f80ebfc7-118c-4299-8169-3ad5aaf4b679", "39c1325b0206ab982167c791c731b5d46681fb3444911f64deddc839eb322168"]}, {"op": "insert", "after": ["17c2e067-24e4-4a42-bfb1-bd93e5257a37", "8e8e39a497c83996d3c467418a79a563c131333bceea20c77f3e64b56ff38366"], "member": ["65e96ca9-e680-4200-9acd-ca3f27ef5207", "ff32c1bf851734ad88ecdb0882cd5fc1a804686afa248bfcf91a728b9fce706e"]}, {"op": "insert", "after": ["65e96ca9-e680-4200-9acd-ca3f27ef5207", "ff32c1bf851734ad88ecdb0882cd5fc1a804686afa248bfcf91a728b9fce706e"], "member": ["43db6731-46ca-4fbc-9a86-2e682115abf2", "15e5731fa7b73aeef903fc98fd86dec1da53f4b542f9c88ec4b34263d9045d61"]}], "changes": [{"new": ["f80ebfc7-118c-4299-8169-3ad5aaf4b679", "62bc3a71f7ed1d9c37b59f3e6b24b986772d25e3922190959196895a4ec44595"], "old": ["f80ebfc7-118c-4299-8169-3ad5aaf4b679", "39c1325b0206ab982167c791c731b5d46681fb3444911f64deddc839eb322168"], "kind": "edit", "position": 3, "host_logical_id": "f80ebfc7-118c-4299-8169-3ad5aaf4b679"}, {"new": ["65e96ca9-e680-4200-9acd-ca3f27ef5207", "ff32c1bf851734ad88ecdb0882cd5fc1a804686afa248bfcf91a728b9fce706e"], "old": null, "kind": "append", "position": 13, "host_logical_id": "65e96ca9-e680-4200-9acd-ca3f27ef5207"}, {"new": ["43db6731-46ca-4fbc-9a86-2e682115abf2", "15e5731fa7b73aeef903fc98fd86dec1da53f4b542f9c88ec4b34263d9045d61"], "old": null, "kind": "append", "position": 14, "host_logical_id": "43db6731-46ca-4fbc-9a86-2e682115abf2"}]}', '2026-12-11 08:40:25.814885+00', '01a26442-bfdc-7177-b56e-7ce0414d197c');
INSERT INTO public.worldline_commit OVERRIDING SYSTEM VALUE VALUES ('01a26442-c028-7168-b309-e926bfd51e41', 3, '01a26442-b936-7121-bb4a-9d83ec98d72b', '{01a26442-bfdf-7a01-a139-c37d451d5097}', 'reconciliation', 'f11eeb0c15e539f6756caedf098cfd361282e6d61c623fc25e1430f40b4365ae', '{"ops": [{"op": "replace", "to": ["96046819-0070-4daa-85bc-fd3125cf8ce4", "03248216f5fc36e1d3945848a4b6429270d5f47c543bafcdb6eed62dc8a01246"], "from": ["96046819-0070-4daa-85bc-fd3125cf8ce4", "0769accb35c38f4109ff36dbff90abcea05e885f21824966de90aff059797ef1"]}, {"op": "replace", "to": ["4538d494-58c4-4cee-b870-2f64562d3ce5", "0371c5a052acdf33c3018904c74bb868ffa15065a07ca296dcb1bcbcade91cb5"], "from": ["4538d494-58c4-4cee-b870-2f64562d3ce5", "1bb51e90a03170acb85a8f4ec6ea31e87343806cb34f8617442f4cd03a5bc6a4"]}, {"op": "insert", "after": ["4538d494-58c4-4cee-b870-2f64562d3ce5", "0371c5a052acdf33c3018904c74bb868ffa15065a07ca296dcb1bcbcade91cb5"], "member": ["a286bbba-1105-4a53-ad79-bc634369034a", "213777cc6ffcc1b9871664764b22b6ca6ebf3758e57917185c7a9722ce0c5c52"]}], "changes": [{"new": ["96046819-0070-4daa-85bc-fd3125cf8ce4", "03248216f5fc36e1d3945848a4b6429270d5f47c543bafcdb6eed62dc8a01246"], "old": ["96046819-0070-4daa-85bc-fd3125cf8ce4", "0769accb35c38f4109ff36dbff90abcea05e885f21824966de90aff059797ef1"], "kind": "disable", "position": 8, "host_logical_id": "96046819-0070-4daa-85bc-fd3125cf8ce4"}, {"new": ["4538d494-58c4-4cee-b870-2f64562d3ce5", "0371c5a052acdf33c3018904c74bb868ffa15065a07ca296dcb1bcbcade91cb5"], "old": ["4538d494-58c4-4cee-b870-2f64562d3ce5", "1bb51e90a03170acb85a8f4ec6ea31e87343806cb34f8617442f4cd03a5bc6a4"], "kind": "swipe", "position": 15, "host_logical_id": "4538d494-58c4-4cee-b870-2f64562d3ce5"}, {"new": ["a286bbba-1105-4a53-ad79-bc634369034a", "213777cc6ffcc1b9871664764b22b6ca6ebf3758e57917185c7a9722ce0c5c52"], "old": null, "kind": "append", "position": 16, "host_logical_id": "a286bbba-1105-4a53-ad79-bc634369034a"}]}', '2026-12-11 08:40:25.889991+00', '01a26442-c027-7b02-91d8-5e13488a36c2');
INSERT INTO public.worldline_commit OVERRIDING SYSTEM VALUE VALUES ('01a26442-c638-75b3-9ed8-754c7a5a264c', 4, '01a26442-c628-7d66-a778-731fcfaff93f', '{}', 'branch', '863c13fffed26d4815d5303c6931aa65a09914c935ba0fbc063bdaa5c813a1d1', '{"ops": [{"op": "set", "members": [["e73bb835-e142-4745-a06a-00f8c5841ba9", "4126183a4a5eda3d0596ac38289e198b68355ea95c9d30b048c37621cdc82ea5"], ["63f27054-4d08-47e2-b33b-bb716ea5d01a", "c6e6e000bca2f8e0f360bf4fe58e86af574db90a43f8de6c4b98bfeba68d2b32"], ["98560675-d079-4c1a-93a8-b0a535d4c019", "b4f4745ef0dded6ede0f07445f6878fe11d360a5496a471954c9aecbbd26e165"], ["1999f6de-9b09-4609-bd20-b2e596ecd89e", "8e76ae8bbda85a847a49960d09e8c5ea9eae8ed1b1cf880e8d4e42baa7e5c686"], ["fc1de969-6287-4a69-9983-99c46ccc60f5", "585ea748332e39bf1b429035951dc632b4b42b0b8dcdc2268e3bad037d4123a4"], ["9f2e317a-f981-44df-8de1-82290abeb0dc", "51d6afd4234968ef0b3155229b28f3cc995eab795b9fb33f233c6a38e2de2728"], ["f8d2f5dc-7ae5-40ba-bf91-aa4da5281ab3", "a4823aedd888ac2e35f0a627c3c366e0261d01b134face4a0484d18705daffca"], ["785adf7e-d5e2-4059-bca7-2d2e10e6b607", "c3da0333fce7587eec3483d751576d66a926e4f21a593f78e70b551cd6fdff5b"]]}], "changes": [{"new": ["e73bb835-e142-4745-a06a-00f8c5841ba9", "4126183a4a5eda3d0596ac38289e198b68355ea95c9d30b048c37621cdc82ea5"], "old": null, "kind": "append", "position": 0, "host_logical_id": "e73bb835-e142-4745-a06a-00f8c5841ba9"}, {"new": ["63f27054-4d08-47e2-b33b-bb716ea5d01a", "c6e6e000bca2f8e0f360bf4fe58e86af574db90a43f8de6c4b98bfeba68d2b32"], "old": null, "kind": "append", "position": 1, "host_logical_id": "63f27054-4d08-47e2-b33b-bb716ea5d01a"}, {"new": ["98560675-d079-4c1a-93a8-b0a535d4c019", "b4f4745ef0dded6ede0f07445f6878fe11d360a5496a471954c9aecbbd26e165"], "old": null, "kind": "append", "position": 2, "host_logical_id": "98560675-d079-4c1a-93a8-b0a535d4c019"}, {"new": ["1999f6de-9b09-4609-bd20-b2e596ecd89e", "8e76ae8bbda85a847a49960d09e8c5ea9eae8ed1b1cf880e8d4e42baa7e5c686"], "old": null, "kind": "append", "position": 3, "host_logical_id": "1999f6de-9b09-4609-bd20-b2e596ecd89e"}, {"new": ["fc1de969-6287-4a69-9983-99c46ccc60f5", "585ea748332e39bf1b429035951dc632b4b42b0b8dcdc2268e3bad037d4123a4"], "old": null, "kind": "append", "position": 4, "host_logical_id": "fc1de969-6287-4a69-9983-99c46ccc60f5"}, {"new": ["9f2e317a-f981-44df-8de1-82290abeb0dc", "51d6afd4234968ef0b3155229b28f3cc995eab795b9fb33f233c6a38e2de2728"], "old": null, "kind": "append", "position": 5, "host_logical_id": "9f2e317a-f981-44df-8de1-82290abeb0dc"}, {"new": ["f8d2f5dc-7ae5-40ba-bf91-aa4da5281ab3", "a4823aedd888ac2e35f0a627c3c366e0261d01b134face4a0484d18705daffca"], "old": null, "kind": "append", "position": 6, "host_logical_id": "f8d2f5dc-7ae5-40ba-bf91-aa4da5281ab3"}, {"new": ["785adf7e-d5e2-4059-bca7-2d2e10e6b607", "c3da0333fce7587eec3483d751576d66a926e4f21a593f78e70b551cd6fdff5b"], "old": null, "kind": "append", "position": 7, "host_logical_id": "785adf7e-d5e2-4059-bca7-2d2e10e6b607"}]}', '2026-12-11 08:40:27.437874+00', '01a26442-c637-73b7-907e-32c169203d7d');


--
-- Name: assertion_id_seq; Type: SEQUENCE SET; Schema: public; Owner: -
--

SELECT pg_catalog.setval('public.assertion_id_seq', 18, true);


--
-- Name: job_id_seq; Type: SEQUENCE SET; Schema: public; Owner: -
--

SELECT pg_catalog.setval('public.job_id_seq', 43, true);


--
-- Name: state_observation_id_seq; Type: SEQUENCE SET; Schema: public; Owner: -
--

SELECT pg_catalog.setval('public.state_observation_id_seq', 1, false);


--
-- Name: worldline_append_seq_seq; Type: SEQUENCE SET; Schema: public; Owner: -
--

SELECT pg_catalog.setval('public.worldline_append_seq_seq', 4, true);


--
-- Name: worldline_commit_seq_seq; Type: SEQUENCE SET; Schema: public; Owner: -
--

SELECT pg_catalog.setval('public.worldline_commit_seq_seq', 4, true);


--
-- Name: active_membership active_membership_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.active_membership
    ADD CONSTRAINT active_membership_pkey PRIMARY KEY (commit_id, "position");


--
-- Name: app_config app_config_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.app_config
    ADD CONSTRAINT app_config_pkey PRIMARY KEY (key);


--
-- Name: assertion assertion_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.assertion
    ADD CONSTRAINT assertion_pkey PRIMARY KEY (id);


--
-- Name: canon_manifest canon_manifest_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.canon_manifest
    ADD CONSTRAINT canon_manifest_pkey PRIMARY KEY (conversation_id, id);


--
-- Name: conversation_carry conversation_carry_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_carry
    ADD CONSTRAINT conversation_carry_pkey PRIMARY KEY (id);


--
-- Name: conversation conversation_host_host_chat_ref_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation
    ADD CONSTRAINT conversation_host_host_chat_ref_key UNIQUE (host, host_chat_ref);


--
-- Name: conversation conversation_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation
    ADD CONSTRAINT conversation_pkey PRIMARY KEY (id);


--
-- Name: entity_link entity_link_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.entity_link
    ADD CONSTRAINT entity_link_pkey PRIMARY KEY (id);


--
-- Name: extraction extraction_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.extraction
    ADD CONSTRAINT extraction_pkey PRIMARY KEY (id);


--
-- Name: host_observation host_observation_idempotency_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.host_observation
    ADD CONSTRAINT host_observation_idempotency_key_key UNIQUE (idempotency_key);


--
-- Name: host_observation host_observation_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.host_observation
    ADD CONSTRAINT host_observation_pkey PRIMARY KEY (id);


--
-- Name: job job_dedupe_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job
    ADD CONSTRAINT job_dedupe_key_key UNIQUE (dedupe_key);


--
-- Name: job job_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job
    ADD CONSTRAINT job_pkey PRIMARY KEY (id);


--
-- Name: model_call model_call_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_call
    ADD CONSTRAINT model_call_pkey PRIMARY KEY (id);


--
-- Name: observation_base observation_base_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.observation_base
    ADD CONSTRAINT observation_base_pkey PRIMARY KEY (observation_id);


--
-- Name: owner_repair owner_repair_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.owner_repair
    ADD CONSTRAINT owner_repair_pkey PRIMARY KEY (id);


--
-- Name: projection_generation projection_generation_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projection_generation
    ADD CONSTRAINT projection_generation_pkey PRIMARY KEY (key);


--
-- Name: retrieval_trace retrieval_trace_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.retrieval_trace
    ADD CONSTRAINT retrieval_trace_pkey PRIMARY KEY (id);


--
-- Name: revision_embedding revision_embedding_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.revision_embedding
    ADD CONSTRAINT revision_embedding_pkey PRIMARY KEY (source_revision_id, projection, chunk);


--
-- Name: revision_text revision_text_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.revision_text
    ADD CONSTRAINT revision_text_pkey PRIMARY KEY (source_revision_id, normalizer);


--
-- Name: schema_migrations schema_migrations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.schema_migrations
    ADD CONSTRAINT schema_migrations_pkey PRIMARY KEY (version);


--
-- Name: source_object source_object_conversation_id_host_logical_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_object
    ADD CONSTRAINT source_object_conversation_id_host_logical_id_key UNIQUE (conversation_id, host_logical_id);


--
-- Name: source_object source_object_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_object
    ADD CONSTRAINT source_object_pkey PRIMARY KEY (id);


--
-- Name: source_revision source_revision_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_revision
    ADD CONSTRAINT source_revision_pkey PRIMARY KEY (id);


--
-- Name: source_revision source_revision_source_object_id_revision_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_revision
    ADD CONSTRAINT source_revision_source_object_id_revision_hash_key UNIQUE (source_object_id, revision_hash);


--
-- Name: state_observation state_observation_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.state_observation
    ADD CONSTRAINT state_observation_pkey PRIMARY KEY (id);


--
-- Name: state_observation state_observation_source_revision_id_rules_version_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.state_observation
    ADD CONSTRAINT state_observation_source_revision_id_rules_version_key_key UNIQUE (source_revision_id, rules_version, key);


--
-- Name: summary summary_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.summary
    ADD CONSTRAINT summary_pkey PRIMARY KEY (id);


--
-- Name: worldline_append worldline_append_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worldline_append
    ADD CONSTRAINT worldline_append_pkey PRIMARY KEY (seq);


--
-- Name: worldline_commit worldline_commit_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worldline_commit
    ADD CONSTRAINT worldline_commit_pkey PRIMARY KEY (id);


--
-- Name: worldline_commit worldline_commit_seq_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worldline_commit
    ADD CONSTRAINT worldline_commit_seq_key UNIQUE (seq);


--
-- Name: active_membership_revision; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX active_membership_revision ON public.active_membership USING btree (source_revision_id);


--
-- Name: active_membership_turn; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX active_membership_turn ON public.active_membership USING btree (commit_id, turn);


--
-- Name: assertion_extraction; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX assertion_extraction ON public.assertion USING btree (extraction_id);


--
-- Name: assertion_revision; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX assertion_revision ON public.assertion USING btree (source_revision_id);


--
-- Name: canon_applied_conversation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX canon_applied_conversation ON public.canon_applied USING btree (conversation_id, applied_at);


--
-- Name: conversation_carry_in_force; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX conversation_carry_in_force ON public.conversation_carry USING btree (target_conversation_id) WHERE (removed_at IS NULL);


--
-- Name: conversation_carry_source; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX conversation_carry_source ON public.conversation_carry USING btree (source_conversation_id);


--
-- Name: entity_link_conversation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX entity_link_conversation ON public.entity_link USING btree (conversation_id) WHERE (removed_at IS NULL);


--
-- Name: extraction_canon_input; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX extraction_canon_input ON public.extraction USING btree (extractor_key, ((coverage ->> 'input'::text))) WHERE (coverage ? 'input'::text);


--
-- Name: extraction_generation_window; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX extraction_generation_window ON public.extraction USING btree (source_revision_id, window_hash, extractor_key) WHERE (discarded_at IS NULL);


--
-- Name: extraction_revision; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX extraction_revision ON public.extraction USING btree (source_revision_id);


--
-- Name: extraction_speakers_members; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX extraction_speakers_members ON public.extraction USING gin (members) WHERE (speakers IS NOT NULL);


--
-- Name: host_observation_full; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX host_observation_full ON public.host_observation USING btree (conversation_id, id) WHERE ((kind = 'manifest'::text) AND (raw_manifest ? 'entries'::text));


--
-- Name: job_ready; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX job_ready ON public.job USING btree (priority, id) WHERE (status = 'queued'::text);


--
-- Name: model_call_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX model_call_at ON public.model_call USING btree (at DESC);


--
-- Name: model_call_conversation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX model_call_conversation ON public.model_call USING btree (conversation_id) WHERE (conversation_id IS NOT NULL);


--
-- Name: observation_base_conversation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX observation_base_conversation ON public.observation_base USING btree (conversation_id, observation_id);


--
-- Name: owner_repair_batch; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX owner_repair_batch ON public.owner_repair USING btree (conversation_id, batch_id) WHERE (batch_id IS NOT NULL);


--
-- Name: owner_repair_conversation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX owner_repair_conversation ON public.owner_repair USING btree (conversation_id) WHERE (removed_at IS NULL);


--
-- Name: retrieval_trace_canon_held; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX retrieval_trace_canon_held ON public.retrieval_trace USING btree (conversation_id) WHERE (canon_held <> '[]'::jsonb);


--
-- Name: retrieval_trace_commit; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX retrieval_trace_commit ON public.retrieval_trace USING btree (commit_id);


--
-- Name: revision_text_trgm; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX revision_text_trgm ON public.revision_text USING gin (clean_content public.gin_trgm_ops);


--
-- Name: source_revision_lineage_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX source_revision_lineage_parent ON public.source_revision USING btree (lineage_parent_revision_id);


--
-- Name: state_observation_conversation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX state_observation_conversation ON public.state_observation USING btree (conversation_id, rules_version, key);


--
-- Name: state_observation_revision; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX state_observation_revision ON public.state_observation USING btree (source_revision_id);


--
-- Name: summary_window; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX summary_window ON public.summary USING btree (conversation_id, generation, level, window_key) WHERE (discarded_at IS NULL);


--
-- Name: worldline_append_commit; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX worldline_append_commit ON public.worldline_append USING btree (commit_id, seq);


--
-- Name: worldline_append_observation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX worldline_append_observation ON public.worldline_append USING btree (host_observation_id);


--
-- Name: worldline_commit_conversation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX worldline_commit_conversation ON public.worldline_commit USING btree (conversation_id, seq);


--
-- Name: worldline_commit_observation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX worldline_commit_observation ON public.worldline_commit USING btree (host_observation_id);


--
-- Name: source_revision source_revision_append_only; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER source_revision_append_only BEFORE DELETE ON public.source_revision FOR EACH ROW EXECUTE FUNCTION public.source_revision_no_delete();


--
-- Name: source_revision source_revision_immutable; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER source_revision_immutable BEFORE UPDATE ON public.source_revision FOR EACH ROW EXECUTE FUNCTION public.source_revision_guard();


--
-- Name: active_membership active_membership_commit_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.active_membership
    ADD CONSTRAINT active_membership_commit_id_fkey FOREIGN KEY (commit_id) REFERENCES public.worldline_commit(id);


--
-- Name: active_membership active_membership_source_revision_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.active_membership
    ADD CONSTRAINT active_membership_source_revision_id_fkey FOREIGN KEY (source_revision_id) REFERENCES public.source_revision(id);


--
-- Name: assertion assertion_extraction_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.assertion
    ADD CONSTRAINT assertion_extraction_id_fkey FOREIGN KEY (extraction_id) REFERENCES public.extraction(id);


--
-- Name: assertion assertion_source_revision_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.assertion
    ADD CONSTRAINT assertion_source_revision_id_fkey FOREIGN KEY (source_revision_id) REFERENCES public.source_revision(id);


--
-- Name: canon_applied canon_applied_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.canon_applied
    ADD CONSTRAINT canon_applied_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: canon_manifest canon_manifest_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.canon_manifest
    ADD CONSTRAINT canon_manifest_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: conversation conversation_branched_from_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation
    ADD CONSTRAINT conversation_branched_from_conversation_id_fkey FOREIGN KEY (branched_from_conversation_id) REFERENCES public.conversation(id);


--
-- Name: conversation_carry conversation_carry_source_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_carry
    ADD CONSTRAINT conversation_carry_source_conversation_id_fkey FOREIGN KEY (source_conversation_id) REFERENCES public.conversation(id) ON DELETE CASCADE;


--
-- Name: conversation_carry conversation_carry_target_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_carry
    ADD CONSTRAINT conversation_carry_target_conversation_id_fkey FOREIGN KEY (target_conversation_id) REFERENCES public.conversation(id) ON DELETE CASCADE;


--
-- Name: conversation conversation_head_commit_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation
    ADD CONSTRAINT conversation_head_commit_fk FOREIGN KEY (head_commit_id) REFERENCES public.worldline_commit(id);


--
-- Name: entity_link entity_link_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.entity_link
    ADD CONSTRAINT entity_link_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: extraction extraction_extractor_key_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.extraction
    ADD CONSTRAINT extraction_extractor_key_fkey FOREIGN KEY (extractor_key) REFERENCES public.projection_generation(key);


--
-- Name: extraction extraction_source_revision_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.extraction
    ADD CONSTRAINT extraction_source_revision_id_fkey FOREIGN KEY (source_revision_id) REFERENCES public.source_revision(id);


--
-- Name: host_observation host_observation_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.host_observation
    ADD CONSTRAINT host_observation_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: job job_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job
    ADD CONSTRAINT job_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: model_call model_call_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_call
    ADD CONSTRAINT model_call_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id) ON DELETE CASCADE;


--
-- Name: observation_base observation_base_observation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.observation_base
    ADD CONSTRAINT observation_base_observation_id_fkey FOREIGN KEY (observation_id) REFERENCES public.host_observation(id) ON DELETE CASCADE;


--
-- Name: owner_repair owner_repair_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.owner_repair
    ADD CONSTRAINT owner_repair_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: retrieval_trace retrieval_trace_commit_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.retrieval_trace
    ADD CONSTRAINT retrieval_trace_commit_id_fkey FOREIGN KEY (commit_id) REFERENCES public.worldline_commit(id);


--
-- Name: retrieval_trace retrieval_trace_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.retrieval_trace
    ADD CONSTRAINT retrieval_trace_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: revision_embedding revision_embedding_source_revision_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.revision_embedding
    ADD CONSTRAINT revision_embedding_source_revision_id_fkey FOREIGN KEY (source_revision_id) REFERENCES public.source_revision(id);


--
-- Name: revision_text revision_text_source_revision_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.revision_text
    ADD CONSTRAINT revision_text_source_revision_id_fkey FOREIGN KEY (source_revision_id) REFERENCES public.source_revision(id);


--
-- Name: source_object source_object_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_object
    ADD CONSTRAINT source_object_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: source_revision source_revision_lineage_parent_revision_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_revision
    ADD CONSTRAINT source_revision_lineage_parent_revision_id_fkey FOREIGN KEY (lineage_parent_revision_id) REFERENCES public.source_revision(id);


--
-- Name: source_revision source_revision_source_object_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_revision
    ADD CONSTRAINT source_revision_source_object_id_fkey FOREIGN KEY (source_object_id) REFERENCES public.source_object(id);


--
-- Name: state_observation state_observation_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.state_observation
    ADD CONSTRAINT state_observation_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: state_observation state_observation_source_revision_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.state_observation
    ADD CONSTRAINT state_observation_source_revision_id_fkey FOREIGN KEY (source_revision_id) REFERENCES public.source_revision(id);


--
-- Name: summary summary_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.summary
    ADD CONSTRAINT summary_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: summary summary_generation_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.summary
    ADD CONSTRAINT summary_generation_fkey FOREIGN KEY (generation) REFERENCES public.projection_generation(key);


--
-- Name: worldline_append worldline_append_commit_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worldline_append
    ADD CONSTRAINT worldline_append_commit_id_fkey FOREIGN KEY (commit_id) REFERENCES public.worldline_commit(id);


--
-- Name: worldline_append worldline_append_host_observation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worldline_append
    ADD CONSTRAINT worldline_append_host_observation_id_fkey FOREIGN KEY (host_observation_id) REFERENCES public.host_observation(id);


--
-- Name: worldline_commit worldline_commit_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worldline_commit
    ADD CONSTRAINT worldline_commit_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversation(id);


--
-- Name: worldline_commit worldline_commit_host_observation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.worldline_commit
    ADD CONSTRAINT worldline_commit_host_observation_id_fkey FOREIGN KEY (host_observation_id) REFERENCES public.host_observation(id);


--
-- PostgreSQL database dump complete
--


